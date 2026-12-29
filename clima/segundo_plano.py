"""Pedido ao sistema para rodar em segundo plano e para iniciar com a sessão (sem GTK).

No Flatpak, pelo portal org.freedesktop.portal.Background: cada pedido regrava também o início
automático, então os dois valores vão sempre juntos. Fora dele não há a quem pedir permissão, e o
início com a sessão é um arquivo em ~/.config/autostart.
"""
import os
import sys
from pathlib import Path

from gi.repository import Gio, GLib

from . import APP_ID

OPCAO = "segundo-plano"
_PORTAL = "org.freedesktop.portal.Desktop"
_CAMINHO = "/org/freedesktop/portal/desktop"
_MARCA = "X-Clima-Autostart=true"  # o portal grava o do Flatpak com o mesmo nome de arquivo
_pedidos = 0


def no_flatpak():
    return Path("/.flatpak-info").exists()


def pedir(conexao, iniciar, ao_responder):
    """Chama `ao_responder(permitido, inicia_com_a_sessao)`. Só para quando o segundo plano está
    ligado ou acabou de ser desligado; não pede nada fora do Flatpak."""
    if no_flatpak():
        _pedir_ao_portal(conexao, iniciar, ao_responder)
    else:
        ao_responder(True, gravar_autostart(iniciar))


# ---------- portal ----------
def _pedir_ao_portal(conexao, iniciar, ao_responder):
    global _pedidos
    _pedidos += 1
    token = f"clima{os.getpid()}_{_pedidos}"
    remetente = conexao.get_unique_name()[1:].replace(".", "_")
    pedido = f"{_CAMINHO}/request/{remetente}/{token}"
    assinatura = None

    def encerrar(permitido, inicia):
        nonlocal assinatura
        if assinatura is not None:
            conexao.signal_unsubscribe(assinatura)
            assinatura = None
            ao_responder(permitido, inicia)

    def ao_resposta(_con, _rem, _cam, _iface, _sinal, parametros):
        resposta, resultados = parametros.unpack()
        encerrar(
            resposta == 0 and resultados.get("background", False),
            resposta == 0 and resultados.get("autostart", False),
        )

    def ao_chamar(con, resultado):
        try:
            con.call_finish(resultado)
        except GLib.Error:
            # sem portal não há quem proíba (nem quem encerre) o app, mas também não há autostart
            encerrar(True, False)

    # assina antes de pedir: a resposta pode chegar antes do retorno da chamada
    assinatura = conexao.signal_subscribe(
        _PORTAL, "org.freedesktop.portal.Request", "Response", pedido, None,
        Gio.DBusSignalFlags.NONE, ao_resposta,
    )
    opcoes = {
        "handle_token": GLib.Variant("s", token),
        "reason": GLib.Variant("s", "Avisar de chuva e de alertas do INMET com a janela fechada"),
        "autostart": GLib.Variant("b", iniciar),
        "commandline": GLib.Variant("as", ["clima", f"--{OPCAO}"]),
        "dbus-activatable": GLib.Variant("b", False),
    }
    conexao.call(
        _PORTAL, _CAMINHO, "org.freedesktop.portal.Background", "RequestBackground",
        GLib.Variant("(sa{sv})", ("", opcoes)), GLib.VariantType("(o)"),
        Gio.DBusCallFlags.NONE, -1, None, ao_chamar,
    )


# ---------- fora do Flatpak ----------
def caminho_autostart():
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "autostart" / f"{APP_ID}.desktop"


def _aspas(texto):
    """Argumento da chave Exec, com as regras de escape da especificação de .desktop."""
    for c in '\\"`$':
        texto = texto.replace(c, "\\" + c)
    return '"' + texto.replace("\\", "\\\\").replace("%", "%%") + '"'


def texto_autostart(programa=None):
    """`programa`: como o app foi aberto (sys.argv[0])."""
    programa = Path(programa or sys.argv[0]).absolute()
    linhas = ["[Desktop Entry]", "Type=Application", "Name=Clima", f"Icon={APP_ID}", _MARCA]
    if programa.name == "__main__.py":  # python3 -m clima, a partir do código
        linhas += [f"Exec={_aspas(sys.executable)} -m clima --{OPCAO}",
                   f"Path={programa.parent.parent}"]
    else:
        linhas.append(f"Exec={_aspas(str(programa))} --{OPCAO}")
    return "\n".join(linhas) + "\n"


def autostart_de_outra_instalacao():
    """True se o arquivo existe sem a marca daqui (o do Flatpak, ou um editado à mão)."""
    try:
        texto = caminho_autostart().read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return False
    except OSError:  # não dá para ler: na dúvida, não é nosso
        return True
    return _MARCA not in texto


def gravar_autostart(ligado):
    """Cria ou apaga o arquivo, sem tocar no de outra instalação.

    Devolve se o app daqui vai iniciar com a sessão; False ao ligar faz a interface avisar.
    """
    caminho = caminho_autostart()
    try:
        if autostart_de_outra_instalacao():
            return False
        if ligado:
            caminho.parent.mkdir(parents=True, exist_ok=True)
            caminho.write_text(texto_autostart(), encoding="utf-8")
        else:
            caminho.unlink(missing_ok=True)
    except OSError:
        return not ligado and caminho.exists()
    return ligado
