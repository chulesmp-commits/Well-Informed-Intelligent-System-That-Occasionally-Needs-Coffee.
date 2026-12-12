from collections import defaultdict
from typing import Any, Callable, Coroutine
from loguru import logger

# Tipo de función asíncrona que escuchará eventos
EventHandler = Callable[[dict[str, Any]], Coroutine[Any, Any, None]]


class EventBus:
    """Bus de eventos interno para comunicar los módulos de Winston de forma desacoplada."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        """Registra una función para que se ejecute cuando ocurra un evento concreto."""
        self._subscribers[event_type].append(handler)
        logger.debug(f"Suscriptor añadido al evento '{event_type}': {handler.__qualname__}")

    async def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        """Emite un evento a todos los módulos suscritos."""
        data = payload or {}
        logger.debug(f"Evento emitido -> '{event_type}' | Datos: {list(data.keys())}")
        for handler in self._subscribers.get(event_type, []):
            try:
                await handler(data)
            except Exception as e:
                logger.error(f"Error en el manejador '{handler.__qualname__}' para '{event_type}': {e}")