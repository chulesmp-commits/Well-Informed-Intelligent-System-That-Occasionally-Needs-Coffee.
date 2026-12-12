import asyncio
import base64
from io import BytesIO
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile
from loguru import logger
from PIL import Image

TEXT_EXTENSIONS = {
    ".txt", ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".json",
    ".md", ".csv", ".log", ".xml", ".yaml", ".yml", ".ini", ".cfg", ".bat",
    ".ps1", ".sh", ".sql", ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs",
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def _sanitize_text(text: str, max_chars: int = 8000) -> str:
    """Elimina bytes nulos y caracteres de control que provocan error 400 en Ollama."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffd]", "", text)
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars] + "\n... [Contenido truncado a 8.000 caracteres]"
    return cleaned


def _extract_docx_text(file_path: Path) -> str:
    with zipfile.ZipFile(file_path, "r") as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for p in root.iter():
        if p.tag.endswith("}p"):
            texts = [t.text for t in p.iter() if p.tag.endswith("}t") and t.text]
            if texts:
                paragraphs.append("".join(texts))
    return "\n".join(paragraphs)


def _extract_pdf_text(file_path: Path) -> str:
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(file_path))
        pages = [page.extract_text() or "" for page in reader.pages[:15]]
        text = "\n".join(pages).strip()
        if text:
            return text
    except Exception:
        pass
    return ""


def _prepare_clean_image_base64(raw_bytes: bytes) -> str:
    """Convierte y redimensiona la imagen a JPEG/PNG limpio para la visión multimodal de Ollama."""
    with Image.open(BytesIO(raw_bytes)) as img:
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        max_side = 1600
        if max(img.size) > max_side:
            img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=88)
        return base64.b64encode(buf.getvalue()).decode("ascii")


def _sync_process_attachment(
    name: str,
    data_base64: str,
    uploads_dir: Path,
) -> tuple[str, str | None]:
    uploads_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", Path(name).name) or "archivo_adjunto"
    target_path = uploads_dir / safe_name

    if "," in data_base64:
        data_base64 = data_base64.split(",", 1)[1]

    raw_bytes = base64.b64decode(data_base64)
    target_path.write_bytes(raw_bytes)
    ext = target_path.suffix.lower()

    if ext in IMAGE_EXTENSIONS:
        try:
            clean_b64 = _prepare_clean_image_base64(raw_bytes)
            prompt_note = (
                f"[IMAGEN ADJUNTA: {safe_name} — Analízala directamente con tu visión multimodal. "
                "NO uses read_file ni see_and_analyze_screen sobre ella.]"
            )
            return prompt_note, clean_b64
        except Exception as e:
            logger.warning(f"No se pudo procesar la imagen adjunta {safe_name}: {e}")
            return f"[IMAGEN ADJUNTA: {safe_name} — No se pudo decodificar la imagen ({e}).]", None

    if ext in TEXT_EXTENSIONS:
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            text = raw_bytes.decode("latin-1", errors="replace")
        safe_text = _sanitize_text(text)
        return f"[ARCHIVO DE TEXTO ADJUNTO: {safe_name}]\n```\n{safe_text}\n```", None

    if ext == ".docx":
        doc_text = _sanitize_text(_extract_docx_text(target_path))
        return f"[DOCUMENTO WORD ADJUNTO: {safe_name}]\n{doc_text}", None

    if ext == ".pdf":
        pdf_text = _extract_pdf_text(target_path)
        if pdf_text:
            return f"[DOCUMENTO PDF ADJUNTO: {safe_name}]\n{_sanitize_text(pdf_text)}", None
        return (
            f"[DOCUMENTO PDF ADJUNTO: {safe_name} ({max(1, len(raw_bytes) // 1024)} KB) — "
            "PDF sin texto plano extraíble; NO uses read_file sobre él.]",
            None,
        )

    return (
        f"[ARCHIVO BINARIO ADJUNTO: {safe_name} ({max(1, len(raw_bytes) // 1024)} KB) — "
        "No es un archivo de texto plano; NO uses read_file sobre él.]",
        None,
    )


async def process_uploaded_attachment(
    name: str,
    data_base64: str,
    uploads_dir: Path,
) -> tuple[str, str | None]:
    return await asyncio.to_thread(_sync_process_attachment, name, data_base64, uploads_dir)