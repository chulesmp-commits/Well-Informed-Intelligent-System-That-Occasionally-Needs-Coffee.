import asyncio
import ctypes
import uuid
from typing import Any
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger
from backend.core.config import BASE_DIR, settings
from backend.core.orchestrator import WinstonCore
from backend.core.updater import updater
from backend.core.user_settings import user_settings
from backend.pc_control.clipboard_files import process_uploaded_attachment
from backend.pc_control.media_timers import timer_manager

FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(title="Winston HUD & Overlay API")
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


class ConnectionManager:
    """Gestiona conexiones simultáneas del HUD principal."""

    def __init__(self) -> None:
        self.clients: list[WebSocket] = []
        self.pending_approvals: dict[str, asyncio.Future[bool]] = {}
        self.overlay_mode: str = "both"

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.clients.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.clients:
            self.clients.remove(websocket)

    async def broadcast(self, data: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in list(self.clients):
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    async def request_ui_approval(self, tool_name: str, arguments: dict[str, Any]) -> bool:
        if not self.clients:
            return False

        req_id = str(uuid.uuid4())
        loop = asyncio.get_running_loop()
        future: asyncio.Future[bool] = loop.create_future()
        self.pending_approvals[req_id] = future

        await self.broadcast({
            "type": "approval_request",
            "id": req_id,
            "tool": tool_name,
            "arguments": arguments,
        })

        try:
            return await asyncio.wait_for(future, timeout=120.0)
        except asyncio.TimeoutError:
            return False
        finally:
            self.pending_approvals.pop(req_id, None)

    def resolve_approval(self, req_id: str, approved: bool) -> None:
        fut = self.pending_approvals.get(req_id)
        if fut and not fut.done():
            fut.set_result(approved)


ws_manager = ConnectionManager()
winston = WinstonCore(approval_callback=ws_manager.request_ui_approval)
active_speak_task: asyncio.Task[Any] | None = None
_tts_aborted = False


def _install_audio_abort_guards() -> None:
    try:
        import pygame
        if not getattr(pygame.mixer.music, "_winston_guarded", False):
            _orig_music_play = pygame.mixer.music.play

            def _guarded_music_play(*args: Any, **kwargs: Any) -> Any:
                if _tts_aborted:
                    return None
                return _orig_music_play(*args, **kwargs)

            pygame.mixer.music.play = _guarded_music_play  # type: ignore[method-assign]
            pygame.mixer.music._winston_guarded = True  # type: ignore[attr-defined]
    except Exception:
        pass


def _force_stop_audio_devices() -> None:
    try:
        import pygame
        if pygame.mixer.get_init():
            pygame.mixer.music.stop()
            pygame.mixer.stop()
    except Exception:
        pass
    try:
        import sounddevice as sd
        sd.stop()
    except Exception:
        pass
    try:
        ctypes.windll.winmm.mciSendStringW("stop all", None, 0, None)
    except Exception:
        pass


async def stop_winston_speaking() -> None:
    """Interrumpe al instante la voz de Winston (Barge-in)."""
    global active_speak_task, _tts_aborted
    _tts_aborted = True
    if hasattr(winston.voice, "stop"):
        try:
            winston.voice.stop()
        except Exception:
            pass
    if active_speak_task and not active_speak_task.done():
        active_speak_task.cancel()
        active_speak_task = None
    await asyncio.to_thread(_force_stop_audio_devices)
    await winston.events.publish("winston_state_changed", {"state": "idle"})
    await ws_manager.broadcast({"type": "state", "state": "idle"})


async def speak_tracked(text: str) -> None:
    """Reproduce la voz rastreando la tarea para poder interrumpirla en cualquier momento."""
    global active_speak_task, _tts_aborted
    await stop_winston_speaking()
    if not winston.voice.enabled or not text.strip():
        return

    _tts_aborted = False
    _install_audio_abort_guards()

    async def _run() -> None:
        try:
            await ws_manager.broadcast({"type": "state", "state": "speaking"})
            await winston.voice.speak_if_enabled(text)
        except asyncio.CancelledError:
            await asyncio.to_thread(_force_stop_audio_devices)
        finally:
            await ws_manager.broadcast({"type": "state", "state": "idle"})

    active_speak_task = asyncio.create_task(_run())
    await active_speak_task


async def _stream_and_speak(user_prompt: str, images: list[str] | None = None) -> None:
    """Procesa la petición emitiendo cada token en vivo al HUD y locuta al finalizar."""
    msg_id = str(uuid.uuid4())
    await ws_manager.broadcast({"type": "reply_start", "id": msg_id})

    async def _on_chunk(chunk: str) -> None:
        await ws_manager.broadcast({
            "type": "reply_chunk",
            "id": msg_id,
            "chunk": chunk,
        })

    reply = await winston.process_user_input(user_prompt, on_chunk=_on_chunk, images=images)
    await ws_manager.broadcast({"type": "reply_end", "id": msg_id, "text": reply})
    await speak_tracked(reply)


async def handle_wake_word_command(spoken_text: str) -> None:
    """Procesa un comando recibido tras decir 'Winston'."""
    try:
        await stop_winston_speaking()
        await ws_manager.broadcast({"type": "user_spoken", "text": spoken_text})
        await _stream_and_speak(spoken_text)
    except Exception as e:
        logger.exception("Error procesando comando Wake Word")
        await ws_manager.broadcast({"type": "reply", "text": f"⚠️ Error al procesar voz: {e}"})


def _bind_winston_events() -> None:
    async def on_state_changed(payload: dict[str, Any]) -> None:
        state = payload.get("state", "idle")
        if state == "listening":
            await asyncio.to_thread(_force_stop_audio_devices)
        await ws_manager.broadcast({"type": "state", "state": state})

    async def on_audio_level(payload: dict[str, Any]) -> None:
        await ws_manager.broadcast({"type": "audio_level", "level": payload.get("level", 0.0)})

    async def on_game_mode(payload: dict[str, Any]) -> None:
        await ws_manager.broadcast({"type": "game_mode", "enabled": payload.get("enabled", False)})

    async def on_agent_plan(payload: dict[str, Any]) -> None:
        await ws_manager.broadcast({"type": "agent_plan", "plan": payload.get("plan", [])})

    async def on_agent_step(payload: dict[str, Any]) -> None:
        await ws_manager.broadcast({
            "type": "agent_step",
            "step": payload.get("step"),
            "total": payload.get("total"),
            "action": payload.get("action"),
        })

    async def on_memories_updated(_: dict[str, Any]) -> None:
        await ws_manager.broadcast({"type": "memories", "items": winston.memory.list_memories()})

    winston.events.subscribe("winston_state_changed", on_state_changed)
    winston.events.subscribe("audio_level", on_audio_level)
    winston.events.subscribe("game_mode_changed", on_game_mode)
    winston.events.subscribe("agent_plan_created", on_agent_plan)
    winston.events.subscribe("agent_step_started", on_agent_step)
    winston.events.subscribe("memories_updated", on_memories_updated)


_bind_winston_events()


async def _check_updates_background() -> None:
    info = await updater.check_for_updates()
    if info:
        await ws_manager.broadcast({"type": "update_available", "update": info})


async def _check_ollama_background() -> None:
    status = await user_settings.ensure_ollama_ready(winston.ai.model)
    await ws_manager.broadcast({"type": "ollama_status", "ollama": status})

async def _on_timers_updated(timers: list[dict[str, Any]]) -> None:
    await ws_manager.broadcast({"type": "timers_updated", "timers": timers})


async def _on_timer_fired(timer_info: dict[str, Any]) -> None:
    user_name = str(user_settings.get("user_name", "Usuario")).strip() or "Usuario"
    label = str(timer_info.get("label", "Temporizador"))
    alert_text = f"⏰ ¡Tiempo cumplido, {user_name}! Aviso: {label}."
    await ws_manager.broadcast({"type": "timer_finished", "timer": timer_info, "text": alert_text})
    await ws_manager.broadcast({"type": "reply", "text": alert_text})
    if winston.voice.enabled:
        await speak_tracked(f"Atención {user_name}, ha terminado el temporizador: {label}.")
    else:
        await winston.events.publish("winston_state_changed", {"state": "speaking"})
        await asyncio.sleep(2.5)
        await winston.events.publish("winston_state_changed", {"state": "idle"})


@app.on_event("startup")
async def startup_event() -> None:
    timer_manager.set_callbacks(_on_timers_updated, _on_timer_fired)
    await winston.start()
    asyncio.create_task(asyncio.to_thread(winston.voice.listener._get_model))
    asyncio.create_task(_check_ollama_background())
    asyncio.create_task(_check_updates_background())
    winston.voice.start_wake_word_loop(handle_wake_word_command)


@app.on_event("shutdown")
async def shutdown_event() -> None:
    await stop_winston_speaking()
    await winston.stop()


@app.get("/")
async def serve_hud() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/overlay")
async def serve_overlay() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "overlay.html"))


