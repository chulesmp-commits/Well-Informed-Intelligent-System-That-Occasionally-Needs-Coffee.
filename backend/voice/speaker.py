import asyncio
import re
import threading
from typing import Awaitable, Callable
import edge_tts
import miniaudio
import numpy as np
import sounddevice as sd
from loguru import logger
from backend.core.config import settings

LevelCallback = Callable[[float], Awaitable[None]]


class VoiceSpeaker:
    """Convierte respuestas en voz neural estilo mayordomo y emite niveles de onda en tiempo real."""

    def __init__(self) -> None:
        self.voice = settings.tts_voice
        self.rate = "-4%"
        self.pitch = "-3Hz"
        self.output_file = settings.data_dir / "winston_speech.mp3"
        self._current_stop_event: threading.Event | None = None

    def stop(self) -> None:
        """Detiene al instante la reproducción de voz en curso."""
        if self._current_stop_event is not None:
            self._current_stop_event.set()

    def _clean_for_speech(self, text: str) -> str:
        clean = re.sub(r"```.*?```", "Bloque de código omitido.", text, flags=re.DOTALL)
        clean = re.sub(r"[*#`_~>]", "", clean)
        clean = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", clean)
        clean = re.sub(r"\s+", " ", clean).strip()
        return clean

    async def speak(self, text: str, on_level: LevelCallback | None = None) -> None:
        spoken_text = self._clean_for_speech(text)
        if not spoken_text:
            return

        stop_event = threading.Event()
        self._current_stop_event = stop_event
        loop = asyncio.get_running_loop()

        try:
            settings.data_dir.mkdir(parents=True, exist_ok=True)
            communicate = edge_tts.Communicate(
                spoken_text,
                self.voice,
                rate=self.rate,
                pitch=self.pitch,
            )
            await communicate.save(str(self.output_file))
            if stop_event.is_set():
                return
            await asyncio.to_thread(self._play_with_levels, loop, on_level, stop_event)
        except asyncio.CancelledError:
            stop_event.set()
        except Exception as e:
            logger.error(f"Error en síntesis de voz (TTS): {e}")
        finally:
            if on_level:
                await on_level(0.0)

    def _play_with_levels(
        self,
        loop: asyncio.AbstractEventLoop,
        on_level: LevelCallback | None,
        stop_event: threading.Event,
    ) -> None:
        """Reproduce el MP3 vía sounddevice midiendo la amplitud cada 50 ms y abortando al instante si se solicita."""
        sample_rate = 24000
        decoded = miniaudio.decode_file(
            str(self.output_file),
            output_format=miniaudio.SampleFormat.FLOAT32,
            nchannels=1,
            sample_rate=sample_rate,
        )
        samples = np.frombuffer(decoded.samples, dtype=np.float32)
        chunk_size = int(sample_rate * 0.05)  # 50 ms (20 FPS)

        with sd.OutputStream(samplerate=sample_rate, channels=1, dtype="float32") as stream:
            for start in range(0, len(samples), chunk_size):
                if stop_event.is_set():
                    stream.abort()
                    break
                chunk = samples[start : start + chunk_size]
                if chunk.size == 0:
                    continue
                stream.write(chunk.reshape(-1, 1))
                if stop_event.is_set():
                    stream.abort()
                    break
                if on_level:
                    rms = float(np.sqrt(np.mean(chunk**2)))
                    normalized = min(1.0, rms * 5.5)
                    asyncio.run_coroutine_threadsafe(on_level(normalized), loop)