import asyncio
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Awaitable, Callable
import zipfile
import httpx
from loguru import logger
from backend.core.config import APP_DIR, settings

ProgressCallback = Callable[[str, int], Awaitable[None]]


def _parse_version(raw: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", raw)
    if not nums:
        return (0, 0, 0)
    return tuple(int(n) for n in nums[:4])


class GitHubUpdater:
    """Comprueba nuevas Releases en GitHub, descarga el .zip y actualiza WINSTON.exe sin borrar data/."""

    def __init__(self) -> None:
        self.available_update: dict[str, Any] | None = None
        self.is_updating: bool = False

    async def check_for_updates(self) -> dict[str, Any] | None:
        repo = settings.github_repo.strip()
        if not repo or "TU_USUARIO" in repo or "/" not in repo:
            return None

        api_url = f"https://api.github.com/repos/{repo}/releases/latest"
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "WINSTON-AutoUpdater",
        }

        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                resp = await client.get(api_url, headers=headers)
                if resp.status_code != 200:
                    return None
                release = resp.json()

            tag_name = str(release.get("tag_name", "")).strip()
            if not tag_name:
                return None

            local_ver = _parse_version(settings.app_version)
            remote_ver = _parse_version(tag_name)

            if remote_ver <= local_ver:
                self.available_update = None
                return None

            zip_url = ""
            for asset in release.get("assets", []):
                name = str(asset.get("name", "")).lower()
                if name.endswith(".zip"):
                    zip_url = str(asset.get("browser_download_url", ""))
                    break

            if not zip_url:
                return None

            raw_notes = str(release.get("body", "")).strip()
            short_notes = raw_notes.splitlines()[0][:140] if raw_notes else "Mejoras y correcciones nuevas."

            self.available_update = {
                "current_version": settings.app_version,
                "latest_version": tag_name.lstrip("vV"),
                "tag_name": tag_name,
                "notes": short_notes,
                "download_url": zip_url,
                "is_frozen": bool(getattr(sys, "frozen", False)),
            }
            logger.info(f"Nueva actualización detectada en GitHub: {tag_name}")
            return self.available_update
        except Exception as e:
            logger.debug(f"No se pudo comprobar actualizaciones en GitHub: {e}")
            return None

    async def download_and_install(self, on_progress: ProgressCallback) -> None:
        if self.is_updating or not self.available_update:
            return

        if not getattr(sys, "frozen", False):
            await on_progress(
                "Estás en modo código fuente (VS Code). Ejecuta 'git pull' o 'python build_exe.py'.",
                0,
            )
            return

        self.is_updating = True
        temp_dir = APP_DIR / "_update_temp"
        zip_path = temp_dir / "winston_update.zip"
        extract_dir = temp_dir / "extracted"

        try:
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)
            extract_dir.mkdir(parents=True, exist_ok=True)

            download_url = self.available_update["download_url"]
            await on_progress("Descargando actualización desde GitHub...", 5)

            async with httpx.AsyncClient(timeout=180.0, follow_redirects=True) as client:
                async with client.stream("GET", download_url) as resp:
                    resp.raise_for_status()
                    total = int(resp.headers.get("content-length", 0))
                    downloaded = 0
                    last_pct = 5

                    with open(zip_path, "wb") as f:
                        async for chunk in resp.aiter_bytes(chunk_size=65536):
                            f.write(chunk)
                            downloaded += len(chunk)
                            if total > 0:
                                pct = min(80, 5 + int((downloaded / total) * 75))
                                if pct >= last_pct + 5:
                                    last_pct = pct
                                    await on_progress(f"Descargando actualización... {pct}%", pct)

            await on_progress("Extrayendo archivos nuevos...", 85)
            await asyncio.to_thread(self._extract_zip, zip_path, extract_dir)

            exe_candidates = list(extract_dir.rglob("WINSTON.exe"))
            if not exe_candidates:
                raise RuntimeError("El archivo .zip de GitHub no contiene WINSTON.exe.")
            source_dir = exe_candidates[0].parent

            await on_progress("Aplicando actualización y reiniciando Winston...", 95)
            await asyncio.sleep(0.6)
            self._launch_updater_script(source_dir, temp_dir)
            os._exit(0)
        except Exception as e:
            self.is_updating = False
            logger.exception("Error durante la actualización automática")
            await on_progress(f"Error al actualizar: {e}", -1)

    @staticmethod
    def _extract_zip(zip_path: Path, extract_dir: Path) -> None:
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extract_dir)

    @staticmethod
    def _launch_updater_script(source_dir: Path, temp_dir: Path) -> None:
        bat_path = APP_DIR / "_apply_update.bat"
        exe_path = APP_DIR / "WINSTON.exe"
        script = (
            "@echo off\r\n"
            "timeout /t 2 /nobreak > nul\r\n"
            f'robocopy "{source_dir}" "{APP_DIR}" /E /IS /IT /XD data _update_temp /XF .env _apply_update.bat > nul\r\n'
            f'rmdir /s /q "{temp_dir}" > nul 2>&1\r\n'
            f'start "" "{exe_path}"\r\n'
            'del "%~f0"\r\n'
        )
        bat_path.write_text(script, encoding="utf-8")
        subprocess.Popen(
            ["cmd.exe", "/c", str(bat_path)],
            cwd=str(APP_DIR),
            creationflags=0x08000000,
        )


updater = GitHubUpdater()