async def _process_chat_task(user_text: str, attachment: dict[str, Any] | None = None) -> None:
    try:
        await stop_winston_speaking()
        full_prompt = user_text
        images: list[str] | None = None

        if attachment and attachment.get("data_base64"):
            uploads_dir = settings.data_dir / "uploads"
            extracted, image_b64 = await process_uploaded_attachment(
                str(attachment.get("name", "archivo")),
                str(attachment["data_base64"]),
                uploads_dir,
            )
            if image_b64:
                images = [image_b64]
            instruction = user_text or "Analiza el archivo o imagen adjunta y explícame lo más importante."
            full_prompt = f"{instruction}\n\n{extracted}"

        await _stream_and_speak(full_prompt, images=images)
    except Exception as e:
        logger.exception("Error procesando chat escrito")
        await ws_manager.broadcast({"type": "reply", "text": f"⚠️ Error interno: {e}"})


async def _process_listen_task() -> None:
    try:
        await stop_winston_speaking()
        spoken = await winston.voice.listen()
        if not spoken:
            await ws_manager.broadcast({"type": "voice_empty"})
            return
        await ws_manager.broadcast({"type": "user_spoken", "text": spoken})
        await _stream_and_speak(spoken)
    except Exception as e:
        logger.exception("Error en botón Hablar ahora")
        await ws_manager.broadcast({"type": "reply", "text": f"⚠️ Error en voz: {e}"})


