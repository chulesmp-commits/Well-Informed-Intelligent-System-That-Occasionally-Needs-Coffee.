import asyncio
from collections import deque
import queue
import re
import threading
import time
from typing import Awaitable, Callable
import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel
from loguru import logger

LevelCallback = Callable[[float], Awaitable[None]]

WAKE_VARIANTS = ("winston", "guinston", "wiston", "winstone", "huinston", "wilson")


class VoiceListener:
    """Captura voz desde el micrófono de forma continua y detecta 'Winston' sin cortes."""

    def __init__(self, model_size: str = "base", sample_rate: int = 16000) -> None:
        self.model_size = model_size
        self.sample_rate = sample_rate
        self._whisper: WhisperModel | None = None
        self.is_busy = False
        self.wake_active = True
        self._wake_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=2)
        self._stream_thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def _get_model(self) -> WhisperModel:
        if self._whisper is None:
            self._whisper = WhisperModel(self.model_size, device="cpu", compute_type="int8")
            logger.info(f"Modelo Whisper '{self.model_size}' cargado en memoria.")
        return self._whisper

    def start_continuous_capture(self) -> None:
        """Arranca el hilo de captura continua del micrófono."""
        if self._stream_thread is None or not self._stream_thread.is_alive():
            self._stop_event.clear()
            self._stream_thread = threading.Thread(target=self._wake_stream_worker, daemon=True)
            self._stream_thread.start()

    def stop_continuous_capture(self) -> None:
        self._stop_event.set()

    def _wake_stream_worker(self) -> None:
        """Mantiene el flujo de audio abierto y envía frases completas al detectar voz."""
        chunk_samples = int(self.sample_rate * 0.08)  # 80 ms
        threshold = 0.008

        while not self._stop_event.is_set():
            if self.is_busy or not self.wake_active:
                time.sleep(0.15)
                continue

            pre_roll: deque[np.ndarray] = deque(maxlen=6)  # ~0.48 s previos
            chunks: list[np.ndarray] = []
            triggered = False
            silence_elapsed = 0.0
            phrase_start = 0.0

            try:
                with sd.InputStream(samplerate=self.sample_rate, channels=1, dtype="float32") as stream:
                    while not self._stop_event.is_set() and not self.is_busy and self.wake_active:
                        chunk, _ = stream.read(chunk_samples)
                        mono = chunk.flatten()
                        rms = float(np.sqrt(np.mean(mono**2)))

                        if rms >= threshold:
                            if not triggered:
                                triggered = True
                                phrase_start = time.monotonic()
                                chunks.extend(pre_roll)
                                pre_roll.clear()
                            silence_elapsed = 0.0
                            chunks.append(mono)
                        elif triggered:
                            chunks.append(mono)
                            silence_elapsed += 0.08
                            if silence_elapsed >= 0.85 or (time.monotonic() - phrase_start) >= 6.0:
                                audio = np.concatenate(chunks)
                                chunks.clear()
                                triggered = False
                                silence_elapsed = 0.0
                                if audio.size >= int(self.sample_rate * 0.35):
                                    if self._wake_queue.full():
                                        try:
                                            self._wake_queue.get_nowait()
                                        except queue.Empty:
                                            pass
                                    self._wake_queue.put_nowait(audio)
                        else:
                            pre_roll.append(mono)
            except Exception as e:
                logger.debug(f"Reintentando flujo de micrófono: {e}")
                time.sleep(0.5)

    def _record_until_silence(
        self,
        loop: asyncio.AbstractEventLoop,
        on_level: LevelCallback | None = None,
        silence_threshold: float = 0.008,
        silence_duration: float = 1.3,
        max_duration: float = 18.0,
    ) -> np.ndarray:
        chunk_samples = int(self.sample_rate * 0.08)
        recorded_chunks: list[np.ndarray] = []
        speech_started = False
        silence_elapsed = 0.0
        start_time = time.monotonic()

        with sd.InputStream(samplerate=self.sample_rate, channels=1, dtype="float32") as stream:
            while True:
                if time.monotonic() - start_time > max_duration:
                    break

                chunk, _ = stream.read(chunk_samples)
                mono = chunk.flatten()
                rms = float(np.sqrt(np.mean(mono**2)))

                if on_level:
                    normalized = min(1.0, rms * 18.0)
                    asyncio.run_coroutine_threadsafe(on_level(normalized), loop)

                if rms >= silence_threshold:
                    speech_started = True
                    silence_elapsed = 0.0
                    recorded_chunks.append(mono)
                elif speech_started:
                    recorded_chunks.append(mono)
                    silence_elapsed += 0.08
                    if silence_elapsed >= silence_duration:
                        break

        if not recorded_chunks:
            return np.array([], dtype=np.float32)
        return np.concatenate(recorded_chunks)

    async def listen_and_transcribe(self, on_level: LevelCallback | None = None) -> str:
        self.is_busy = True
        loop = asyncio.get_running_loop()
        try:
            await asyncio.sleep(0.12)  # Cede el micrófono desde el hilo continuo
            model = await asyncio.to_thread(self._get_model)
            audio = await asyncio.to_thread(self._record_until_silence, loop, on_level)

            if audio.size < int(self.sample_rate * 0.35):
                return ""

            def _transcribe() -> str:
                segments, _ = model.transcribe(audio, language="es", vad_filter=True)
                return " ".join(seg.text.strip() for seg in segments).strip()

            return await asyncio.to_thread(_transcribe)
        finally:
            self.is_busy = False
            if on_level:
                await on_level(0.0)

    async def check_wake_word_once(self) -> tuple[bool, str]:
        """Analiza la siguiente frase capturada por el flujo continuo buscando 'Winston'."""
        if self.is_busy:
            return False, ""

        try:
            audio = await asyncio.to_thread(self._wake_queue.get, True, 0.4)
        except queue.Empty:
            return False, ""

        model = await asyncio.to_thread(self._get_model)

        def _transcribe_short() -> str:
            segments, _ = model.transcribe(audio, language="es", vad_filter=True)
            return " ".join(seg.text.strip() for seg in segments).strip()

        text = await asyncio.to_thread(_transcribe_short)
        if not text:
            return False, ""

        logger.debug(f"Audio captado en segundo plano: '{text}'")
        lower = text.lower()

        for variant in WAKE_VARIANTS:
            if variant in lower:
                remainder = re.sub(rf"(?i)^.*?{variant}[,.:;¡!¿?\s]*", "", text).strip()
                return True, remainder

        return False, ""