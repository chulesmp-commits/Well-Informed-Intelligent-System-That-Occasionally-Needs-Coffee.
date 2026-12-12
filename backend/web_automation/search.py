import asyncio
import re
from urllib.parse import quote
from ddgs import DDGS
import httpx
import pyperclip
from loguru import logger


def _ddgs_sync_search(query: str, max_results: int) -> list[dict[str, str]]:
    with DDGS() as ddgs:
        return list(ddgs.text(query, region="es-es", max_results=max_results))


async def _try_weather_lookup(query: str) -> str | None:
    """Consulta meteorológica directa si la búsqueda trata sobre el tiempo."""
    lower = query.lower()
    if not any(w in lower for w in ("tiempo", "clima", "temperatura", "lluvia", "pronóstico", "pronostico")):
        return None

    match = re.search(r"\ben\s+([a-záéíóúüñ\s]{2,30})", lower)
    city = match.group(1).strip() if match else "Madrid"
    city = re.sub(r"\b(hoy|mañana|manana|ahora|esta semana)\b", "", city).strip() or "Madrid"

    url = f"https://wttr.in/{quote(city)}?format=j1&lang=es"
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            resp = await client.get(url, headers={"User-Agent": "curl/8.0"})
            if resp.status_code != 200:
                return None
            data = resp.json()
            current = data["current_condition"][0]
            temp = current.get("temp_C", "?")
            feels = current.get("FeelsLikeC", temp)
            humidity = current.get("humidity", "?")
            wind = current.get("windspeedKmph", "?")
            desc_list = current.get("lang_es") or current.get("weatherDesc") or [{}]
            desc = desc_list[0].get("value", "Despejado")
            return (
                f"Tiempo actual en {city.title()}: {desc}, {temp}°C "
                f"(sensación térmica {feels}°C), humedad {humidity}%, viento {wind} km/h."
            )
    except Exception as e:
        logger.debug(f"Consulta rápida wttr.in omitida: {e}")
        return None


async def web_search(query: str, max_results: int = 5) -> str:
    """Busca información actual en internet de forma silenciosa y sin bloqueos."""
    weather_info = await _try_weather_lookup(query)
    if weather_info:
        return weather_info

    try:
        results = await asyncio.to_thread(_ddgs_sync_search, query, max_results)
        if not results:
            return f"No se encontraron resultados en la web para '{query}'."

        lines: list[str] = []
        for r in results:
            title = str(r.get("title", "Resultado")).strip()
            body = str(r.get("body", "")).strip()
            lines.append(f"- {title}: {body}")

        return f"Resultados web para '{query}':\n" + "\n".join(lines)
    except Exception as e:
        logger.warning(f"Error en búsqueda web DDGS: {e}")
        return f"No se pudo completar la búsqueda web: {e}"


def read_clipboard() -> str:
    """Lee el contenido de texto actual del portapapeles de Windows."""
    content = ""
    try:
        content = pyperclip.paste() or ""
    except Exception:
        content = ""

    if not content.strip():
        try:
            import subprocess
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if res.returncode == 0 and res.stdout:
                content = res.stdout
        except Exception as e:
            if not content:
                return f"Error al leer el portapapeles: {e}"

    cleaned = content.strip()
    if not cleaned:
        return "El portapapeles de Windows está vacío o no contiene texto."
    return (
        "Contenido leído del portapapeles de Windows (úsalo directamente para responder al usuario):\n"
        f"---\n{cleaned[:12000]}\n---"
    )


def write_clipboard(text: str) -> str:
    """Copia un texto en el portapapeles de Windows."""
    try:
        pyperclip.copy(text)
        return "Texto copiado al portapapeles correctamente."
    except Exception as e:
        return f"Error al escribir en el portapapeles: {e}"