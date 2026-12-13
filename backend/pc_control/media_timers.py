import asyncio
import ctypes
import time
import uuid
from typing import Any, Awaitable, Callable
from loguru import logger

TimerUpdateCallback = Callable[[list[dict[str, Any]]], Awaitable[None]]
TimerFireCallback = Callable[[dict[str, Any]], Awaitable[None]]

VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

MEDIA_ACTIONS: dict[str, tuple[int, str]] = {
    "play_pause": (VK_MEDIA_PLAY_PAUSE, "Reproducción alternada (Play / Pausa)."),
    "next": (VK_MEDIA_NEXT_TRACK, "Saltando a la siguiente pista."),
    "previous": (VK_MEDIA_PREV_TRACK, "Volviendo a la pista anterior."),
    "stop": (VK_MEDIA_STOP, "Reproducción multimedia detenida."),
}

MEDIA_TIMERS_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "control_media",
            "description": (
                "Controla la reproducción multimedia global de Windows (Spotify, YouTube, VLC, reproductor) "
                "aunque esté en segundo plano o minimizada: pausar, reanudar, siguiente canción o anterior."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["play_pause", "next", "previous", "stop"],
                        "description": "Acción multimedia: 'play_pause', 'next', 'previous' o 'stop'.",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_timer",
            "description": (
                "Crea un temporizador o aviso con cuenta atrás en segundo plano que avisará por voz "
                "y en pantalla al cumplirse el tiempo (ej. 'avísame en 15 minutos', 'temporizador de 30 segundos')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "minutes": {
                        "type": "number",
                        "description": "Minutos de espera (puede ser decimal, ej. 0.5 para 30 segundos, o 0 si se indican segundos).",
                    },
                    "seconds": {
                        "type": "number",
                        "description": "Segundos adicionales de espera (opcional, por defecto 0).",
                    },
                    "label": {
                        "type": "string",
                        "description": "Motivo o nombre breve del aviso (ej. 'Revisar el horno', 'Descanso de estudio').",
                    },
                },
                "required": ["minutes"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_timers",
            "description": "Consulta cuánto tiempo les queda a los temporizadores activos actualmente.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_timer",
            "description": "Cancela un temporizador activo por su nombre o cancela todos si se indica 'todos'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "label_or_all": {
                        "type": "string",
                        "description": "Nombre del temporizador a cancelar o 'todos' para detenerlos todos.",
                    },
                },
                "required": ["label_or_all"],
            },
        },
    },
]

MEDIA_TIMER_TOOL_NAMES = {t["function"]["name"] for t in MEDIA_TIMERS_TOOLS_SCHEMA}


def _send_media_key(vk_code: int) -> None:
    user32 = ctypes.windll.user32
    user32.keybd_event(vk_code, 0, KEYEVENTF_EXTENDEDKEY, 0)
    user32.keybd_event(vk_code, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)


def _format_duration(total_seconds: int) -> str:
    mins, secs = divmod(max(0, total_seconds), 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}h {mins:02d}m {secs:02d}s"
    if mins > 0:
        return f"{mins}m {secs:02d}s"
    return f"{secs}s"


