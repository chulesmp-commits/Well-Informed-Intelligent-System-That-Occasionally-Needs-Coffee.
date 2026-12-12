import asyncio
import subprocess
from typing import Any, Awaitable, Callable
from loguru import logger
import pyautogui
import pyperclip

ApprovalFn = Callable[[str, dict[str, Any]], Awaitable[bool]]

pyautogui.PAUSE = 0.05
pyautogui.FAILSAFE = True

ZONE_FACTORS: dict[str, tuple[float, float]] = {
    "center": (0.5, 0.5),
    "top_left": (0.08, 0.08),
    "top_center": (0.5, 0.08),
    "top_right": (0.92, 0.08),
    "middle_left": (0.08, 0.5),
    "middle_right": (0.92, 0.5),
    "bottom_left": (0.08, 0.92),
    "bottom_center": (0.5, 0.92),
    "bottom_right": (0.92, 0.92),
}

KEY_ALIASES: dict[str, str] = {
    "intro": "enter",
    "return": "enter",
    "esc": "escape",
    "supr": "delete",
    "del": "delete",
    "espacio": "space",
    "arriba": "up",
    "abajo": "down",
    "izquierda": "left",
    "derecha": "right",
    "windows": "win",
}

SENSITIVE_HOTKEYS = {"alt+f4", "win+r", "ctrl+alt+delete"}

_WIN_AUDIO_CS = """
using System;
using System.Runtime.InteropServices;

[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
internal class MMDeviceEnumerator {}

[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
internal interface IMMDeviceEnumerator {
    int EnumAudioEndpoints(int dataFlow, int dwStateMask, out IntPtr ppDevices);
    int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppDevice);
}

[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
internal interface IMMDevice {
    int Activate(ref Guid iid, int dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface);
}

[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
internal interface IAudioEndpointVolume {
    int RegisterControlChangeNotify(IntPtr pNotify);
    int UnregisterControlChangeNotify(IntPtr pNotify);
    int GetChannelCount(out uint pnChannelCount);
    int SetMasterVolumeLevel(float fLevelDB, IntPtr pguidEventContext);
    int SetMasterVolumeLevelScalar(float fLevel, IntPtr pguidEventContext);
    int GetMasterVolumeLevel(out float pfLevelDB);
    int GetMasterVolumeLevelScalar(out float pfLevel);
    int SetChannelVolumeLevel(uint nChannel, float fLevelDB, IntPtr pguidEventContext);
    int SetChannelVolumeLevelScalar(uint nChannel, float fLevel, IntPtr pguidEventContext);
    int GetChannelVolumeLevel(uint nChannel, out float pfLevelDB);
    int GetChannelVolumeLevelScalar(uint nChannel, out float pfLevel);
    int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, IntPtr pguidEventContext);
    int GetMute(out bool pbMute);
}

public class WinAudio {
    private static IAudioEndpointVolume GetVol() {
        var enumerator = (IMMDeviceEnumerator)(new MMDeviceEnumerator());
        IMMDevice dev;
        Marshal.ThrowExceptionForHR(enumerator.GetDefaultAudioEndpoint(0, 1, out dev));
        Guid iid = typeof(IAudioEndpointVolume).GUID;
        object obj;
        Marshal.ThrowExceptionForHR(dev.Activate(ref iid, 23, IntPtr.Zero, out obj));
        return (IAudioEndpointVolume)obj;
    }
    public static int GetLevel() {
        float lvl;
        Marshal.ThrowExceptionForHR(GetVol().GetMasterVolumeLevelScalar(out lvl));
        return (int)Math.Round(lvl * 100);
    }
    public static bool GetMute() {
        bool m;
        Marshal.ThrowExceptionForHR(GetVol().GetMute(out m));
        return m;
    }
    public static void SetLevel(int pct) {
        var v = GetVol();
        Marshal.ThrowExceptionForHR(v.SetMute(false, IntPtr.Zero));
        Marshal.ThrowExceptionForHR(v.SetMasterVolumeLevelScalar(pct / 100.0f, IntPtr.Zero));
    }
    public static void SetMute(bool m) {
        Marshal.ThrowExceptionForHR(GetVol().SetMute(m, IntPtr.Zero));
    }
}
"""

