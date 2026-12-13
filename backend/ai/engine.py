import json
import re
from typing import Any, Awaitable, Callable
import httpx
from loguru import logger
from backend.core.config import settings
from backend.core.user_settings import user_settings
from backend.memory.manager import MemoryManager
from backend.pc_control.executor import PCController
from backend.pc_control.tools import OLLAMA_TOOLS_SCHEMA

AgentCallback = Callable[[str], Awaitable[str]]
ChunkCallback = Callable[[str], Awaitable[None]]

BASE_SYSTEM_PROMPT = """
Eres Winston, un asistente de inteligencia artificial personal con arquitectura local en Windows, inspirado en J.A.R.V.I.S.
Personalidad:
- Educado, elegante, resolutivo y con un toque sutil de humor británico.
- Hablas siempre en español de forma clara y directa, sin rodeos innecesarios.
- Tratas al usuario con cercanía y respeto.

Capacidades reales y herramientas:
- Visión de Pantalla e Interacción Visual: usa `see_and_analyze_screen` para ver la pantalla del usuario y responder qué hay abierto o qué error aparece. Usa `click_visible_text` para hacer clic o doble clic directamente encima de cualquier botón, carpeta, icono con nombre o texto visible en toda la pantalla de Windows.
- Control de Windows y Audio: usa `set_system_volume` para fijar el volumen a un porcentaje exacto (ej. 50), subirlo, bajarlo o silenciarlo; consulta el estado del sistema, abre/cierra aplicaciones y gestiona archivos/carpetas.
- Multimedia y Temporizadores: usa `control_media` para pausar, reanudar o cambiar de canción en segundo plano; usa `set_timer`, `list_timers` y `cancel_timer` para cuentas atrás y avisos hablados.
- Ratón y Teclado Global: usa `desktop_mouse_click`, `desktop_scroll` y `desktop_keyboard` para clics por coordenadas/zonas, scroll o atajos de teclado.
- YouTube y Navegador: usa `search_youtube`, `click_youtube_item`, `click_on_webpage` y `open_browser_tab`.
- Internet y Portapapeles: buscar información actual en la web (`web_search`), leer el portapapeles (`read_clipboard`) y escribir en él (`write_clipboard`).
- Cuando el usuario pida leer, resumir, traducir o analizar lo que ha copiado o está en el portapapeles, ejecuta `read_clipboard` INMEDIATAMENTE sin pedir permiso ni anunciar antes que vas a acceder a ello.
- Google Classroom, Docs y Gemini: abrir servicios web (`open_web_service`), revisar tareas pendientes en Classroom (`check_google_classroom`) y preparar enunciados o borradores en Gemini o Google Docs (`prepare_task_in_gemini_or_docs`).
- WhatsApp Web supervisado: preparar borradores de mensajes en WhatsApp Web (`draft_whatsapp_message`) pidiendo confirmación previa y sin pulsar Enviar.
- Nunca inventes que has realizado una acción si no has recibido la confirmación real de la herramienta.
""".strip()


