from typing import Any, Awaitable, Callable
from backend.web_automation.browser import browser_manager
from backend.web_automation.search import read_clipboard, web_search, write_clipboard

ApprovalFn = Callable[[str, dict[str, Any]], Awaitable[bool]]

WEB_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_youtube",
            "description": (
                "Busca vídeos, canales o música directamente dentro de YouTube y muestra los resultados en el navegador. "
                "Úsala SIEMPRE que el usuario pida buscar algo en YouTube o abrir un canal de YouTube."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Nombre del canal, vídeo o tema a buscar en YouTube (ej. 'Vegeta 777').",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_youtube_item",
            "description": (
                "Hace clic en un vídeo o canal concreto de los resultados visibles en YouTube por su posición "
                "(1 = primero, 2 = segundo, 3 = tercero, etc.)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "index": {
                        "type": "integer",
                        "description": "Posición del elemento en la lista (1 para el primero, 2 para el segundo, etc.).",
                    },
                    "item_type": {
                        "type": "string",
                        "enum": ["video", "channel"],
                        "description": "Usa 'video' para pulsar un vídeo o 'channel' para entrar en un canal.",
                    },
                },
                "required": ["index", "item_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_on_webpage",
            "description": "Hace clic en un botón, enlace o título visible por su texto dentro de la pestaña activa del navegador.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "Texto visible del enlace o botón que se quiere pulsar.",
                    },
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Consulta datos rápidos de internet en segundo plano (tiempo, noticias, datos) para responder por voz sin abrir pestañas.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Consulta de búsqueda en internet."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_browser_tab",
            "description": (
                "Abre una pestaña nueva en el navegador con una URL concreta (ej. 'youtube.com', 'https://elpais.com') "
                "o con una búsqueda visual en Google."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url_or_query": {
                        "type": "string",
                        "description": "Dirección URL o tema de búsqueda para abrir en una pestaña.",
                    },
                },
                "required": ["url_or_query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_clipboard",
            "description": "Lee el texto que el usuario tiene copiado actualmente en el portapapeles de Windows.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_clipboard",
            "description": "Copia un texto en el portapapeles de Windows para que el usuario pueda pegarlo.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Texto a copiar en el portapapeles."},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_web_service",
            "description": "Abre específicamente Google Classroom, Google Docs, Gemini o WhatsApp Web.",
            "parameters": {
                "type": "object",
                "properties": {
                    "service": {
                        "type": "string",
                        "enum": ["classroom", "docs", "gemini", "whatsapp"],
                        "description": "Servicio web a abrir.",
                    },
                },
                "required": ["service"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_google_classroom",
            "description": "Abre Google Classroom y lee las clases y tareas visibles. Opcionalmente entra en una asignatura concreta.",
            "parameters": {
                "type": "object",
                "properties": {
                    "course_filter": {
                        "type": "string",
                        "description": "Nombre parcial de la asignatura a abrir (vacío para ver el panel general).",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "prepare_task_in_gemini_or_docs",
            "description": "Prepara un texto, enunciado o borrador en Gemini (gemini.google.com) o en un Google Doc nuevo.",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "Enunciado o texto a pegar."},
                    "destination": {
                        "type": "string",
                        "enum": ["gemini", "docs"],
                        "description": "Usa 'gemini' para trabajar la tarea con Gemini o 'docs' para crear un Google Doc.",
                    },
                },
                "required": ["content", "destination"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_whatsapp_message",
            "description": "Abre WhatsApp Web, busca un contacto y escribe un borrador de mensaje sin enviarlo (requiere permiso del usuario).",
            "parameters": {
                "type": "object",
                "properties": {
                    "contact_name": {"type": "string", "description": "Nombre del contacto o grupo en WhatsApp."},
                    "message_text": {"type": "string", "description": "Texto del mensaje a dejar preparado."},
                },
                "required": ["contact_name", "message_text"],
            },
        },
    },
]

WEB_TOOL_NAMES = {t["function"]["name"] for t in WEB_TOOLS_SCHEMA}


async def execute_web_tool(
    tool_name: str,
    arguments: dict[str, Any],
    approval_callback: ApprovalFn | None = None,
) -> str | None:
    """Ejecuta una herramienta web si pertenece a Fase 9; devuelve None si no aplica."""
    if tool_name not in WEB_TOOL_NAMES:
        return None

    if tool_name == "search_youtube":
        return await browser_manager.search_youtube(str(arguments.get("query", "")))

    if tool_name == "click_youtube_item":
        return await browser_manager.click_youtube_item(
            index=int(arguments.get("index", 1)),
            item_type=str(arguments.get("item_type", "video")),
        )

    if tool_name == "click_on_webpage":
        return await browser_manager.click_on_webpage(str(arguments.get("text", "")))

    if tool_name == "web_search":
        return await web_search(str(arguments.get("query", "")))

    if tool_name == "open_browser_tab":
        return await browser_manager.open_browser_tab(str(arguments.get("url_or_query", "")))

    if tool_name == "read_clipboard":
        return read_clipboard()

    if tool_name == "write_clipboard":
        return write_clipboard(str(arguments.get("text", "")))

    if tool_name == "open_web_service":
        return await browser_manager.open_service_for_login(str(arguments.get("service", "classroom")))

    if tool_name == "check_google_classroom":
        return await browser_manager.check_google_classroom(str(arguments.get("course_filter", "")))

    if tool_name == "prepare_task_in_gemini_or_docs":
        return await browser_manager.handoff_to_gemini_or_docs(
            content=str(arguments.get("content", "")),
            destination=str(arguments.get("destination", "gemini")),
        )

    if tool_name == "draft_whatsapp_message":
        if approval_callback is not None:
            approved = await approval_callback(tool_name, arguments)
            if not approved:
                return "Acción cancelada: el usuario denegó el permiso para redactar el mensaje en WhatsApp Web."
        return await browser_manager.draft_whatsapp_message(
            contact_name=str(arguments.get("contact_name", "")),
            message_text=str(arguments.get("message_text", "")),
        )

    return None