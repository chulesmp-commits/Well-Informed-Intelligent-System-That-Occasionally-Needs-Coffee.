import asyncio
import base64
from pathlib import Path
import re
from typing import Any
import xml.etree.ElementTree as ET
import zipfile
from loguru import logger
import pyperclip

CLIPBOARD_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_clipboard",
            "description": (
                "Lee el texto que el usuario tiene copiado actualmente en el portapapeles de Windows. "
                "Úsala SIEMPRE que el usuario diga 'lo que he copiado', 'el portapapeles', 'resume esto que copié' o similar."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    }
]

CLIPBOARD_TOOL_NAMES = {t["function"]["name"] for t in CLIPBOARD_TOOLS_SCHEMA}

TEXT_EXTENSIONS = {
    ".txt", ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".json",
    ".md", ".csv", ".log", ".xml", ".yaml", ".yml", ".ini", ".cfg", ".bat",
    ".ps1", ".sh", ".sql", ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs",
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def _sync_read_clipboard() -> str:
    try:
        content = pyperclip.paste()
        if not content or not content.strip():
            return "El portapapeles de Windows está vacío o no contiene texto."
        trimmed = content.strip()
        if len(trimmed) > 12000:
            trimmed = trimmed[:12000] + "\n... [Texto truncado por longitud]"
        return f"Contenido actual del portapapeles:\n---\n{trimmed}\n---"
    except Exception as e:
        logger.exception("Error leyendo el portapapeles")
        return f"No se pudo leer el portapapeles: {e}"


async def execute_clipboard_tool(tool_name: str, arguments: dict[str, Any]) -> str | None:
    if tool_name not in CLIPBOARD_TOOL_NAMES:
        return None
    return await asyncio.to_thread(_sync_read_clipboard)


def _extract_docx_text(file_path: Path) -> str:
    with zipfile.ZipFile(file_path, "r") as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for p in root.iter():
        if p.tag.endswith("}p"):
            texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
            if texts:
                paragraphs.append("".join(texts))
    return "\n".join(paragraphs)


def _extract_image_ocr(file_path: Path) -> str:
    try:
        from rapidocr_onnxruntime import RapidOCR
        ocr = RapidOCR()
        result, _ = ocr(str(file_path))
        if not result:
            return "(No se detectó texto legible en la imagen)."
        lines = [item[1] for item in result if len(item) >= 2]
        return "\n".join(lines)
    except Exception as e:
        logger.debug(f"OCR no disponible para archivo adjunto: {e}")
        return "(Imagen guardada; OCR no disponible)."


def _sync_process_attachment(name: str, data_base64: str, uploads_dir: Path) -> str:
    uploads_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", Path(name).name) or "archivo_adjunto"
    target_path = uploads_dir / safe_name

    if "," in data_base64:
        data_base64 = data_base64.split(",", 1)[1]

    raw_bytes = base64.b64decode(data_base64)
    target_path.write_bytes(raw_bytes)
    ext = target_path.suffix.lower()

    if ext in TEXT_EXTENSIONS:
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            text = raw_bytes.decode("latin-1", errors="replace")
        if len(text) > 16000:
            text = text[:16000] + "\n... [Archivo truncado a 16.000 caracteres]"
        return f"[ARCHIVO ADJUNTO: {safe_name}]\n```\n{text}\n```"

    if ext == ".docx":
        doc_text = _extract_docx_text(target_path)
        if len(doc_text) > 16000:
            doc_text = doc_text[:16000] + "\n... [Documento truncado]"
        return f"[DOCUMENTO WORD ADJUNTO: {safe_name}]\n{doc_text}"

    if ext in IMAGE_EXTENSIONS:
        ocr_text = _extract_image_ocr(target_path)
        return (
            f"[IMAGEN ADJUNTA GUARDADA EN: {target_path}]\n"
            f"Texto detectado en la imagen:\n{ocr_text}"
        )

    return f"[ARCHIVO ADJUNTO GUARDADO EN: {target_path} ({len(raw_bytes)} bytes)]"


async def process_uploaded_attachment(
    name: str,
    data_base64: str,
    uploads_dir: Path,
) -> str:
    return await asyncio.to_thread(_sync_process_attachment, name, data_base64, uploads_dir)