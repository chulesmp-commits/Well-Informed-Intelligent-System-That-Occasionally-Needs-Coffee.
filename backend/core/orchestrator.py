import asyncio
from loguru import logger
from backend.core.config import settings
from backend.core.events import EventBus
from backend.core.user_settings import user_settings
from backend.memory.manager import MemoryManager
from backend.pc_control.executor import PCController, ApprovalCallback
from backend.agent.autonomous import AutonomousAgent
from backend.voice.manager import VoiceManager
from backend.ai.engine import AIEngine, ChunkCallback


class WinstonCore:
    """Núcleo central que coordina todos los subsistemas de Winston."""

    def __init__(self, approval_callback: ApprovalCallback | None = None) -> None:
        self.name = settings.winston_name
        self.events = EventBus()
        self.memory = MemoryManager()
        self.pc_control = PCController(approval_callback=approval_callback)
        self.agent = AutonomousAgent(events=self.events, pc_control=self.pc_control)
        self.voice = VoiceManager(events=self.events)
        self.ai = AIEngine(
            memory=self.memory,
            pc_control=self.pc_control,
            agent_callback=self.run_autonomous_goal,
        )
        self.apply_user_settings()
        self.is_running = False
        self.game_mode = False

    def apply_user_settings(self) -> None:
        """Sincroniza el modelo de IA y la voz neural con data/settings.json."""
        saved_model = str(user_settings.get("ai_model", settings.default_ai_model)).strip()
        saved_voice = str(user_settings.get("tts_voice", settings.tts_voice)).strip()
        if saved_model:
            self.ai.model = saved_model
        if saved_voice:
            self.voice.speaker.voice = saved_voice

    async def start(self) -> None:
        self.is_running = True
        total_memories = len(self.memory.list_memories())
        logger.info(f"{self.name} Core inicializado (Modelo: {self.ai.model} | Recuerdos: {total_memories}).")
        await self.events.publish("system_started", {"name": self.name})

    async def set_game_mode(self, enabled: bool) -> bool:
        """Activa/desactiva Modo Juego: vacía la VRAM de la GPU y pausa escucha/overlay."""
        self.game_mode = enabled
        self.voice.game_mode = enabled
        self.voice._sync_listener_flags()
        if enabled:
            await self.ai.unload_model()
            await self.events.publish("winston_state_changed", {"state": "game_mode"})
        else:
            await self.events.publish("winston_state_changed", {"state": "idle"})
        await self.events.publish("game_mode_changed", {"enabled": enabled})
        return self.game_mode

    async def run_autonomous_goal(self, goal: str) -> str:
        await self.events.publish("winston_state_changed", {"state": "agent_working"})
        try:
            return await self.agent.run_goal(goal)
        finally:
            await self.events.publish("winston_state_changed", {"state": "idle"})

    async def _extract_memories_background(self, text: str) -> None:
        try:
            new_memories = await self.memory.extract_memories_from_message(text)
            if new_memories:
                await self.events.publish("memories_updated", {"added": new_memories})
        except Exception as e:
            logger.debug(f"Extracción de memoria omitida: {e}")

    async def process_user_input(
        self,
        text: str,
        on_chunk: ChunkCallback | None = None,
        images: list[str] | None = None,
    ) -> str:
        user_name = str(user_settings.get("user_name", "Usuario")).strip() or "Usuario"
        lower = text.lower().strip(" .¡!¿?")
        if any(p in lower for p in ["activa el modo juego", "activar modo juego", "modo juego activado"]):
            await self.set_game_mode(True)
            msg = f"Modo Juego activado, {user_name}. He vaciado la memoria de la GPU y pausado los sensores."
            if on_chunk is not None:
                await on_chunk(msg)
            return msg
        if any(p in lower for p in ["desactiva el modo juego", "salir del modo juego", "desactivar modo juego"]):
            await self.set_game_mode(False)
            msg = "Modo Juego desactivado. Todos los sistemas de Winston vuelven a estar operativos."
            if on_chunk is not None:
                await on_chunk(msg)
            return msg

        await self.events.publish("user_message_received", {"text": text})
        await self.events.publish("winston_state_changed", {"state": "thinking"})

        try:
            reply = await self.ai.generate_reply(text, on_chunk=on_chunk, images=images)
        finally:
            await self.events.publish("winston_state_changed", {"state": "idle"})

        asyncio.create_task(self._extract_memories_background(text))
        await self.events.publish("winston_reply_ready", {"text": reply})
        return reply

    async def stop(self) -> None:
        self.is_running = False
        await self.voice.stop_wake_word_loop()
        logger.info(f"{self.name} Core detenido.")
        await self.events.publish("system_stopped", {})