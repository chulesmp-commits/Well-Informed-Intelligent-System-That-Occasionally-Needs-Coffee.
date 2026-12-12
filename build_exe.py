from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
from PIL import Image, ImageDraw
from backend.core.version import APP_VERSION

ROOT_DIR = Path(__file__).resolve().parent
ASSETS_DIR = ROOT_DIR / "assets"
DIST_DIR = ROOT_DIR / "dist"
DIST_APP_DIR = DIST_DIR / "WINSTON"


def generate_official_icon(ico_path: Path) -> None:
    """Dibuja el emblema oficial de W.I.N.S.T.O.N. en alta resolución y lo exporta como .ico multicapa."""
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    size = 1024
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    draw.ellipse((32, 32, size - 32, size - 32), fill=(7, 11, 20, 255))
    draw.ellipse((44, 44, size - 44, size - 44), outline=(56, 189, 248, 255), width=26)

    for start_deg in (20, 140, 260):
        draw.arc(
            (108, 108, size - 108, size - 108),
            start=start_deg,
            end=start_deg + 82,
            fill=(125, 211, 252, 235),
            width=22,
        )

    draw.ellipse((175, 175, size - 175, size - 175), outline=(14, 165, 233, 190), width=12)
    draw.ellipse((235, 235, size - 235, size - 235), fill=(12, 74, 110, 220), outline=(186, 230, 253, 255), width=10)

    w_points = [
        (320, 390),
        (395, 650),
        (512, 465),
        (629, 650),
        (704, 390),
    ]
    draw.line(w_points, fill=(248, 250, 252, 255), width=46, joint="curve")

    sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
    img.save(str(ico_path), format="ICO", sizes=sizes)
    print(f"[OK] Icono oficial generado en: {ico_path}")


def create_release_zip() -> Path:
    """Empaqueta dist/WINSTON sin datos personales (data/ ni .env) listo para subir a GitHub Releases."""
    zip_path = DIST_DIR / f"WINSTON-v{APP_VERSION}.zip"
    if zip_path.exists():
        zip_path.unlink()

    excluded_top = {"data", ".env", "_update_temp", "_apply_update.bat"}
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in DIST_APP_DIR.rglob("*"):
            rel = item.relative_to(DIST_APP_DIR)
            if rel.parts[0] in excluded_top:
                continue
            if item.is_file():
                zf.write(item, arcname=str(Path("WINSTON") / rel))

    print(f"[OK] Paquete limpio para GitHub Releases creado en: {zip_path}")
    return zip_path


def copy_user_data() -> None:
    """Copia .env y la carpeta data/ (memoria SQLite y sesiones web) junto al .exe local."""
    if not DIST_APP_DIR.exists():
        return

    env_src = ROOT_DIR / ".env"
    if env_src.exists():
        shutil.copy2(env_src, DIST_APP_DIR / ".env")
        print("[OK] Archivo .env copiado a dist/WINSTON/")

    data_src = ROOT_DIR / "data"
    data_dst = DIST_APP_DIR / "data"
    if data_src.exists():
        shutil.copytree(data_src, data_dst, dirs_exist_ok=True)
        print("[OK] Recuerdos y sesiones guardadas copiados a dist/WINSTON/data/")


def create_desktop_shortcut(exe_path: Path, ico_path: Path) -> None:
    """Crea un acceso directo oficial en el Escritorio de Windows."""
    desktop = Path.home() / "Desktop"
    if not desktop.exists():
        return
    shortcut_path = desktop / "W.I.N.S.T.O.N..lnk"
    ps_cmd = (
        f"$ws = New-Object -ComObject WScript.Shell; "
        f"$sc = $ws.CreateShortcut('{shortcut_path}'); "
        f"$sc.TargetPath = '{exe_path}'; "
        f"$sc.WorkingDirectory = '{exe_path.parent}'; "
        f"$sc.IconLocation = '{ico_path},0'; "
        f"$sc.Description = 'W.I.N.S.T.O.N. — Asistente Personal IA'; "
        f"$sc.Save()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], check=False)
    print(f"[OK] Acceso directo creado en el Escritorio: {shortcut_path}")


def build() -> None:
    ico_path = ASSETS_DIR / "winston.ico"
    generate_official_icon(ico_path)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name",
        "WINSTON",
        "--icon",
        str(ico_path),
        "--add-data",
        f"{ROOT_DIR / 'frontend'};frontend",
        "--add-data",
        f"{ASSETS_DIR};assets",
        "--collect-all",
        "rapidocr_onnxruntime",
        "--collect-all",
        "faster_whisper",
        "--collect-all",
        "ctranslate2",
        "--collect-all",
        "certifi",
        "--collect-all",
        "ddgs",
        "--hidden-import",
        "pystray._win32",
        "--hidden-import",
        "PIL._tkinter_finder",
        "--hidden-import",
        "comtypes",
        "--hidden-import",
        "pycaw",
        str(ROOT_DIR / "backend" / "main.py"),
    ]

    print(f"[INFO] Compilando WINSTON.exe v{APP_VERSION}...")
    subprocess.run(cmd, cwd=str(ROOT_DIR), check=True)

    # Primero genera el .zip limpio para GitHub (antes de copiar tus datos personales)
    release_zip = create_release_zip()

    # Después copia tus datos locales a dist/WINSTON/
    copy_user_data()
    exe_path = DIST_APP_DIR / "WINSTON.exe"
    create_desktop_shortcut(exe_path, ico_path)
    print(f"\n[COMPLETADO] Ejecutable local: {exe_path}")
    print(f"[GITHUB RELEASE] Sube este archivo a GitHub: {release_zip}")


if __name__ == "__main__":
    build()