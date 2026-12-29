import tempfile
import unittest
from pathlib import Path
from unittest import mock

import isolamento
from clima import app, segundo_plano


class TestAutostart(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": tmp.name})
        p.start()
        self.addCleanup(p.stop)
        self.arquivo = Path(tmp.name) / "autostart" / "io.github.bcocheto.Clima.desktop"

    def test_caminho_isolado(self):
        self.assertNotIn(Path(isolamento.CASA_REAL), segundo_plano.caminho_autostart().parents)
        self.assertEqual(segundo_plano.caminho_autostart(), self.arquivo)

    def test_liga_e_desliga(self):
        self.assertIs(segundo_plano.gravar_autostart(False), False)
        self.assertIs(segundo_plano.gravar_autostart(True), True)
        self.assertIn("--segundo-plano", self.arquivo.read_text())
        self.assertIs(segundo_plano.gravar_autostart(False), False)
        self.assertFalse(self.arquivo.exists())

    def test_desligar_preserva_o_arquivo_do_flatpak(self):
        self.arquivo.parent.mkdir()
        self.arquivo.write_text("[Desktop Entry]\nX-Flatpak=io.github.bcocheto.Clima\n")
        self.assertIs(segundo_plano.gravar_autostart(False), False)
        self.assertIn("X-Flatpak", self.arquivo.read_text())

    def test_ligar_nao_sobrescreve_o_arquivo_de_outra_instalacao(self):
        self.assertFalse(segundo_plano.autostart_de_outra_instalacao())
        self.arquivo.parent.mkdir()
        flatpak = "[Desktop Entry]\nX-Flatpak=io.github.bcocheto.Clima\n"
        self.arquivo.write_text(flatpak)
        self.assertIs(segundo_plano.gravar_autostart(True), False)
        self.assertEqual(self.arquivo.read_text(), flatpak)
        self.assertTrue(segundo_plano.autostart_de_outra_instalacao())

    def test_ligar_regrava_o_proprio_arquivo(self):
        self.assertTrue(segundo_plano.gravar_autostart(True))
        self.assertTrue(segundo_plano.gravar_autostart(True))
        self.assertFalse(segundo_plano.autostart_de_outra_instalacao())

    def test_sem_permissao_de_escrita(self):
        with mock.patch.object(Path, "write_text", side_effect=PermissionError):
            self.assertIs(segundo_plano.gravar_autostart(True), False)

    def test_comando(self):
        texto = segundo_plano.texto_autostart("/usr/bin/clima")
        self.assertIn('Exec="/usr/bin/clima" --segundo-plano\n', texto)
        texto = segundo_plano.texto_autostart("/meu código/clima/__main__.py")
        self.assertIn(" -m clima --segundo-plano\nPath=/meu código\n", texto)
        self.assertEqual(segundo_plano._aspas('/a"b $c%'), '"/a\\\\"b \\\\$c%%"')


class TestApp(unittest.TestCase):
    """`acertar_segundo_plano` com um App falso: só as decisões, sem GTK."""

    def setUp(self):
        self.valores = {"segundo_plano": True, "iniciar_sessao": True}
        cfg = mock.Mock()
        cfg.get.side_effect = self.valores.__getitem__
        cfg.set.side_effect = self.valores.__setitem__
        for alvo, novo in (("cfg", cfg), ("segundo_plano.pedir", mock.Mock())):
            p = mock.patch.object(app if alvo == "cfg" else segundo_plano, alvo.split(".")[-1], novo)
            p.start()
            self.addCleanup(p.stop)
        self.a = mock.Mock(_pedido=(False, False), _retido=False)
        self.a._desejado = app.App._desejado
        self.a._reter = lambda sim: app.App._reter(self.a, sim)
        self.a._ao_responder = lambda *x: app.App._ao_responder(self.a, *x)
        self.a.get_windows.return_value = []

    def acertar(self):
        app.App.acertar_segundo_plano(self.a)

    def responder(self, *resposta):
        segundo_plano.pedir.call_args.args[2](*resposta)

    def test_retem_uma_vez_e_solta_ao_desligar(self):
        self.acertar()
        self.acertar()  # outra preferência mudou
        self.responder(True, True)
        self.a.hold.assert_called_once_with()
        segundo_plano.pedir.assert_called_once()
        self.assertIs(segundo_plano.pedir.call_args.args[1], True)
        self.valores["segundo_plano"] = False
        self.acertar()
        self.a.release.assert_called_once_with()
        self.assertIs(segundo_plano.pedir.call_args.args[1], False)  # sem um, não há o outro

    def test_recusa_desfaz_a_preferencia(self):
        self.acertar()
        self.responder(False, False)
        self.assertFalse(self.valores["segundo_plano"])
        self.a.release.assert_called_once_with()
        self.acertar()
        segundo_plano.pedir.assert_called_once()

    def test_autostart_recusado_mantem_o_segundo_plano(self):
        self.acertar()
        self.responder(True, False)
        self.assertEqual(self.valores, {"segundo_plano": True, "iniciar_sessao": False})
        self.a.release.assert_not_called()

    def test_autostart_de_outra_instalacao_tem_mensagem_propria(self):
        casos = ((True, False, "Outra instalação do Clima já cuida do início com a sessão"),
                 (False, False, "Não foi possível iniciar com a sessão"),
                 (True, True, "Não foi possível iniciar com a sessão"))  # no Flatpak vale o portal
        for de_outra, flatpak, esperado in casos:
            with self.subTest(de_outra=de_outra, flatpak=flatpak), \
                    mock.patch.object(app, "Janela", mock.Mock), \
                    mock.patch.object(segundo_plano, "no_flatpak", return_value=flatpak), \
                    mock.patch.object(segundo_plano, "autostart_de_outra_instalacao",
                                      return_value=de_outra):
                self.valores["iniciar_sessao"], self.a._pedido = True, (True, False)
                win = mock.Mock()
                self.a.get_windows.return_value = [win]
                self.acertar()
                self.responder(True, False)
                win.segundo_plano_recusado.assert_called_once_with(esperado)

    def test_resposta_atrasada_e_ignorada(self):
        self.acertar()
        antiga = segundo_plano.pedir.call_args.args[2]
        self.valores["iniciar_sessao"] = False
        self.acertar()
        antiga(False, False)
        self.assertTrue(self.valores["segundo_plano"])


if __name__ == "__main__":
    unittest.main()
