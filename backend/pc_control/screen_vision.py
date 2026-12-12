import asyncio
import base64
from io import BytesIO
import re
from typing import Any
import httpx
from loguru import logger
import numpy as np
from PIL import ImageGrab
import pyautogui
from rapidocr_onnxruntime import RapidOCR
from backend.core.config import settings

_ocr_engine: RapidOCR | None = None

SCREEN_VISION_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "see_and_analyze_screen",
            "description": (
                "Captura una foto actual de toda la pantalla del monitor de Windows y la analiza con visión artificial. "
                "Úsala SIEMPRE que el usuario pregunte qué hay en su pantalla, qué error aparece, qué pone en una ventana "
                "o necesite ayuda sobre lo que está viendo ahora mismo."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "Pregunta o aspecto concreto a observar en la captura de pantalla.",
                    },
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_visible_text",
            "description": (
                "Busca una palabra, botón, icono con nombre o menú visible en cualquier parte de la pantalla de Windows "
                "(escritorio, Discord, Steam, carpetas, navegadores o juegos) y hace clic directamente encima."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_text": {
                        "type": "string",
                        "description": "Texto exacto o parcial del botón, carpeta o elemento visible sobre el que hacer clic.",
                    },
                    "click_type": {
                        "type": "string",
                        "enum": ["left", "double", "right"],
                        "description": "Usa 'double' para abrir iconos del escritorio o carpetas, 'left' para botones/menús y 'right' para clic derecho.",
                    },
                    "occurrence": {
                        "type": "integer",
                        "description": "Si el texto aparece varias veces en pantalla, cuál pulsar (1 = primero, 2 = segundo, etc.).",
                    },
                },
                "required": ["target_text"],
            },
        },
    },
]

SCREEN_VISION_TOOL_NAMES = {t["function"]["name"] for t in SCREEN_VISION_TOOLS_SCHEMA}


def _get_ocr() -> RapidOCR:
    global _ocr_engine
    if _ocr_engine is None:
        _ocr_engine = RapidOCR()
    return _ocr_engine


def _capture_screen_data() -> tuple[str, int, int]:
    """Captura la pantalla principal y devuelve (imagen_base64_jpeg, ancho, alto)."""
    screenshot = ImageGrab.grab()
    orig_w, orig_h = screenshot.size

    # Redimensiona si supera 1600px de ancho para que la visión de IA responda en pocos segundos
    max_w = 1600
    if orig_w > max_w:
        ratio = max_w / orig_w
        resized = screenshot.resize((max_w, int(orig_h * ratio)))
    else:
        resized = screenshot

    buffer = BytesIO()
    resized.convert("RGB").save(buffer, format="JPEG", quality=82)
    b64_img = base64.b64encode(buffer.getvalue()).decode("utf-8")
    return b64_img, orig_w, orig_h


def _sync_find_and_click_text(target_text: str, click_type: str, occurrence: int) -> str:
    query = target_text.strip().lower()
    if not query:
        return "No se indicó qué texto buscar en pantalla."

    screenshot = ImageGrab.grab()
    img_w, img_h = screenshot.size
    screen_w, screen_h = pyautogui.size()

    ocr = _get_ocr()
    img_np = np.array(screenshot.convert("RGB"))
    result, _ = ocr(img_np)

    if not result:
        return "No detecté texto legible en la pantalla actual."

    matches: list[tuple[int, int, str]] = []
    for item in result:
        box, detected_text, _score = item
        text_str = str(detected_text).strip()
        if query in text_str.lower():
            xs = [pt[0] for pt in box]
            ys = [pt[1] for pt in box]
            cx = int((sum(xs) / len(xs)) * (screen_w / img_w))
            cy = int((sum(ys) / len(ys)) * (screen_h / img_h))
            matches.append((cx, cy, text_str))

    if not matches:
        visible_sample = ", ".join(str(r[1]).strip() for r in result[:15])
        return (
            f"No encontré '{target_text}' visible en la pantalla. "
            f"Algunos textos que sí veo ahora son: {visible_sample}."
        )

    idx = max(1, int(occurrence)) - 1
    if idx >= len(matches):
        idx = len(matches) - 1

    target_x, target_y, matched_label = matches[idx]
    pyautogui.moveTo(target_x, target_y, duration=0.2)

    action = click_type.lower().strip()
    if action == "double":
        pyautogui.doubleClick(target_x, target_y)
        desc = "Doble clic"
    elif action == "right":
        pyautogui.rightClick(target_x, target_y)
        desc = "Clic derecho"
    else:
        pyautogui.click(target_x, target_y)
        desc = "Clic izquierdo"

    return f"{desc} realizado sobre '{matched_label}' en ({target_x}, {target_y})."


async def analyze_current_screen(question: str) -> str:
    """Envía una captura de pantalla al modelo multimodal de Ollama para describirla."""
    b64_img, width, height = await asyncio.to_thread(_capture_screen_data)
    prompt = (
        f"Observa esta captura de pantalla de Windows ({width}x{height}) y responde en español "
        f"de forma clara y directa a lo que pide el usuario: {question}"
    )

    payload = {
        "model": settings.default_ai_model,
        "messages": [
            {
                "role": "user",
                "content": prompt,
                "images": [b64_img],
            }
        ],
        "stream": False,
        "think": False,
        "keep_alive": "90s",
    }

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(f"{settings.ollama_base_url}/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()

        msg = data.get("message", {})
        raw_text = msg.get("content") or msg.get("thinking") or ""
        clean = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
        if not clean:
            return "He capturado la pantalla, pero el modelo no devolvió descripción visual."
        return clean
    except Exception as e:
        logger.exception("Error analizando captura de pantalla")
        return f"No pude analizar la pantalla: {e}"


async def execute_screen_vision_tool(tool_name: str, arguments: dict[str, Any]) -> str | None:
    """Ejecuta herramientas de visión y clic por texto en pantalla."""
    if tool_name not in SCREEN_VISION_TOOL_NAMES:
        return None

    if tool_name == "see_and_analyze_screen":
        return await analyze_current_screen(str(arguments.get("question", "Describe qué se ve en pantalla.")))

    if tool_name == "click_visible_text":
        return await asyncio.to_thread(
            _sync_find_and_click_text,
            str(arguments.get("target_text", "")),
            str(arguments.get("click_type", "left")),
            int(arguments.get("occurrence", 1)),
        )

    return None