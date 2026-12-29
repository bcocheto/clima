"""Preferências sem construir a janela: `self` falso e widgets substituídos."""
import tempfile
import unittest
import weakref
from pathlib import Path
from unittest import mock

import isolamento  # noqa: F401
from clima import prefs
from clima.config import PADRAO, Config


class TestOpcoes(unittest.TestCase):
    def test_toda_opcao_da_tela_sobrevive_a_recarga(self):
        grupos = {"temperatura": prefs.TEMPERATURAS, "vento": prefs.VENTOS,
                  "antecedencia_min": prefs.ANTECEDENCIAS, "intervalo_min": prefs.INTERVALOS}
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "config.json"
            for chave, opcoes in grupos.items():
                self.assertIn(PADRAO[chave], [v for v, _ in opcoes])
                for valor, _ in opcoes:
                    Config(caminho).set(chave, valor)
                    self.assertEqual(Config(caminho).get(chave), valor, chave)


class Dialogo:
    """No lugar de `Preferencias`: `fraco` só aceita método de verdade."""

    def __init__(self):
        self.gravado = []

    def _set(self, chave, valor):
        self.gravado.append((chave, valor))


class TestPreferencias(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Config(Path(tmp.name) / "config.json")
        for p in (mock.patch.object(prefs, "cfg", self.cfg),
                  mock.patch.object(prefs, "Adw"), mock.patch.object(prefs, "Gtk")):
            p.start()
            self.addCleanup(p.stop)

    def test_set_grava_e_avisa_a_janela(self):
        dialogo = mock.Mock()
        prefs.Preferencias._set(dialogo, "vento", "ms")
        self.assertEqual(Config(self.cfg.caminho).get("vento"), "ms")
        dialogo._ao_mudar.assert_called_once_with()

    def test_combo_marca_o_valor_atual_e_grava_a_escolha(self):
        self.cfg.set("intervalo_min", 30)
        dialogo = Dialogo()
        linha = prefs.Preferencias._combo(dialogo, "t", "intervalo_min", prefs.INTERVALOS)
        linha.set_selected.assert_called_once_with(2)
        sinal, ao_selecionar = linha.connect.call_args.args
        self.assertEqual(sinal, "notify::selected")
        ao_selecionar(mock.Mock(get_selected=lambda: 0), None)
        self.assertEqual(dialogo.gravado, [("intervalo_min", 5)])

    def test_combo_com_valor_fora_da_lista_mostra_a_primeira_opcao(self):
        self.cfg.set("intervalo_min", 15)
        linha = prefs.Preferencias._combo(Dialogo(), "t", "intervalo_min", prefs.INTERVALOS)
        linha.set_selected.assert_called_once_with(0)

    def test_combo_nao_segura_o_dialogo_fechado(self):
        dialogo = Dialogo()
        ref = weakref.ref(dialogo)
        linha = prefs.Preferencias._combo(dialogo, "t", "intervalo_min", prefs.INTERVALOS)
        del dialogo
        self.assertIsNone(ref())
        linha.connect.call_args.args[1](mock.Mock(get_selected=lambda: 0), None)  # não quebra


if __name__ == "__main__":
    unittest.main()
