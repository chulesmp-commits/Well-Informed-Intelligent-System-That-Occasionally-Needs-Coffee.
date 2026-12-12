import asyncio
from pathlib import Path
from urllib.parse import quote_plus
import pyperclip
from loguru import logger
from playwright.async_api import BrowserContext, Playwright, async_playwright
from backend.core.config import settings

SERVICE_URLS: dict[str, str] = {
    "classroom": "https://classroom.google.com",
    "docs": "https://docs.google.com",
    "gemini": "https://gemini.google.com/app",
    "whatsapp": "https://web.whatsapp.com",
}


class BrowserAutomationManager:
    """Gestiona un navegador Chromium con perfil persistente para Classroom, Docs, Gemini y WhatsApp."""

    def __init__(self) -> None:
        self.profile_dir: Path = settings.data_dir / "browser_profile"
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._lock = asyncio.Lock()

    async def _ensure_context(self) -> BrowserContext:
        async with self._lock:
            if self._context is not None:
                try:
                    _ = self._context.pages
                    return self._context
                except Exception:
                    self._context = None

            self.profile_dir.mkdir(parents=True, exist_ok=True)
            if self._playwright is None:
                self._playwright = await async_playwright().start()

            self._context = await self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                headless=False,
                viewport={"width": 1280, "height": 840},
                args=["--disable-blink-features=AutomationControlled"],
            )
            return self._context

    async def open_service_for_login(self, service: str) -> str:
        """Abre Google Classroom, Docs, Gemini o WhatsApp Web."""
        key = service.lower().strip()
        url = SERVICE_URLS.get(key, "https://classroom.google.com")
        ctx = await self._ensure_context()
        page = await ctx.new_page()
        await page.goto(url, wait_until="domcontentloaded")
        return f"He abierto {url} en el navegador de Winston."

    async def open_browser_tab(self, url_or_query: str) -> str:
        """Abre una pestaña nueva con cualquier URL o búsqueda en Google."""
        raw = url_or_query.strip()
        if not raw:
            return "No se indicó ninguna dirección o tema para abrir."

        if raw.startswith(("http://", "https://")):
            target_url = raw
        elif " " not in raw and "." in raw:
            target_url = f"https://{raw}"
        else:
            target_url = f"https://www.google.com/search?q={quote_plus(raw)}"

        ctx = await self._ensure_context()
        page = await ctx.new_page()
        await page.goto(target_url, wait_until="domcontentloaded")
        return f"He abierto una pestaña nueva en el navegador con '{raw}'."

    async def search_youtube(self, query: str) -> str:
        """Busca un canal, vídeo o canción directamente en YouTube."""
        clean_query = query.strip()
        if not clean_query:
            return "No se indicó qué buscar en YouTube."

        target_url = f"https://www.youtube.com/results?search_query={quote_plus(clean_query)}"
        ctx = await self._ensure_context()

        youtube_page = None
        for p in reversed(ctx.pages):
            if "youtube.com" in p.url:
                youtube_page = p
                break

        if youtube_page is None:
            youtube_page = await ctx.new_page()
        else:
            await youtube_page.bring_to_front()

        await youtube_page.goto(target_url, wait_until="domcontentloaded")
        await youtube_page.wait_for_timeout(1500)
        return f"He buscado '{clean_query}' directamente en YouTube y los resultados ya están en pantalla."

    async def click_youtube_item(self, index: int = 1, item_type: str = "video") -> str:
        """Hace clic en el vídeo o canal número N (1, 2, 3...) que aparece en la pestaña de YouTube."""
        ctx = await self._ensure_context()
        youtube_page = None
        for p in reversed(ctx.pages):
            if "youtube.com" in p.url:
                youtube_page = p
                break

        if youtube_page is None:
            return "No hay ninguna pestaña de YouTube abierta ahora mismo."

        await youtube_page.bring_to_front()
        pos = max(1, int(index))
        kind = item_type.lower().strip()

        if kind == "channel":
            locator = youtube_page.locator("ytd-channel-renderer:visible a#main-link")
            label = "canal"
        else:
            locator = youtube_page.locator("ytd-video-renderer:visible a#video-title")
            label = "vídeo"

        count = await locator.count()
        if count == 0:
            return f"No encontré ningún {label} visible en la página actual de YouTube."
        if pos > count:
            return f"Solo hay {count} {label}s visibles en pantalla; no puedo pulsar el número {pos}."

        target = locator.nth(pos - 1)
        title = (await target.get_attribute("title") or await target.inner_text()).strip()
        await target.scroll_into_view_if_needed()
        await target.click()
        return f"He hecho clic en el {label} número {pos}: '{title}'."

    async def click_on_webpage(self, text: str) -> str:
        """Hace clic en cualquier enlace, botón o elemento visible por su texto en la pestaña activa."""
        ctx = await self._ensure_context()
        if not ctx.pages:
            return "No hay ninguna ventana del navegador abierta."

        page = ctx.pages[-1]
        await page.bring_to_front()
        clean_text = text.strip()
        if not clean_text:
            return "No se indicó sobre qué texto hacer clic."

        locator = page.get_by_text(clean_text, exact=False).first
        if await locator.count() == 0:
            return f"No encontré ningún elemento visible con el texto '{clean_text}' en la página actual."

        await locator.scroll_into_view_if_needed()
        await locator.click()
        return f"He hecho clic en '{clean_text}' dentro del navegador."

    async def check_google_classroom(self, course_filter: str = "") -> str:
        """Entra en Google Classroom, opcionalmente abre una asignatura y lee las tareas visibles."""
        ctx = await self._ensure_context()
        page = await ctx.new_page()
        await page.goto("https://classroom.google.com/h", wait_until="domcontentloaded")
        await page.wait_for_timeout(3500)

        if "accounts.google.com" in page.url:
            return (
                "Google Classroom pide iniciar sesión. He dejado la ventana abierta en pantalla: "
                "inicia sesión con tu cuenta de clase una vez y vuelve a pedírmelo."
            )

        if course_filter.strip():
            locator = page.get_by_text(course_filter.strip(), exact=False).first
            if await locator.count() > 0:
                await locator.click()
                await page.wait_for_timeout(3000)

        visible_text = await page.inner_text("body")
        lines = [line.strip() for line in visible_text.splitlines() if line.strip()]
        summary = "\n".join(lines[:95])
        return (
            f"Contenido leído en Google Classroom ({page.url}):\n"
            f"{summary[:3500]}"
        )

    async def handoff_to_gemini_or_docs(self, content: str, destination: str = "gemini") -> str:
        """Copia el enunciado/borrador al portapapeles y abre Gemini o un Google Doc listo para pegar."""
        pyperclip.copy(content)
        ctx = await self._ensure_context()
        page = await ctx.new_page()

        dest = destination.lower().strip()
        if dest == "docs":
            await page.goto("https://docs.google.com/document/u/0/create", wait_until="domcontentloaded")
            await page.wait_for_timeout(4000)
            if "accounts.google.com" in page.url:
                return "Inicia sesión en tu cuenta de Google en la ventana abierta y pulsa Ctrl+V para pegar el texto."
            await page.keyboard.press("Control+v")
            return (
                "He creado un documento nuevo en Google Docs y he pegado el contenido. "
                "Revísalo en pantalla antes de entregarlo."
            )

        await page.goto("https://gemini.google.com/app", wait_until="domcontentloaded")
        await page.wait_for_timeout(3500)
        textbox = page.locator("div[contenteditable='true'], textarea").first
        if await textbox.count() > 0:
            await textbox.click()
            await page.keyboard.press("Control+v")
            return (
                "He abierto Gemini en el navegador con el contexto de la tarea pegado en el cuadro de texto. "
                "Solo tienes que revisar o pulsar Enviar."
            )
        return "He abierto Gemini y he dejado la información copiada en tu portapapeles (lista para Ctrl+V)."

    async def draft_whatsapp_message(self, contact_name: str, message_text: str) -> str:
        """Busca un contacto en WhatsApp Web y deja el mensaje escrito SIN enviarlo."""
        ctx = await self._ensure_context()
        page = await ctx.new_page()
        await page.goto("https://web.whatsapp.com", wait_until="domcontentloaded")
        await page.wait_for_timeout(4500)

        search_box = page.locator("div[contenteditable='true'][data-tab='3']").first
        if await search_box.count() == 0:
            return (
                "WhatsApp Web no tiene la sesión iniciada todavía. "
                "Escanea el código QR en la ventana que acabo de abrir y vuelve a pedírmelo."
            )

        await search_box.click()
        await page.keyboard.press("Control+a")
        await page.keyboard.type(contact_name, delay=40)
        await page.wait_for_timeout(1500)
        await page.keyboard.press("Enter")
        await page.wait_for_timeout(1000)

        msg_box = page.locator("footer div[contenteditable='true']").first
        if await msg_box.count() == 0:
            return f"No encontré un chat abierto para '{contact_name}'. Revisa el nombre en la ventana."

        await msg_box.click()
        await page.keyboard.type(message_text, delay=25)
        return (
            f"He abierto el chat de '{contact_name}' en WhatsApp Web y he dejado el mensaje escrito "
            "sin enviarlo. Revísalo y pulsa Enter si quieres mandarlo."
        )


browser_manager = BrowserAutomationManager()