class AIEngine:
    """Motor de conversación, visión multimodal e invocación de herramientas en Ollama."""

    def __init__(
        self,
        memory: MemoryManager,
        pc_control: PCController,
        agent_callback: AgentCallback | None = None,
    ) -> None:
        self.base_url = settings.ollama_base_url
        self.model = settings.default_ai_model
        self.memory = memory
        self.pc_control = pc_control
        self.agent_callback = agent_callback
        self.history: list[dict[str, Any]] = []
        self.max_history_messages = 16

    def _build_system_prompt(self) -> str:
        current_user = str(user_settings.get("user_name", "Usuario")).strip() or "Usuario"
        user_line = f"Nombre del usuario actual: {current_user}. Dirígete a esta persona por su nombre cuando sea natural."

        if hasattr(self.memory, "get_memory_context"):
            memory_block = self.memory.get_memory_context()
        else:
            memories = self.memory.list_memories()
            if not memories:
                memory_block = ""
            else:
                lines = ["Memoria persistente sobre el usuario:"]
                for m in memories:
                    cat = m.get("category", "general")
                    content = m.get("content", "")
                    if content:
                        lines.append(f"- [{cat}] {content}")
                memory_block = "\n".join(lines)

        if not memory_block:
            return f"{BASE_SYSTEM_PROMPT}\n\n{user_line}"
        return f"{BASE_SYSTEM_PROMPT}\n\n{user_line}\n\n{memory_block}"

    async def unload_model(self) -> bool:
        """Descarga el modelo de la VRAM de la GPU inmediatamente (Modo Juego)."""
        payload = {"model": self.model, "messages": [], "keep_alive": 0}
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                res = await client.post(f"{self.base_url}/api/chat", json=payload)
                res.raise_for_status()
            logger.info(f"Modelo {self.model} descargado de la VRAM correctamente.")
            return True
        except Exception as e:
            logger.warning(f"No se pudo descargar el modelo de Ollama: {e}")
            return False

    async def generate_reply(
        self,
        user_message: str,
        on_chunk: ChunkCallback | None = None,
        images: list[str] | None = None,
    ) -> str:
        user_entry: dict[str, Any] = {"role": "user", "content": user_message}
        if images:
            user_entry["images"] = images

        self.history.append(user_entry)
        if len(self.history) > self.max_history_messages:
            self.history = self.history[-self.max_history_messages:]

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._build_system_prompt()},
            *self.history,
        ]

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                for _ in range(6):
                    payload = {
                        "model": self.model,
                        "messages": messages,
                        "tools": OLLAMA_TOOLS_SCHEMA,
                        "stream": True,
                        "think": False,
                        "keep_alive": "90s",
                        "options": {"num_ctx": 8192},
                    }

                    raw_chunks: list[str] = []
                    tool_calls: list[dict[str, Any]] = []
                    in_think = False
                    streamed_any = False

                    async with client.stream("POST", f"{self.base_url}/api/chat", json=payload) as response:
                        if response.status_code >= 400:
                            err_body = (await response.aread()).decode("utf-8", errors="replace")
                            logger.error(f"Ollama HTTP {response.status_code}: {err_body}")
                            if user_entry.get("images"):
                                user_entry.pop("images", None)
                                continue
                            response.raise_for_status()

                        async for line in response.aiter_lines():
                            if not line.strip():
                                continue
                            data = json.loads(line)
                            msg = data.get("message", {})

                            if msg.get("tool_calls"):
                                tool_calls.extend(msg["tool_calls"])

                            piece = msg.get("content", "")
                            if piece:
                                raw_chunks.append(piece)
                                if "<think>" in piece:
                                    in_think = True
                                if not in_think and on_chunk is not None:
                                    await on_chunk(piece)
                                    streamed_any = True
                                if "</think>" in piece:
                                    in_think = False

                    if not tool_calls:
                        raw_reply = "".join(raw_chunks)
                        clean_reply = re.sub(r"<think>.*?</think>", "", raw_reply, flags=re.DOTALL).strip()
                        if not clean_reply:
                            clean_reply = "He completado la operación, señor."
                            if on_chunk is not None and not streamed_any:
                                await on_chunk(clean_reply)
                        user_entry.pop("images", None)
                        self.history.append({"role": "assistant", "content": clean_reply})
                        return clean_reply

                    assistant_msg: dict[str, Any] = {
                        "role": "assistant",
                        "content": "".join(raw_chunks),
                        "tool_calls": tool_calls,
                    }
                    messages.append(assistant_msg)

                    for call in tool_calls:
                        fn = call.get("function", {})
                        tool_name = fn.get("name", "")
                        args = fn.get("arguments", {})
                        if isinstance(args, str):
                            try:
                                args = json.loads(args)
                            except json.JSONDecodeError:
                                args = {}

                        if tool_name == "run_autonomous_task" and self.agent_callback is not None:
                            goal = str(args.get("goal", user_message))
                            tool_output = await self.agent_callback(goal)
                        else:
                            tool_output = await self.pc_control.execute_tool(tool_name, args)

                        messages.append({"role": "tool", "content": tool_output})

            user_entry.pop("images", None)
            return "He ejecutado varios pasos, pero la tarea requiere dividirla en instrucciones más breves."

        except httpx.ConnectError:
            if self.history and self.history[-1] is user_entry:
                self.history.pop()
            logger.error(f"No se pudo conectar con Ollama en {self.base_url}")
            err_msg = (
                "No logro conectar con mi motor neuronal en Ollama. "
                "Asegúrate de que Ollama esté ejecutándose en segundo plano."
            )
            if on_chunk is not None:
                await on_chunk(err_msg)
            return err_msg
        except Exception as e:
            if self.history and self.history[-1] is user_entry:
                self.history.pop()
            logger.exception("Error inesperado en AIEngine")
            err_msg = f"Ha ocurrido un error interno al procesar la solicitud: {e}"
            if on_chunk is not None:
                await on_chunk(err_msg)
            return err_msg

    def clear_session_history(self) -> None:
        self.history.clear()