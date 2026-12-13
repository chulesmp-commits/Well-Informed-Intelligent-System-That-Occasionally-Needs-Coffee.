from typing import Any
from backend.web_automation.tools_ext import WEB_TOOLS_SCHEMA

OLLAMA_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_system_status",
            "description": "Consulta el uso actual de CPU, memoria RAM y espacio libre en disco de Windows.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_directory",
            "description": "Lista los archivos y carpetas dentro de una ruta o carpeta de Windows (ej. 'Desktop', 'Documents', 'Downloads').",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Ruta o nombre de carpeta (ej. 'Escritorio')."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Lee el contenido de texto de un archivo local en Windows.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Ruta completa o relativa del archivo."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_application",
            "description": (
                "Abre una aplicación de escritorio instalada en Windows (bloc de notas, calculadora, chrome, discord, spotify, steam). "
                "NO usar para sitios web como Google Classroom, Google Docs, WhatsApp Web ni búsquedas en internet."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "Nombre del programa local a abrir."},
                },
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_application",
            "description": "Cierra un programa abierto en Windows (requiere autorización del usuario).",
            "parameters": {
                "type": "object",
                "properties": {
                    "process_name": {"type": "string", "description": "Nombre de la aplicación o proceso .exe a cerrar."},
                },
                "required": ["process_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_file",
            "description": "Crea un archivo nuevo en Windows con el texto indicado (requiere autorización del usuario).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Ruta donde guardar el archivo."},
                    "content": {"type": "string", "description": "Contenido de texto del archivo."},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_file",
            "description": "Abre un archivo o carpeta existente en Windows.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Ruta del archivo o carpeta a abrir."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_file",
            "description": "Elimina un archivo o carpeta en Windows (requiere autorización del usuario).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Ruta del archivo o carpeta a borrar."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_directory",
            "description": "Crea una carpeta nueva en Windows (requiere autorización del usuario).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Ruta de la carpeta a crear."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_autonomous_task",
            "description": "Ejecuta una tarea compleja de múltiples pasos secuenciales mediante el agente autónomo.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "Descripción completa del objetivo a cumplir."},
                },
                "required": ["goal"],
            },
        },
    },
]

OLLAMA_TOOLS_SCHEMA.extend(WEB_TOOLS_SCHEMA)
from backend.pc_control.desktop_input import DESKTOP_INPUT_TOOLS_SCHEMA
OLLAMA_TOOLS_SCHEMA.extend(DESKTOP_INPUT_TOOLS_SCHEMA)
from backend.pc_control.screen_vision import SCREEN_VISION_TOOLS_SCHEMA
OLLAMA_TOOLS_SCHEMA.extend(SCREEN_VISION_TOOLS_SCHEMA)
from backend.pc_control.media_timers import MEDIA_TIMERS_TOOLS_SCHEMA
OLLAMA_TOOLS_SCHEMA.extend(MEDIA_TIMERS_TOOLS_SCHEMA)