DESKTOP_INPUT_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "set_system_volume",
            "description": (
                "Controla el volumen maestro real de Windows con precisión exacta. "
                "Úsala SIEMPRE que el usuario pida subir, bajar, poner a un porcentaje concreto (ej. 50), "
                "silenciar o consultar el volumen del ordenador."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["set", "up", "down", "mute", "unmute", "get"],
                        "description": (
                            "'set' para fijar un porcentaje exacto (0-100), 'up' para subir, 'down' para bajar, "
                            "'mute' para silenciar, 'unmute' para quitar silencio, 'get' para consultar el nivel actual."
                        ),
                    },
                    "level": {
                        "type": "integer",
                        "description": "Porcentaje de volumen (0 a 100) cuando action es 'set', o cantidad a subir/bajar (por defecto 15).",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_mouse_click",
            "description": (
                "Mueve el cursor de Windows y hace clic global en cualquier parte de la pantalla (escritorio, programas, juegos o ventanas). "
                "Permite usar coordenadas (x, y), zonas de pantalla ('center', 'top_left', 'top_right', 'bottom_left', 'bottom_right', etc.), "
                "la posición actual del ratón ('current') y desplazamientos relativos (offset_x, offset_y)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "Coordenada horizontal X en píxeles (opcional)."},
                    "y": {"type": "integer", "description": "Coordenada vertical Y en píxeles (opcional)."},
                    "position": {
                        "type": "string",
                        "enum": [
                            "current",
                            "center",
                            "top_left",
                            "top_center",
                            "top_right",
                            "middle_left",
                            "middle_right",
                            "bottom_left",
                            "bottom_center",
                            "bottom_right",
                        ],
                        "description": "Zona de la pantalla o 'current' para pulsar donde ya está el ratón.",
                    },
                    "offset_x": {
                        "type": "integer",
                        "description": "Desplazamiento horizontal en píxeles desde la posición elegida.",
                    },
                    "offset_y": {
                        "type": "integer",
                        "description": "Desplazamiento vertical en píxeles desde la posición elegida.",
                    },
                    "click_type": {
                        "type": "string",
                        "enum": ["left", "double", "right", "move"],
                        "description": "Tipo de acción: 'left', 'double', 'right' o 'move'.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_scroll",
            "description": "Desplaza la rueda del ratón hacia arriba o hacia abajo en la ventana activa de Windows.",
            "parameters": {
                "type": "object",
                "properties": {
                    "direction": {
                        "type": "string",
                        "enum": ["down", "up"],
                        "description": "Dirección del desplazamiento ('down' para bajar, 'up' para subir).",
                    },
                    "amount": {
                        "type": "integer",
                        "description": "Intensidad del scroll (por defecto 550).",
                    },
                },
                "required": ["direction"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_keyboard",
            "description": (
                "Escribe texto o pulsa teclas y atajos de teclado en Windows (ej. 'enter', 'space', 'escape', 'alt+tab', 'ctrl+c', 'ctrl+v'). "
                "NO usar para cambiar el volumen (usa siempre `set_system_volume`)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Texto a escribir en el cuadro activo (opcional)."},
                    "hotkey": {
                        "type": "string",
                        "description": "Tecla individual o combinación separada por '+' (ej. 'enter', 'space', 'alt+tab').",
                    },
                },
            },
        },
    },
]

DESKTOP_INPUT_TOOL_NAMES = {t["function"]["name"] for t in DESKTOP_INPUT_TOOLS_SCHEMA}


def _run_ps_audio(ps_tail: str) -> str:
    script = f"Add-Type -TypeDefinition @'\n{_WIN_AUDIO_CS}\n'@\n{ps_tail}"
    res = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        creationflags=0x08000000,
        timeout=10,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "Error en mezclador de audio de Windows")
    return res.stdout.strip()


def _sync_volume_control(action: str, level: int | None) -> str:
    try:
        status = _run_ps_audio('Write-Output "$([WinAudio]::GetLevel())|$([WinAudio]::GetMute())"')
        parts = status.split("|")
        current_pct = int(parts[0])
        muted = parts[1].lower() == "true"
        act = action.lower().strip()

        if act == "get":
            estado = " (silenciado)" if muted else ""
            return f"El volumen actual del sistema está al {current_pct}%{estado}."

        if act == "mute":
            _run_ps_audio("[WinAudio]::SetMute($true)")
            return "Ordenador silenciado correctamente."

        if act == "unmute":
            _run_ps_audio("[WinAudio]::SetMute($false)")
            return f"Sonido reactivado (volumen al {current_pct}%)."

        if act == "set":
            target = max(0, min(100, int(level if level is not None else 50)))
            _run_ps_audio(f"[WinAudio]::SetLevel({target})")
            return f"Volumen ajustado exactamente al {target}%."

        step = max(1, min(100, int(level if level is not None else 15)))
        if act == "up":
            target = min(100, current_pct + step)
            _run_ps_audio(f"[WinAudio]::SetLevel({target})")
            return f"Volumen subido del {current_pct}% al {target}%."

        if act == "down":
            target = max(0, current_pct - step)
            _run_ps_audio(f"[WinAudio]::SetLevel({target})")
            return f"Volumen bajado del {current_pct}% al {target}%."

        return f"Acción de volumen no reconocida: '{action}'."
    except Exception as e:
        logger.exception("Error ajustando el volumen maestro de Windows")
        return f"No se pudo cambiar el volumen del sistema: {e}"


