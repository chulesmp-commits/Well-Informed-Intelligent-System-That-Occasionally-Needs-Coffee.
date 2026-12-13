import asyncio
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Awaitable, Callable
import psutil
from loguru import logger
from backend.web_automation.tools_ext import execute_web_tool
from backend.pc_control.desktop_input import execute_desktop_input_tool
from backend.pc_control.screen_vision import execute_screen_vision_tool
from backend.pc_control.media_timers import execute_media_timers_tool

ApprovalCallback = Callable[[str, dict[str, Any]], Awaitable[bool]]

APP_ALIASES: dict[str, str] = {
    "bloc de notas": "notepad.exe",
    "notepad": "notepad.exe",
    "calculadora": "calc.exe",
    "calc": "calc.exe",
    "explorador": "explorer.exe",
    "explorador de archivos": "explorer.exe",
    "cmd": "cmd.exe",
    "terminal": "wt.exe",
    "powershell": "powershell.exe",
    "paint": "mspaint.exe",
    "administrador de tareas": "taskmgr.exe",
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "discord": "Discord.exe",
    "spotify": "Spotify.exe",
    "steam": "steam.exe",
    "code": "Code.exe",
    "vscode": "Code.exe",
    "visual studio code": "Code.exe",
}


class PCController:
    """Ejecutor de herramientas de Windows con Autonomía Supervisada y soporte Web."""

    def __init__(self, approval_callback: ApprovalCallback | None = None) -> None:
        self.approval_callback = approval_callback
        self.safe_tools = {
            "get_system_status",
            "list_directory",
            "read_file",
            "open_application",
            "open_file",
        }
        self.approval_tools = {
            "close_application",
            "create_file",
            "delete_file",
            "create_directory",
        }

    def _resolve_path(self, raw_path: str) -> Path:
        """Resuelve rutas relativas o alias comunes (Escritorio, Documentos, Descargas)."""
        cleaned = raw_path.strip().strip('"').strip("'")
        home = Path.home()

        lower = cleaned.lower()
        if lower in {"escritorio", "desktop", "~/desktop", "~/escritorio"}:
            return home / "Desktop"
        if lower in {"documentos", "documents", "~/documents", "~/documentos"}:
            return home / "Documents"
        if lower in {"descargas", "downloads", "~/downloads", "~/descargas"}:
            return home / "Downloads"

        if lower.startswith(("escritorio/", "escritorio\\")):
            return home / "Desktop" / cleaned[11:]
        if lower.startswith(("documentos/", "documentos\\")):
            return home / "Documents" / cleaned[11:]
        if lower.startswith(("descargas/", "descargas\\")):
            return home / "Downloads" / cleaned[10:]

        path = Path(cleaned).expanduser()
        if not path.is_absolute():
            path = (home / path).resolve()
        return path

    async def execute_tool(self, tool_name: str, arguments: dict[str, Any]) -> str:
        """Enruta y ejecuta herramientas web (Fase 9) o herramientas locales de Windows."""
        try:

            
            media_timer_res = await execute_media_timers_tool(tool_name, arguments)
            if media_timer_res is not None:
                return media_timer_res

            web_result = await execute_web_tool(tool_name, arguments, self.approval_callback)
            if web_result is not None:
                return web_result
            
            desktop_result = await execute_desktop_input_tool(tool_name, arguments, self.approval_callback)
            if desktop_result is not None:
                return desktop_result

            vision_result = await execute_screen_vision_tool(tool_name, arguments)
            if vision_result is not None:
               return vision_result

            if tool_name in self.approval_tools:
                if self.approval_callback is None:
                    return f"Acción '{tool_name}' bloqueada: no hay canal de autorización disponible."
                approved = await self.approval_callback(tool_name, arguments)
                if not approved:
                    logger.warning(f"Usuario denegó la herramienta: {tool_name}")
                    return f"Acción '{tool_name}' denegada por el usuario."

            if tool_name == "get_system_status":
                return await asyncio.to_thread(self._get_system_status)
            if tool_name == "list_directory":
                return await asyncio.to_thread(self._list_directory, str(arguments.get("path", "Desktop")))
            if tool_name == "read_file":
                return await asyncio.to_thread(self._read_file, str(arguments.get("path", "")))
            if tool_name == "open_application":
                return await asyncio.to_thread(self._open_application, str(arguments.get("app_name", "")))
            if tool_name == "close_application":
                return await asyncio.to_thread(self._close_application, str(arguments.get("process_name", "")))
            if tool_name == "create_file":
                return await asyncio.to_thread(
                    self._create_file,
                    str(arguments.get("path", "")),
                    str(arguments.get("content", "")),
                )
            if tool_name == "open_file":
                return await asyncio.to_thread(self._open_file, str(arguments.get("path", "")))
            if tool_name == "delete_file":
                return await asyncio.to_thread(self._delete_file, str(arguments.get("path", "")))
            if tool_name == "create_directory":
                return await asyncio.to_thread(self._create_directory, str(arguments.get("path", "")))

            return f"Herramienta desconocida: '{tool_name}'."
        except Exception as e:
            logger.exception(f"Error ejecutando herramienta '{tool_name}'")
            return f"Error al ejecutar '{tool_name}': {e}"

    def _get_system_status(self) -> str:
        cpu = psutil.cpu_percent(interval=0.4)
        ram = psutil.virtual_memory()
        disk = psutil.disk_usage("C:\\")
        ram_used_gb = ram.used / (1024**3)
        ram_total_gb = ram.total / (1024**3)
        disk_free_gb = disk.free / (1024**3)
        disk_total_gb = disk.total / (1024**3)
        return (
            f"Estado del sistema:\n"
            f"- CPU en uso: {cpu:.1f}%\n"
            f"- RAM: {ram_used_gb:.1f} GB / {ram_total_gb:.1f} GB ({ram.percent:.1f}%)\n"
            f"- Disco C: {disk_free_gb:.1f} GB libres de {disk_total_gb:.1f} GB"
        )

    def _list_directory(self, raw_path: str) -> str:
        target = self._resolve_path(raw_path or "Desktop")
        if not target.exists() or not target.is_dir():
            return f"La carpeta '{target}' no existe."
        items: list[str] = []
        for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:60]:
            prefix = "[CARPETA]" if entry.is_dir() else "[ARCHIVO]"
            items.append(f"{prefix} {entry.name}")
        if not items:
            return f"La carpeta '{target}' está vacía."
        return f"Contenido de '{target}':\n" + "\n".join(items)

    def _read_file(self, raw_path: str) -> str:
        target = self._resolve_path(raw_path)
        if not target.exists() or not target.is_file():
            return f"El archivo '{target}' no existe."
        binary_exts = {
            ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".ico",
            ".pdf", ".zip", ".rar", ".7z", ".exe", ".dll", ".mp3", ".mp4", ".wav",
        }
        if target.suffix.lower() in binary_exts:
            return f"El archivo '{target.name}' es binario ({target.suffix}) y no debe leerse como texto plano."
        content = target.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
        return f"Contenido de '{target.name}':\n{content[:4000]}"

    def _open_application(self, app_name: str) -> str:
        clean = app_name.strip()
        executable = APP_ALIASES.get(clean.lower(), clean)
        try:
            os.startfile(executable)  # type: ignore[attr-defined]
            return f"Aplicación '{clean}' iniciada correctamente."
        except Exception:
            subprocess.Popen(executable, shell=True)
            return f"Comando de apertura enviado para '{clean}'."

    def _close_application(self, process_name: str) -> str:
        clean = process_name.strip()
        target = APP_ALIASES.get(clean.lower(), clean)
        if not target.lower().endswith(".exe"):
            target += ".exe"
        result = subprocess.run(
            ["taskkill", "/F", "/IM", target],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return f"Proceso '{target}' cerrado correctamente."
        return f"No se pudo cerrar '{target}' (puede que no estuviera abierto)."

    def _create_file(self, raw_path: str, content: str) -> str:
        target = self._resolve_path(raw_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Archivo creado correctamente en '{target}'."

    def _open_file(self, raw_path: str) -> str:
        target = self._resolve_path(raw_path)
        if not target.exists():
            return f"No se encontró el archivo o carpeta '{target}'."
        os.startfile(str(target))  # type: ignore[attr-defined]
        return f"Abierto en Windows: '{target}'."

    def _delete_file(self, raw_path: str) -> str:
        target = self._resolve_path(raw_path)
        if not target.exists():
            return f"No existe '{target}'."
        if target.is_dir():
            shutil.rmtree(target)
            return f"Carpeta eliminada: '{target}'."
        target.unlink()
        return f"Archivo eliminado: '{target}'."

    def _create_directory(self, raw_path: str) -> str:
        target = self._resolve_path(raw_path)
        target.mkdir(parents=True, exist_ok=True)
        return f"Carpeta creada en '{target}'."