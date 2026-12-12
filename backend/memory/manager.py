import json
import re
from typing import Any
import httpx
from loguru import logger
from backend.core.config import settings
from backend.memory.database import MemoryDatabase

MEMORY_EXTRACTOR_PROMPT = """
Eres el subsistema de memoria de Winston. Analiza el último mensaje del usuario y extrae ÚNICAMENTE hechos relevantes sobre el usuario, sus preferencias, sus proyectos o eventos importantes.

Reglas estrictas:
1. Ignora saludos ("hola", "¿qué tal?"), preguntas generales ("¿qué hora es?") o charla sin datos personales/útiles.
2. Si no hay nada relevante que recordar, responde exactamente: []
3. Clasifica cada dato en:
   - "permanente": nombre, profesión, gustos, hardware, proyectos a largo plazo, personas cercanas.
   - "temporal": tareas de hoy/esta semana, estados pasajeros ("estoy cansado", "mañana tengo reunión").
4. Responde ÚNICAMENTE con una lista JSON válida, sin texto extra ni bloques markdown.

Ejemplo de salida válida:
[{"content": "El usuario se llama Jesús", "category": "personal", "is_temporary": false}]
""".strip()


class MemoryManager:
    """Coordina la memoria persistente, recuperación de contexto y extracción automática."""

    def __init__(self) -> None:
        self.db = MemoryDatabase()

    def get_memory_context_block(self) -> str:
        """Formatea los recuerdos guardados para inyectarlos en el prompt de Winston."""
        memories = self.db.get_all_memories()
        if not memories:
            return "Aún no tienes recuerdos guardados sobre el usuario."

        lines = ["RECUERDOS PERSISTENTES SOBRE EL USUARIO:"]
        for m in memories:
            tag = "Temporal" if m["is_temporary"] else "Permanente"
            lines.append(f"- [{tag} | {m['category']}] {m['content']}")
        return "\n".join(lines)

    def add_manual_memory(self, content: str, category: str = "manual", is_temporary: bool = False) -> int:
        mem_id = self.db.add_memory(content=content, category=category, is_temporary=is_temporary)
        logger.info(f"Recuerdo #{mem_id} guardado manualmente: {content}")
        return mem_id

    def list_memories(self) -> list[dict[str, Any]]:
        return self.db.get_all_memories()

    def edit_memory(self, memory_id: int, new_content: str) -> bool:
        updated = self.db.update_memory(memory_id, new_content)
        if updated:
            logger.info(f"Recuerdo #{memory_id} actualizado a: {new_content}")
        return updated

    def remove_memory(self, memory_id: int) -> bool:
        deleted = self.db.delete_memory(memory_id)
        if deleted:
            logger.info(f"Recuerdo #{memory_id} eliminado.")
        return deleted

    def record_turn(self, role: str, content: str) -> None:
        """Guarda un mensaje en el historial persistente."""
        self.db.save_message(role, content)

    def load_recent_conversation(self, limit: int = 12) -> list[dict[str, str]]:
        """Recupera los últimos mensajes de sesiones anteriores."""
        return self.db.get_recent_messages(limit=limit)

    async def extract_memories_from_message(self, user_message: str) -> list[str]:
        """Analiza el mensaje del usuario con Ollama para extraer recuerdos nuevos sin duplicar."""
        # Ignoramos mensajes muy cortos (ej. "ok", "gracias")
        if len(user_message.strip()) < 8:
            return []

        existing = [m["content"].lower() for m in self.db.get_all_memories()]
        context_hint = f"Recuerdos ya existentes (NO los repitas): {existing}\n\nMensaje del usuario: {user_message}"

        payload = {
            "model": settings.default_ai_model,
            "messages": [
                {"role": "system", "content": MEMORY_EXTRACTOR_PROMPT},
                {"role": "user", "content": context_hint},
            ],
            "stream": False,
            "think": False,
        }

        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(f"{settings.ollama_base_url}/api/chat", json=payload)
                response.raise_for_status()
                raw = response.json().get("message", {}).get("content", "").strip()

            # Limpiamos posibles etiquetas <think> o bloques ```json
            raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
            raw = raw.replace("```json", "").replace("```", "").strip()

            extracted = json.loads(raw)
            if not isinstance(extracted, list):
                return []

            saved_items: list[str] = []
            for item in extracted:
                content = str(item.get("content", "")).strip()
                if not content or content.lower() in existing:
                    continue
                category = str(item.get("category", "general")).strip()
                is_temp = bool(item.get("is_temporary", False))
                self.db.add_memory(content=content, category=category, is_temporary=is_temp)
                saved_items.append(content)
                logger.info(f"Nuevo recuerdo extraído automáticamente: '{content}' (temporal={is_temp})")

            return saved_items

        except Exception as e:
            logger.debug(f"No se extrajeron recuerdos en este turno: {e}")
            return []