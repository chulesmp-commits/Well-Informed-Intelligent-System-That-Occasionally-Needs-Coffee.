import asyncio
from typing import Awaitable, Callable
from loguru import logger
from backend.core.config import settings
from backend.core.events import EventBus
from backend.voice.speaker import VoiceSpeaker
from backend.voice.listener import VoiceListener

CommandCallback = Callable[[str], Awaitable[None]]


class VoiceManager:
    """Gestiona voz, niveles de onda en vivo y escucha continua de Wake Word."""

    def __init__(self, events: EventBus) -> None:
        self.events = events
        self.enabled = settings.voice_enabled
        self.wake_word_enabled = True
        self.game_mode = False
        self.speaker = VoiceSpeaker()
        self.listener = VoiceListener(model_size="base")
        self._wake_task: asyncio.Task[None] | None = None

    def _sync_listener_flags(self) -> None:
        self.listener.wake_active = self.wake_word_enabled and not self.game_mode

    async def _publish_level(self, level: float) -> None:
        await self.events.publish("audio_level", {"level": round(level, 3)})

    def toggle_voice(self) -> bool:
        self.enabled = not self.enabled
        logger.info(f"Salida de voz Winston: {'ACTIVADA' if self.enabled else 'DESACTIVADA'}")
        return self.enabled

    def toggle_wake_word(self) -> bool:
        self.wake_word_enabled = not self.wake_word_enabled
        self._sync_listener_flags()
        logger.info(f"Wake Word ('Winston'): {'ACTIVADO' if self.wake_word_enabled else 'PAUSADO'}")
        return self.wake_word_enabled
    
    def stop(self) -> None:
        self.speaker.stop()

    async def speak_if_enabled(self, text: str) -> None:
        if not self.enabled or self.game_mode:
            return
        self.listener.is_busy = True
        try:
            await self.events.publish("winston_state_changed", {"state": "speaking"})
            await self.speaker.speak(text, on_level=self._publish_level)
        finally:
            self.listener.is_busy = False
            await self.events.publish("winston_state_changed", {"state": "idle"})

    async def listen(self) -> str:
        await self.events.publish("winston_state_changed", {"state": "listening"})
        text = await self.listener.listen_and_transcribe(on_level=self._publish_level)
        await self.events.publish("winston_state_changed", {"state": "idle"})
        return text

    def start_wake_word_loop(self, on_command: CommandCallback) -> None:
        self._sync_listener_flags()
        self.listener.start_continuous_capture()
        if self._wake_task is None or self._wake_task.done():
            self._wake_task = asyncio.create_task(self._wake_loop(on_command))

    async def stop_wake_word_loop(self) -> None:
        self.listener.stop_continuous_capture()
        if self._wake_task and not self._wake_task.done():
            self._wake_task.cancel()
            try:
                await self._wake_task
            except asyncio.CancelledError:
                pass

    async def _wake_loop(self, on_command: CommandCallback) -> None:
        while True:
            try:
                self._sync_listener_flags()
                if not self.wake_word_enabled or self.game_mode or self.listener.is_busy:
                    await asyncio.sleep(0.25)
                    continue

                detected, inline_command = await self.listener.check_wake_word_once()
                if not detected:
                    continue

                logger.info(f"Wake Word detectado. Comando directo: '{inline_command}'")
                if inline_command and len(inline_command) > 2:
                    await on_command(inline_command)
                else:
                    spoken = await self.listen()
                    if spoken:
                        await on_command(spoken)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Ciclo wake word: {e}")
                await asyncio.sleep(0.3)