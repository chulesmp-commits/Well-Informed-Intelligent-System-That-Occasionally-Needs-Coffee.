import ctypes
import math
import tkinter as tk
from typing import Any
from loguru import logger
from backend.core.events import EventBus

TRANSPARENT_KEY = "#010203"

STATE_COLORS: dict[str, tuple[str, str]] = {
    "listening": ("#10b981", "#6ee7b7"),      # Verde esmeralda al escucharte
    "speaking": ("#38bdf8", "#bae6fd"),       # Cian eléctrico al hablar Winston
    "thinking": ("#f59e0b", "#fde68a"),       # Ámbar al procesar
    "agent_working": ("#f59e0b", "#fde68a"),  # Ámbar al ejecutar tareas
}

STATE_TEXT: dict[str, str] = {
    "listening": "ESCUCHANDO...",
    "speaking": "WINSTON",
    "thinking": "PROCESANDO...",
    "agent_working": "EJECUTANDO...",
}


class ScreenOverlay:
    """Overlay nativo transparente y click-through animado al ritmo de la voz."""

    def __init__(self, events: EventBus) -> None:
        self.events = events
        self.state: str = "idle"
        self.level: float = 0.0
        self.mode: str = "both"  # "both" | "border" | "orb" | "none"
        self._angle: float = 0.0
        self._visible: bool = False
        self._root: tk.Tk | None = None
        self._canvas: tk.Canvas | None = None

        self.events.subscribe("winston_state_changed", self._on_state)
        self.events.subscribe("audio_level", self._on_level)
        self.events.subscribe("overlay_mode", self._on_mode)

    async def _on_state(self, payload: dict[str, Any]) -> None:
        self.state = str(payload.get("state", "idle"))
        if self.state in {"idle", "game_mode"}:
            self.level = 0.0

    async def _on_level(self, payload: dict[str, Any]) -> None:
        self.level = float(payload.get("level", 0.0))

    async def _on_mode(self, payload: dict[str, Any]) -> None:
        self.mode = str(payload.get("mode", "both"))

    def _apply_clickthrough(self, root: tk.Tk) -> None:
        try:
            root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_TOOLWINDOW = 0x00000080
            user32 = ctypes.windll.user32
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW,
            )
        except Exception as e:
            logger.debug(f"No se pudo reforzar click-through en overlay: {e}")

    def run(self) -> None:
        """Inicia el bucle gráfico del overlay en su propio hilo."""
        root = tk.Tk()
        self._root = root
        root.title("WINSTON_NATIVE_OVERLAY")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-transparentcolor", TRANSPARENT_KEY)
        root.configure(bg=TRANSPARENT_KEY)

        w = root.winfo_screenwidth()
        h = root.winfo_screenheight()
        root.geometry(f"{w}x{h}+0+0")

        canvas = tk.Canvas(
            root,
            width=w,
            height=h,
            bg=TRANSPARENT_KEY,
            highlightthickness=0,
            bd=0,
        )
        canvas.pack(fill="both", expand=True)
        self._canvas = canvas

        self._apply_clickthrough(root)
        root.withdraw()  # Oculto por defecto hasta que Winston escuche o hable
        self._visible = False

        self._animate()
        root.mainloop()

    def _animate(self) -> None:
        if not self._root or not self._canvas:
            return

        should_show = (
            self.mode != "none"
            and self.state not in {"idle", "game_mode"}
        )

        if not should_show:
            if self._visible:
                self._canvas.delete("all")
                self._root.withdraw()
                self._visible = False
            self._root.after(60, self._animate)
            return

        if not self._visible:
            self._root.deiconify()
            self._root.attributes("-topmost", True)
            self._visible = True

        c = self._canvas
        c.delete("all")

        w = self._root.winfo_screenwidth()
        h = self._root.winfo_screenheight()
        primary, secondary = STATE_COLORS.get(self.state, ("#38bdf8", "#bae6fd"))
        lvl = max(0.0, min(1.0, self.level))

        # 1. REBORDE LUMINOSO EN LOS BORDES DE LA PANTALLA
        if self.mode in {"both", "border"}:
            outer_w = 4 + int(lvl * 10)
            inset = 10 + int(lvl * 14)
            c.create_rectangle(
                2, 2, w - 2, h - 2,
                outline=primary,
                width=outer_w,
            )
            c.create_rectangle(
                inset, inset, w - inset, h - inset,
                outline=secondary,
                width=2,
            )

        # 2. ESFERA HOLOGRÁFICA FLOTANTE INFERIOR
        if self.mode in {"both", "orb"}:
            cx = w // 2
            cy = h - 105

            # Onda externa que late al ritmo de la voz
            wave_r = 34 + int(lvl * 28)
            c.create_oval(
                cx - wave_r, cy - wave_r, cx + wave_r, cy + wave_r,
                outline=secondary,
                width=2,
            )

            # Anillo segmentado giratorio
            self._angle = (self._angle + 6) % 360
            ring_r = 28 + int(lvl * 8)
            for offset in (0, 120, 240):
                c.create_arc(
                    cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r,
                    start=self._angle + offset,
                    extent=75,
                    style="arc",
                    outline=primary,
                    width=3,
                )

            # Núcleo central brillante
            core_r = 16 + int(lvl * 13)
            c.create_oval(
                cx - core_r, cy - core_r, cx + core_r, cy + core_r,
                fill=primary,
                outline=secondary,
                width=2,
            )

            # Etiqueta de estado debajo de la esfera
            label = STATE_TEXT.get(self.state, "WINSTON")
            c.create_rectangle(
                cx - 64, cy + 44, cx + 64, cy + 66,
                fill="#070b14",
                outline=primary,
                width=1,
            )
            c.create_text(
                cx, cy + 55,
                text=label,
                fill="#f8fafc",
                font=("Segoe UI", 8, "bold"),
            )

        self._root.after(33, self._animate)  # ~30 FPS