def _sync_mouse_action(
    x: int | None,
    y: int | None,
    position: str,
    offset_x: int,
    offset_y: int,
    click_type: str,
) -> str:
    screen_w, screen_h = pyautogui.size()

    if x is not None and y is not None:
        target_x, target_y = int(x), int(y)
    elif position == "current" or not position:
        cur_x, cur_y = pyautogui.position()
        target_x, target_y = cur_x, cur_y
    else:
        fx, fy = ZONE_FACTORS.get(position, (0.5, 0.5))
        target_x = int(screen_w * fx)
        target_y = int(screen_h * fy)

    target_x = max(8, min(screen_w - 8, target_x + int(offset_x)))
    target_y = max(8, min(screen_h - 8, target_y + int(offset_y)))

    pyautogui.moveTo(target_x, target_y, duration=0.22)

    action = click_type.lower().strip()
    if action == "double":
        pyautogui.doubleClick(target_x, target_y)
        desc = "Doble clic izquierdo"
    elif action == "right":
        pyautogui.rightClick(target_x, target_y)
        desc = "Clic derecho"
    elif action == "move":
        desc = "Cursor movido"
    else:
        pyautogui.click(target_x, target_y)
        desc = "Clic izquierdo"

    return f"{desc} realizado en las coordenadas ({target_x}, {target_y}) [Pantalla: {screen_w}x{screen_h}]."


def _sync_scroll_action(direction: str, amount: int) -> str:
    steps = abs(int(amount)) or 550
    delta = -steps if direction.lower().strip() == "down" else steps
    pyautogui.scroll(delta)
    sentido = "hacia abajo" if delta < 0 else "hacia arriba"
    return f"Desplazamiento realizado {sentido} ({steps} unidades)."


def _sync_keyboard_action(text: str, hotkey: str) -> str:
    actions_done: list[str] = []

    if text:
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
        actions_done.append(f"texto escrito ('{text[:40]}')")

    if hotkey:
        raw_parts = [p.strip().lower() for p in hotkey.split("+") if p.strip()]
        keys = [KEY_ALIASES.get(p, p) for p in raw_parts]
        if len(keys) == 1:
            pyautogui.press(keys[0])
        elif len(keys) > 1:
            pyautogui.hotkey(*keys)
        actions_done.append(f"tecla/atajo '{'+'.join(keys)}'")

    if not actions_done:
        return "No se especificó ningún texto ni tecla para pulsar."
    return "Acción de teclado completada: " + " y ".join(actions_done) + "."


async def execute_desktop_input_tool(
    tool_name: str,
    arguments: dict[str, Any],
    approval_callback: ApprovalFn | None = None,
) -> str | None:
    """Ejecuta herramientas globales de volumen, ratón y teclado en Windows."""
    if tool_name not in DESKTOP_INPUT_TOOL_NAMES:
        return None

    if tool_name == "set_system_volume":
        raw_level = arguments.get("level")
        return await asyncio.to_thread(
            _sync_volume_control,
            str(arguments.get("action", "get")),
            int(raw_level) if raw_level is not None else None,
        )

    if tool_name == "desktop_mouse_click":
        raw_x = arguments.get("x")
        raw_y = arguments.get("y")
        return await asyncio.to_thread(
            _sync_mouse_action,
            int(raw_x) if raw_x is not None else None,
            int(raw_y) if raw_y is not None else None,
            str(arguments.get("position", "current")),
            int(arguments.get("offset_x", 0)),
            int(arguments.get("offset_y", 0)),
            str(arguments.get("click_type", "left")),
        )

    if tool_name == "desktop_scroll":
        return await asyncio.to_thread(
            _sync_scroll_action,
            str(arguments.get("direction", "down")),
            int(arguments.get("amount", 550)),
        )

    if tool_name == "desktop_keyboard":
        text = str(arguments.get("text", ""))
        hotkey = str(arguments.get("hotkey", "")).strip().lower()
        if hotkey in SENSITIVE_HOTKEYS and approval_callback is not None:
            approved = await approval_callback(tool_name, arguments)
            if not approved:
                return f"Acción cancelada: el usuario denegó el atajo '{hotkey}'."
        return await asyncio.to_thread(_sync_keyboard_action, text, hotkey)

    return None