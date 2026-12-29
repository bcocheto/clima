import sys
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import APP_ID, segundo_plano
from .config import cfg

ICONES = Path(__file__).resolve().parent.parent / "data" / "icons"
from .controlador import Controlador
from .janela import Janela


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.controlador = None
        self._sem_janela = False  # a próxima ativação não abre a janela (--segundo-plano)
        self._retido = False  # o app segue vivo sem janela
        self._pedido = self._desejado()  # o que já foi pedido ao sistema
        self.add_main_option(
            segundo_plano.OPCAO, 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
            "Abre sem janela, se a preferência de segundo plano estiver ligada", None,
        )

    def do_handle_local_options(self, opcoes):
        if opcoes.contains(segundo_plano.OPCAO):
            self.register(None)
            if self.get_is_remote():
                return 0  # já está rodando: nada a fazer
            self._sem_janela = True
        return -1

    def do_startup(self):
        Adw.Application.do_startup(self)
        sair = Gio.SimpleAction.new("sair", None)
        sair.connect("activate", lambda *_: self.quit())
        self.add_action(sair)
        self.set_accels_for_action("app.sair", ["<Ctrl>q"])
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
        sem_janela, self._sem_janela = self._sem_janela, False
        if sem_janela and not cfg.get("segundo_plano"):
            return  # sem janela nem segundo plano, o app encerra sozinho
        self._reter(cfg.get("segundo_plano"))
        if self.controlador is None:
            self.controlador = Controlador(self.send_notification)
            self.controlador.iniciar()
        if sem_janela:
            return
        win = self.props.active_window or Janela(self, self.controlador)
        win.present()

    # ---------- segundo plano ----------
    @staticmethod
    def _desejado():
        """(rodar em segundo plano, iniciar com a sessão); o segundo depende do primeiro."""
        ligado = cfg.get("segundo_plano")
        return ligado, ligado and cfg.get("iniciar_sessao")

    def _reter(self, sim):
        if sim and not self._retido:
            self.hold()
        elif self._retido and not sim:
            self.release()
        self._retido = sim

    def acertar_segundo_plano(self):
        """Aplica a preferência depois de uma mudança e pede ao sistema o que for preciso."""
        desejado = self._desejado()
        if desejado == self._pedido:
            return
        self._pedido = desejado
        self._reter(desejado[0])
        segundo_plano.pedir(
            self.get_dbus_connection(), desejado[1],
            lambda permitido, inicia: self._ao_responder(desejado, permitido, inicia),
        )

    def _ao_responder(self, desejado, permitido, inicia):
        if desejado != self._pedido or not desejado[0]:
            return  # a preferência já mudou de novo, ou foi só um desligamento
        if not permitido:
            cfg.set("segundo_plano", False)
            texto = "O sistema não permitiu rodar em segundo plano"
        elif desejado[1] and not inicia:
            cfg.set("iniciar_sessao", False)
            if not segundo_plano.no_flatpak() and segundo_plano.autostart_de_outra_instalacao():
                texto = "Outra instalação do Clima já cuida do início com a sessão"
            else:
                texto = "Não foi possível iniciar com a sessão"
        else:
            return
        self._pedido = self._desejado()
        self._reter(self._pedido[0])
        for win in self.get_windows():
            if isinstance(win, Janela):
                win.segundo_plano_recusado(texto)


def main():
    return App().run(sys.argv)
