import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any
from loguru import logger
from backend.core.config import settings


class MemoryDatabase:
    """Capa de persistencia local usando SQLite."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (settings.data_dir / "winston_memory.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """Crea las tablas necesarias si aún no existen."""
        with self._get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL,
                    category TEXT DEFAULT 'general',
                    is_temporary INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS chat_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                )
            """)
            conn.commit()
        logger.debug(f"Base de datos de memoria verificada en {self.db_path}")

    # --- GESTIÓN DE RECUERDOS (HECHOS Y PREFERENCIAS) ---

    def add_memory(self, content: str, category: str = "general", is_temporary: bool = False) -> int:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._get_connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO memories (content, category, is_temporary, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (content.strip(), category, int(is_temporary), now, now),
            )
            conn.commit()
            return cursor.lastrowid or 0

    def get_all_memories(self) -> list[dict[str, Any]]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT id, content, category, is_temporary, created_at, updated_at FROM memories ORDER BY id ASC"
            ).fetchall()
            return [dict(row) for row in rows]

    def update_memory(self, memory_id: int, new_content: str) -> bool:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._get_connection() as conn:
            cursor = conn.execute(
                "UPDATE memories SET content = ?, updated_at = ? WHERE id = ?",
                (new_content.strip(), now, memory_id),
            )
            conn.commit()
            return cursor.rowcount > 0

    def delete_memory(self, memory_id: int) -> bool:
        with self._get_connection() as conn:
            cursor = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            conn.commit()
            return cursor.rowcount > 0

    # --- GESTIÓN DE HISTORIAL DE CONVERSACIÓN ---

    def save_message(self, role: str, content: str) -> None:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._get_connection() as conn:
            conn.execute(
                "INSERT INTO chat_history (role, content, timestamp) VALUES (?, ?, ?)",
                (role, content, now),
            )
            conn.commit()

    def get_recent_messages(self, limit: int = 12) -> list[dict[str, str]]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT role, content FROM chat_history ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            # Invertimos el orden para devolverlos cronológicamente (del más antiguo al más reciente)
            return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]

    def clear_chat_history(self) -> None:
        with self._get_connection() as conn:
            conn.execute("DELETE FROM chat_history")
            conn.commit()