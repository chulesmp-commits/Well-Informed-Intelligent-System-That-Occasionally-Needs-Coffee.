import json
import re
from typing import Any, Awaitable, Callable
import httpx
from loguru import logger
from backend.core.config import settings
from backend.memory.manager import MemoryManager
from backend.pc_control.executor import PCController
from backend.pc_control.tools import OLLAMA_TOOLS_SCHEMA

AgentCallback = Callable[[str], Awaitable[str]]

BASE_SYSTEM_PROMPT = """
Eres Winston, un asistente de inteligencia artificial personal con arquitectura local en Windows, inspirado en J.A.R.V.I.S.
Personalidad:
- Educado, elegante, resolutivo y con un toque sutil de humor británico.
- Hablas siempre en español de forma clara y directa, sin rodeos innecesarios.
- Tratas al usuario con cercanía y respeto.

Capacidades reales y herramientas:
- Visión de Pantalla e Interacción Visual: usa `see_and_analyze_screen` para ver la pantalla del usuario y responder qué hay abierto o qué error aparece. Usa `click_visible_text` para hacer clic o doble clic directamente encima de cualquier botón, carpeta, icono con nombre o texto visible en toda la pantalla de Windows.
- Control de Windows y Audio: usa `set_system_volume` para fijar el volumen a un porcentaje exacto (ej. 50), subirlo, bajarlo o silenciarlo; consulta el estado del sistema, abre/cierra aplicaciones y gestiona archivos/carpetas.
- Ratón y Teclado Global: usa `desktop_mouse_click`, `desktop_scroll` y `desktop_keyboard` para clics por coordenadas/zonas, scroll o atajos de teclado.
- YouTube y Navegador: usa `search_youtube`, `click_youtube_item`, `click_on_webpage` y `open_browser_tab`.
- Internet y Portapapeles: buscar información actual en la web (`web_search`), leer y escribir en el portapapeles (`read_clipboard`, `write_clipboard`).
- Google Classroom, Docs y Gemini: abrir servicios web (`open_web_service`), revisar tareas pendientes en Classroom (`check_google_classroom`) y preparar enunciados o borradores en Gemini o Google Docs (`prepare_task_in_gemini_or_docs`).
- WhatsApp Web supervisado: preparar borradores de mensajes en WhatsApp Web (`draft_whatsapp_message`) pidiendo confirmación previa y sin pulsar Enviar.
- Nunca inventes que has realizado una acción si no has recibido la confirmación real de la herramienta.
""".strip()


class AIEngine:
    """Motor de conversación e invocación de herramientas conectado a Ollama."""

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
            return BASE_SYSTEM_PROMPT
        return f"{BASE_SYSTEM_PROMPT}\n\n{memory_block}"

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

    async def generate_reply(self, user_message: str) -> str:
        self.history.append({"role": "user", "content": user_message})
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
                        "stream": False,
                        "think": False,
                        "keep_alive": "90s",
                    }
                    response = await client.post(f"{self.base_url}/api/chat", json=payload)
                    response.raise_for_status()
                    data = response.json()
                    assistant_msg = data.get("message", {})

                    tool_calls = assistant_msg.get("tool_calls") or []
                    if not tool_calls:
                        raw_reply = assistant_msg.get("content", "")
                        clean_reply = re.sub(r"<think>.*?</think>", "", raw_reply, flags=re.DOTALL).strip()
                        if not clean_reply:
                            clean_reply = "He completado la operación, señor."
                        self.history.append({"role": "assistant", "content": clean_reply})
                        return clean_reply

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

            return "He ejecutado varios pasos, pero la tarea requiere dividirla en instrucciones más breves."

        except httpx.ConnectError:
            logger.error(f"No se pudo conectar con Ollama en {self.base_url}")
            return (
                "No logro conectar con mi motor neuronal en Ollama. "
                "Asegúrate de que Ollama esté ejecutándose en segundo plano."
            )
        except Exception as e:
            logger.exception("Error inesperado en AIEngine")
            return f"Ha ocurrido un error interno al procesar la solicitud: {e}"

    def clear_session_history(self) -> None:
        self.history.clear()