class TimerManager:
    """Gestiona temporizadores asíncronos con cuenta atrás en vivo y alertas habladas."""

    def __init__(self) -> None:
        self.timers: dict[str, dict[str, Any]] = {}
        self.on_update: TimerUpdateCallback | None = None
        self.on_fire: TimerFireCallback | None = None

    def set_callbacks(
        self,
        on_update: TimerUpdateCallback,
        on_fire: TimerFireCallback,
    ) -> None:
        self.on_update = on_update
        self.on_fire = on_fire

    def get_serialized_timers(self) -> list[dict[str, Any]]:
        now = time.time()
        items: list[dict[str, Any]] = []
        for tid, entry in list(self.timers.items()):
            remaining = max(0, int(round(entry["end_ts"] - now)))
            items.append({
                "id": tid,
                "label": entry["label"],
                "end_ts": entry["end_ts"],
                "remaining_seconds": remaining,
            })
        items.sort(key=lambda x: x["end_ts"])
        return items

    async def _notify_update(self) -> None:
        if self.on_update is not None:
            await self.on_update(self.get_serialized_timers())

    async def create_timer(self, total_seconds: float, label: str) -> str:
        clean_seconds = max(1.0, float(total_seconds))
        clean_label = label.strip() or "Temporizador"
        tid = str(uuid.uuid4())[:8]
        end_ts = time.time() + clean_seconds

        async def _countdown() -> None:
            try:
                await asyncio.sleep(clean_seconds)
                fired = self.timers.pop(tid, None)
                await self._notify_update()
                if fired and self.on_fire is not None:
                    await self.on_fire({
                        "id": tid,
                        "label": fired["label"],
                        "duration_seconds": int(round(clean_seconds)),
                    })
            except asyncio.CancelledError:
                pass

        task = asyncio.create_task(_countdown())
        self.timers[tid] = {
            "id": tid,
            "label": clean_label,
            "end_ts": end_ts,
            "task": task,
        }
        await self._notify_update()
        formatted = _format_duration(int(round(clean_seconds)))
        return f"Temporizador '{clean_label}' iniciado por {formatted}."

    def list_active(self) -> str:
        items = self.get_serialized_timers()
        if not items:
            return "No hay ningún temporizador activo en este momento."
        lines = [f"- {t['label']}: quedan {_format_duration(t['remaining_seconds'])}" for t in items]
        return "Temporizadores activos:\n" + "\n".join(lines)

    async def cancel_by_id(self, tid: str) -> bool:
        entry = self.timers.pop(tid, None)
        if not entry:
            return False
        task: asyncio.Task[Any] | None = entry.get("task")
        if task and not task.done():
            task.cancel()
        await self._notify_update()
        return True

    async def cancel_matching(self, query: str) -> str:
        if not self.timers:
            return "No hay temporizadores activos que cancelar."
        q = query.strip().lower()
        if q in {"todos", "all", "todo", "ninguno", ""}:
            count = len(self.timers)
            for entry in list(self.timers.values()):
                task: asyncio.Task[Any] | None = entry.get("task")
                if task and not task.done():
                    task.cancel()
            self.timers.clear()
            await self._notify_update()
            return f"Se han cancelado todos los temporizadores ({count})."

        for tid, entry in list(self.timers.items()):
            if q in entry["label"].lower() or q == tid.lower():
                await self.cancel_by_id(tid)
                return f"Temporizador '{entry['label']}' cancelado."

        return f"No encontré ningún temporizador activo que coincida con '{query}'."


timer_manager = TimerManager()


async def execute_media_timers_tool(tool_name: str, arguments: dict[str, Any]) -> str | None:
    if tool_name not in MEDIA_TIMER_TOOL_NAMES:
        return None

    if tool_name == "control_media":
        action = str(arguments.get("action", "play_pause")).strip().lower()
        if action not in MEDIA_ACTIONS:
            action = "play_pause"
        vk_code, msg = MEDIA_ACTIONS[action]
        await asyncio.to_thread(_send_media_key, vk_code)
        logger.info(f"Control multimedia ejecutado: {action}")
        return msg

    if tool_name == "set_timer":
        mins = float(arguments.get("minutes", 0) or 0)
        secs = float(arguments.get("seconds", 0) or 0)
        total = mins * 60.0 + secs
        if total <= 0:
            return "Indica una duración válida mayor que cero segundos."
        label = str(arguments.get("label", "Temporizador")).strip() or "Temporizador"
        return await timer_manager.create_timer(total, label)

    if tool_name == "list_timers":
        return timer_manager.list_active()

    if tool_name == "cancel_timer":
        target = str(arguments.get("label_or_all", "todos"))
        return await timer_manager.cancel_matching(target)

    return None