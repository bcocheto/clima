import sys
from pathlib import Path

from gi.repository import Adw, Gdk, Gtk

from . import APP_ID

ICONES = Path(__file__).resolve().parent.parent / "data" / "icons"
from .controlador import Controlador
from .janela import Janela


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.controlador = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        # ícone do app também quando rodando direto do código-fonte
        if ICONES.is_dir():
            Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(str(ICONES))
        Gtk.Window.set_default_icon_name(APP_ID)
        css = Gtk.CssProvider()
        css.load_from_string(Path(__file__).with_name("estilo.css").read_text(encoding="utf-8"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def do_activate(self):
        if self.controlador is None:
            self.controlador = Controlador(self.send_notification)
            self.controlador.iniciar()
        win = self.props.active_window or Janela(self, self.controlador)
        win.present()


def main():
    return App().run(sys.argv)
