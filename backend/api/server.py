import asyncio
import uuid
from typing import Any
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger
from backend.core.config import BASE_DIR, settings
from backend.core.orchestrator import WinstonCore
from backend.core.updater import updater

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


async def handle_wake_word_command(spoken_text: str) -> None:
    """Procesa un comando recibido tras decir 'Winston'."""
    try:
        await ws_manager.broadcast({"type": "user_spoken", "text": spoken_text})
        reply = await winston.process_user_input(spoken_text)
        await ws_manager.broadcast({"type": "reply", "text": reply})
        await winston.voice.speak_if_enabled(reply)
    except Exception as e:
        logger.exception("Error procesando comando Wake Word")
        await ws_manager.broadcast({"type": "reply", "text": f"⚠️ Error al procesar voz: {e}"})


def _bind_winston_events() -> None:
    async def on_state_changed(payload: dict[str, Any]) -> None:
        await ws_manager.broadcast({"type": "state", "state": payload.get("state", "idle")})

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


@app.on_event("startup")
async def startup_event() -> None:
    await winston.start()
    asyncio.create_task(asyncio.to_thread(winston.voice.listener._get_model))
    asyncio.create_task(_check_updates_background())
    winston.voice.start_wake_word_loop(handle_wake_word_command)


@app.on_event("shutdown")
async def shutdown_event() -> None:
    await winston.stop()


@app.get("/")
async def serve_hud() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/overlay")
async def serve_overlay() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "overlay.html"))


async def _process_chat_task(user_text: str) -> None:
    try:
        reply = await winston.process_user_input(user_text)
        await ws_manager.broadcast({"type": "reply", "text": reply})
        await winston.voice.speak_if_enabled(reply)
    except Exception as e:
        logger.exception("Error procesando chat escrito")
        await ws_manager.broadcast({"type": "reply", "text": f"⚠️ Error interno: {e}"})


async def _process_listen_task() -> None:
    try:
        spoken = await winston.voice.listen()
        if not spoken:
            await ws_manager.broadcast({"type": "voice_empty"})
            return
        await ws_manager.broadcast({"type": "user_spoken", "text": spoken})
        reply = await winston.process_user_input(spoken)
        await ws_manager.broadcast({"type": "reply", "text": reply})
        await winston.voice.speak_if_enabled(reply)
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


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await ws_manager.connect(websocket)
    await websocket.send_json({
        "type": "init",
        "name": settings.winston_name,
        "version": settings.app_version,
        "model": winston.ai.model,
        "voice_enabled": winston.voice.enabled,
        "wake_word_enabled": winston.voice.wake_word_enabled,
        "game_mode": winston.game_mode,
        "overlay_mode": ws_manager.overlay_mode,
        "memories": winston.memory.list_memories(),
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

            elif msg_type == "start_update":
                asyncio.create_task(_run_update_task())

            elif msg_type == "chat":
                user_text = str(data.get("text", "")).strip()
                if user_text:
                    asyncio.create_task(_process_chat_task(user_text))

            elif msg_type == "listen":
                asyncio.create_task(_process_listen_task())

            elif msg_type == "toggle_voice":
                active = winston.voice.toggle_voice()
                await ws_manager.broadcast({"type": "voice_status", "enabled": active})
                if active:
                    asyncio.create_task(winston.voice.speak_if_enabled("Sistemas de voz en línea."))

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

    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)