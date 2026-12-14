"""Interface no Windows: ícone na bandeja, atalho global, notificações e diálogo de título."""
from __future__ import annotations

import ctypes
import logging
import os
import threading
import tkinter as tk
from collections.abc import Callable
from pathlib import Path

import keyboard
import pystray
from PIL import Image, ImageDraw
from win11toast import notify

from meet_notes.config import Config
from meet_notes.controller import Controller

log = logging.getLogger(__name__)

APP_NAME = "Anotador de reuniões"
TITLE_TIMEOUT_S = 60


class ToastNotifier:
    def info(self, title: str, message: str, open_path: Path | None = None) -> None:
        self._show(title, message, open_path)

    def error(self, title: str, message: str) -> None:
        self._show(f"⚠️ {title}", message, None)

    def _show(self, title: str, message: str, open_path: Path | None) -> None:
        log.info("Notificação: %s", title)
        try:
            if open_path:
                notify(title, message, on_click=open_path.resolve().as_uri())
            else:
                notify(title, message)
        except Exception:
            log.exception("Falha ao mostrar notificação")


def ask_title(timeout_s: int = TITLE_TIMEOUT_S) -> str | None:
    """Janela pequena pedindo o título. Fecha sozinha depois de `timeout_s` segundos."""
    result: dict[str, str | None] = {"title": None}
    root = tk.Tk()
    root.title(APP_NAME)
    root.attributes("-topmost", True)
    root.resizable(False, False)
    tk.Label(root, text="Título da reunião (opcional):").pack(padx=12, pady=(12, 4), anchor="w")
    value = tk.StringVar()
    entry = tk.Entry(root, textvariable=value, width=50)
    entry.pack(padx=12)
    entry.focus_force()

    def ok(*_args: object) -> None:
        result["title"] = value.get()
        root.destroy()

    buttons = tk.Frame(root)
    buttons.pack(pady=12)
    tk.Button(buttons, text="OK", width=10, command=ok).pack(side="left", padx=4)
    tk.Button(buttons, text="Pular", width=10, command=root.destroy).pack(side="left", padx=4)
    root.bind("<Return>", ok)
    root.bind("<Escape>", lambda _e: root.destroy())
    root.after(timeout_s * 1000, root.destroy)
    root.mainloop()
    return result["title"]


def _icon_image(recording: bool) -> Image.Image:
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    color = (220, 38, 38, 255) if recording else (120, 120, 120, 255)
    ImageDraw.Draw(image).ellipse((8, 8, 56, 56), fill=color)
    return image


DEFAULT_HOTKEY = "ctrl+alt+r"
WM_REFRESH = 0x0400 + 20  # WM_USER + 20 (o pystray usa +10 e +11)


class _TrayIcon(pystray.Icon):
    """Ícone cuja atualização sempre roda na thread da bandeja.

    No Windows, o pystray recria o menu (DestroyMenu) sem trava; chamado de outra thread
    enquanto o menu está aberto, o menu pode quebrar. Por isso as outras threads só postam
    uma mensagem para a janela da bandeja, e a atualização acontece no laço de mensagens dela.
    """

    def __init__(self, *args, on_refresh, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._on_refresh = on_refresh
        handlers = getattr(self, "_message_handlers", None)  # interno do pystray (backend win32)
        self._can_post = isinstance(handlers, dict)
        if self._can_post:
            handlers[WM_REFRESH] = lambda _wparam, _lparam: self._on_refresh()

    def request_refresh(self) -> None:
        hwnd = getattr(self, "_hwnd", None)
        if self._can_post and hwnd:
            ctypes.windll.user32.PostMessageW(hwnd, WM_REFRESH, 0, 0)
        else:  # ícone ainda não está rodando (ou outro backend do pystray)
            self._on_refresh()


def _in_background(fn: Callable[[], None]) -> Callable[[], None]:
    """Ação do menu fora da thread da bandeja: iniciar/parar pode levar alguns segundos."""
    return lambda: threading.Thread(target=fn, daemon=True).start()


def run_tray(config: Config, controller: Controller, notifier: ToastNotifier) -> None:
    """Bloqueia até o usuário escolher 'Sair'."""
    hotkey = _register_hotkey(config.hotkey, controller, notifier)

    def toggle_label(_item: pystray.MenuItem) -> str:
        return "Parar gravação" if controller.is_recording else f"Iniciar gravação ({hotkey})"

    def pending_label(_item: pystray.MenuItem) -> str:
        return f"Reprocessar reuniões pendentes ({len(controller.pending())})"

    def has_pending(_item: pystray.MenuItem) -> bool:
        return bool(controller.pending())

    def open_folder() -> None:
        os.startfile(config.output_dir)

    def quit_app(icon: pystray.Icon) -> None:
        def finish() -> None:
            if controller.is_recording:
                controller.stop()
            if controller.is_busy:  # não interromper um resumo no meio (geraria arquivos duplicados)
                notifier.info("Fechando…", "O app fecha assim que terminar de processar a reunião.")
                controller.wait_idle()
            keyboard.unhook_all()
            icon.stop()

        threading.Thread(target=finish, daemon=True).start()

    def refresh() -> None:  # sempre na thread da bandeja (ver _TrayIcon)
        icon.icon = _icon_image(controller.is_recording)
        icon.title = f"{APP_NAME} — gravando" if controller.is_recording else APP_NAME
        icon.update_menu()

    icon = _TrayIcon(
        "meet-notes",
        _icon_image(False),
        APP_NAME,
        menu=pystray.Menu(
            pystray.MenuItem(toggle_label, _in_background(controller.toggle), default=True),
            pystray.MenuItem("Abrir pasta de reuniões", open_folder),
            pystray.MenuItem(pending_label, _in_background(controller.process_pending), visible=has_pending),
            pystray.MenuItem("Sair", quit_app),
        ),
        on_refresh=refresh,
    )

    controller.on_change = icon.request_refresh
    icon.run()


def _register_hotkey(hotkey: str, controller: Controller, notifier: ToastNotifier) -> str:
    """Registra o atalho; se o do config.toml for inválido, avisa e usa o padrão."""
    try:
        keyboard.add_hotkey(hotkey, controller.toggle)
        return hotkey
    except Exception:
        log.exception("Atalho inválido: %r", hotkey)
        notifier.error("Atalho inválido", f"'{hotkey}' não funcionou; usando {DEFAULT_HOTKEY}.")
        keyboard.add_hotkey(DEFAULT_HOTKEY, controller.toggle)
        return DEFAULT_HOTKEY