async def _run_update_task() -> None:
    async def report(status: str, progress: int) -> None:
        await ws_manager.broadcast({
            "type": "update_progress",
            "status": status,
            "progress": progress,
        })

    await updater.download_and_install(report)


async def _run_model_pull_task(model_name: str) -> None:
    async def report(status: str, progress: int) -> None:
        await ws_manager.broadcast({
            "type": "model_pull_progress",
            "status": status,
            "progress": progress,
        })

    ok = await user_settings.pull_model(model_name, report)
    if ok:
        await ws_manager.broadcast({"type": "ollama_status", "ollama": user_settings.ollama_status})


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await ws_manager.connect(websocket)
    await websocket.send_json({
        "type": "init",
        "name": settings.winston_name,
        "version": settings.app_version,
        "user_name": user_settings.get("user_name", "Usuario"),
        "model": winston.ai.model,
        "tts_voice": winston.voice.speaker.voice,
        "autostart_windows": user_settings.get("autostart_windows", False),
        "ollama_status": user_settings.ollama_status,
        "voice_enabled": winston.voice.enabled,
        "wake_word_enabled": winston.voice.wake_word_enabled,
        "game_mode": winston.game_mode,
        "overlay_mode": ws_manager.overlay_mode,
        "memories": winston.memory.list_memories(),
        "timers": timer_manager.get_serialized_timers(),
        "update_available": updater.available_update,
    })

    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type", "")

            if msg_type == "approval_response":
                ws_manager.resolve_approval(
                    str(data.get("id", "")),
                    bool(data.get("approved", False)),
                )

            elif msg_type == "stop_speaking":
                asyncio.create_task(stop_winston_speaking())

            elif msg_type == "start_update":
                asyncio.create_task(_run_update_task())

            elif msg_type == "save_settings":
                saved = user_settings.save(data.get("settings", {}))
                winston.apply_user_settings()
                status = await user_settings.ensure_ollama_ready(winston.ai.model)
                await ws_manager.broadcast({
                    "type": "settings_updated",
                    "user_name": saved["user_name"],
                    "model": winston.ai.model,
                    "tts_voice": winston.voice.speaker.voice,
                    "autostart_windows": saved["autostart_windows"],
                    "ollama": status,
                })

            elif msg_type == "check_ollama":
                asyncio.create_task(_check_ollama_background())

            elif msg_type == "pull_model":
                target = str(data.get("model", winston.ai.model)).strip()
                if target:
                    asyncio.create_task(_run_model_pull_task(target))

            elif msg_type == "report_bug":
             try:
                 res = await asyncio.to_thread(user_settings.prepare_bug_report)
                 await websocket.send_json({
                     "type": "bug_report_ready",
                     "url": res["url"],
                 })
             except Exception as e:
                 logger.exception("Error preparando reporte de fallo")
                 await websocket.send_json({
                     "type": "reply",
                     "text": f"⚠️ No se pudo preparar el reporte: {e}",
                 })

            elif msg_type == "chat":
                user_text = str(data.get("text", "")).strip()
                attachment = data.get("attachment")
                if user_text or attachment:
                    asyncio.create_task(_process_chat_task(user_text, attachment))

            elif msg_type == "listen":
                asyncio.create_task(_process_listen_task())

            elif msg_type == "toggle_voice":
                active = winston.voice.toggle_voice()
                await ws_manager.broadcast({"type": "voice_status", "enabled": active})
                if active:
                    asyncio.create_task(speak_tracked("Sistemas de voz en línea."))
                else:
                    asyncio.create_task(stop_winston_speaking())

            elif msg_type == "toggle_wake_word":
                active = winston.voice.toggle_wake_word()
                await ws_manager.broadcast({"type": "wake_word_status", "enabled": active})

            elif msg_type == "toggle_game_mode":
                new_state = not winston.game_mode
                asyncio.create_task(winston.set_game_mode(new_state))

            elif msg_type == "set_overlay_mode":
                mode = str(data.get("mode", "both"))
                if mode in {"both", "border", "orb", "none"}:
                    ws_manager.overlay_mode = mode
                    await winston.events.publish("overlay_mode", {"mode": mode})
                    await ws_manager.broadcast({"type": "overlay_mode", "mode": mode})

            elif msg_type == "add_memory":
                content = str(data.get("content", "")).strip()
                if content:
                    winston.memory.add_manual_memory(content)
                    await ws_manager.broadcast({"type": "memories", "items": winston.memory.list_memories()})

            elif msg_type == "delete_memory":
                mem_id = int(data.get("id", 0))
                if mem_id > 0:
                    winston.memory.remove_memory(mem_id)
                    await ws_manager.broadcast({"type": "memories", "items": winston.memory.list_memories()})

            elif msg_type == "cancel_timer":
                tid = str(data.get("id", "")).strip()
                if tid:
                    await timer_manager.cancel_by_id(tid)

    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)