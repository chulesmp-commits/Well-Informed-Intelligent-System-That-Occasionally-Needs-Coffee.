import asyncio
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from typing import Any, Awaitable, Callable
import webbrowser
import winreg
import httpx
from loguru import logger
import pyperclip
from backend.core.config import settings

PullProgressCallback = Callable[[str, int], Awaitable[None]]

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "WINSTON"


class UserSettingsManager:
    """Gestiona ajustes locales por usuario (data/settings.json), inicio con Windows, Ollama y reportes."""

    def __init__(self) -> None:
        self.file_path: Path = settings.data_dir / "settings.json"
        self.data: dict[str, Any] = self._load()
        self.ollama_status: dict[str, Any] = {
            "status": "checking",
            "message": "Comprobando Ollama...",
            "installed_models": [],
            "model_ready": True,
        }

    def _defaults(self) -> dict[str, Any]:
        return {
            "user_name": "Jesús",
            "ai_model": settings.default_ai_model,
            "tts_voice": settings.tts_voice,
            "autostart_windows": self.is_autostart_enabled(),
        }

    def _load(self) -> dict[str, Any]:
        defaults = self._defaults()
        if not self.file_path.exists():
            return defaults
        try:
            raw = json.loads(self.file_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                defaults.update({k: v for k, v in raw.items() if v is not None})
        except Exception as e:
            logger.warning(f"No se pudo leer {self.file_path}, usando valores por defecto: {e}")
        defaults["autostart_windows"] = self.is_autostart_enabled()
        return defaults

    def save(self, updates: dict[str, Any]) -> dict[str, Any]:
        if "user_name" in updates:
            name = str(updates["user_name"]).strip()
            if name:
                self.data["user_name"] = name[:40]

        if "ai_model" in updates:
            model = str(updates["ai_model"]).strip()
            if model:
                self.data["ai_model"] = model[:80]

        if "tts_voice" in updates:
            voice = str(updates["tts_voice"]).strip()
            if voice:
                self.data["tts_voice"] = voice[:80]

        if "autostart_windows" in updates:
            enabled = bool(updates["autostart_windows"])
            self.set_autostart_windows(enabled)
            self.data["autostart_windows"] = self.is_autostart_enabled()

        settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.file_path.write_text(
            json.dumps(self.data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return dict(self.data)

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    @staticmethod
    def is_autostart_enabled() -> bool:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
                return bool(val)
        except FileNotFoundError:
            return False
        except Exception:
            return False

    @staticmethod
    def set_autostart_windows(enabled: bool) -> bool:
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH) as key:
                if enabled:
                    if getattr(sys, "frozen", False):
                        cmd = f'"{sys.executable}"'
                    else:
                        cmd = f'"{sys.executable}" -m backend.main'
                    winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(key, RUN_VALUE_NAME)
                    except FileNotFoundError:
                        pass
            return True
        except Exception as e:
            logger.error(f"Error configurando inicio automático en Windows: {e}")
            return False

    @staticmethod
    def _find_ollama_executable() -> str | None:
        found = shutil.which("ollama")
        if found:
            return found
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            candidate = Path(local_app) / "Programs" / "Ollama" / "ollama.exe"
            if candidate.exists():
                return str(candidate)
        return None

    async def _fetch_ollama_tags(self) -> list[str] | None:
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.get(f"{settings.ollama_base_url}/api/tags")
                if resp.status_code != 200:
                    return None
                payload = resp.json()
                models = payload.get("models") or []
                return [str(m.get("name", "")) for m in models if m.get("name")]
        except Exception:
            return None

    async def ensure_ollama_ready(self, target_model: str | None = None) -> dict[str, Any]:
        active_model = (target_model or str(self.data.get("ai_model", settings.default_ai_model))).strip()
        installed = await self._fetch_ollama_tags()

        if installed is None:
            ollama_bin = self._find_ollama_executable()
            if not ollama_bin:
                self.ollama_status = {
                    "status": "not_installed",
                    "message": "Ollama no está instalado o no responde. Instálalo desde ollama.com.",
                    "installed_models": [],
                    "model_ready": False,
                }
                return self.ollama_status

            logger.info("Ollama no respondía; iniciando servidor en segundo plano...")
            try:
                subprocess.Popen(
                    [ollama_bin, "serve"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=0x08000000,
                )
            except Exception as e:
                logger.warning(f"No se pudo lanzar ollama serve: {e}")

            for _ in range(18):
                await asyncio.sleep(0.5)
                installed = await self._fetch_ollama_tags()
                if installed is not None:
                    break

        if installed is None:
            self.ollama_status = {
                "status": "unreachable",
                "message": "No se pudo arrancar el servicio de Ollama. Ábrelo manualmente e inténtalo de nuevo.",
                "installed_models": [],
                "model_ready": False,
            }
            return self.ollama_status

        normalized_installed = {m.lower() for m in installed}
        normalized_installed.update({m.split(":")[0].lower() for m in installed if m.endswith(":latest")})
        target_lower = active_model.lower()
        model_found = (
            target_lower in normalized_installed
            or f"{target_lower}:latest" in normalized_installed
        )

        if not model_found:
            self.ollama_status = {
                "status": "missing_model",
                "message": f"El modelo '{active_model}' no está descargado en Ollama.",
                "installed_models": installed,
                "model_ready": False,
            }
        else:
            self.ollama_status = {
                "status": "ready",
                "message": f"Ollama en línea ({active_model}).",
                "installed_models": installed,
                "model_ready": True,
            }
        return self.ollama_status

    async def pull_model(self, model_name: str, on_progress: PullProgressCallback) -> bool:
        clean_model = model_name.strip()
        if not clean_model:
            return False
        await on_progress(f"Conectando con Ollama para descargar '{clean_model}'...", 2)
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream(
                    "POST",
                    f"{settings.ollama_base_url}/api/pull",
                    json={"name": clean_model, "stream": True},
                ) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        data = json.loads(line)
                        if data.get("error"):
                            await on_progress(f"Error: {data['error']}", -1)
                            return False
                        status = str(data.get("status", "Descargando..."))
                        total = int(data.get("total", 0))
                        completed = int(data.get("completed", 0))
                        pct = int((completed / total) * 100) if total > 0 else 10
                        await on_progress(f"{status} ({pct}%)", min(99, pct))

            await self.ensure_ollama_ready(clean_model)
            await on_progress(f"Modelo '{clean_model}' descargado y listo.", 100)
            return True
        except Exception as e:
            logger.exception("Error descargando modelo en Ollama")
            await on_progress(f"No se pudo descargar '{clean_model}': {e}", -1)
            return False

    def prepare_bug_report(self) -> dict[str, str]:
        log_path = settings.data_dir / "winston.log"
        home_dir = str(Path.home())
        raw_lines: list[str] = []

        if log_path.exists():
            try:
                all_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                raw_lines = all_lines[-65:]
            except Exception as e:
                raw_lines = [f"(No se pudo leer winston.log: {e})"]
        else:
            raw_lines = ["(Sin archivo winston.log registrado todavía)"]

        sanitized_lines: list[str] = []
        sanitized_lines: list[str] = []
        for line in raw_lines:
         if "Evento emitido -> 'audio_level'" in line:
             continue
         if "Audio captado en segundo plano:" in line:
             line = line.split("Audio captado en segundo plano:", 1)[0] + "Audio captado en segundo plano: [OMITIDO]"
         clean = line.replace(home_dir, r"C:\Users\[USUARIO]")
         clean = re.sub(
             r"[A-Za-z]:\\Users\\[^\\/\s]+",
             lambda _: r"C:\Users\[USUARIO]",
             clean,
         )
         sanitized_lines.append(clean)
        sanitized_lines = sanitized_lines[-50:]

        report_body = (
            f"### Entorno\n"
            f"- **Versión Winston:** v{settings.app_version}\n"
            f"- **Sistema:** {platform.system()} {platform.release()}\n"
            f"- **Modelo configurado:** `{self.data.get('ai_model', settings.default_ai_model)}`\n\n"
            f"### Descripción del fallo o sugerencia\n"
            f"*(Escribe aquí qué estabas haciendo cuando ocurrió)*\n\n"
            f"### Últimas líneas de registro (`winston.log`)\n"
            f"```text\n" + "\n".join(sanitized_lines) + "\n```\n"
        )

        try:
            pyperclip.copy(report_body)
        except Exception:
            try:
                subprocess.run(
                    ["powershell", "-NoProfile", "-Command", "Set-Clipboard"],
                    input=report_body,
                    text=True,
                    timeout=3,
                )
            except Exception as e:
                logger.warning(f"No se pudo copiar reporte al portapapeles: {e}")

        repo = settings.github_repo.strip()
        issues_url = f"https://github.com/{repo}/issues/new?title=Reporte+Winston+v{settings.app_version}"
        try:
         os.startfile(issues_url)  # type: ignore[attr-defined]
        except Exception:
         webbrowser.open(issues_url)
        return {"url": issues_url, "preview": report_body}

user_settings = UserSettingsManager() 