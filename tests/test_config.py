import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import isolamento  # noqa: F401
from clima import config
from clima.config import PADRAO, Config


class TestConfig(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name)
        self.caminho = self.pasta / "config.json"

    def carregar(self, conteudo):
        self.caminho.write_text(conteudo, encoding="utf-8")
        return Config(self.caminho)

    def test_caminho_padrao_segue_xdg(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.pasta)}):
            c = Config()
            c.set("alertas", False)
        self.assertEqual(c.caminho, self.pasta / "clima" / "config.json")
        self.assertFalse(json.loads(c.caminho.read_text())["alertas"])

    def test_cfg_global_esta_isolado_nos_testes(self):
        self.assertNotIn(Path.home() / ".config", config.cfg.caminho.parents)

    def test_arquivo_ausente_corrompido_ou_de_outro_formato(self):
        self.assertEqual(Config(self.caminho).valores, PADRAO)
        for conteudo in ("{", "[1, 2]", '"texto"', "null"):
            with self.subTest(conteudo=conteudo):
                self.assertEqual(self.carregar(conteudo).valores, PADRAO)

    def test_valores_que_o_app_nao_sabe_usar_voltam_ao_padrao(self):
        casos = [("temperatura", "K"), ("vento", "xyz"), ("intervalo_min", 0),
                 ("antecedencia_min", -5), ("intervalo_min", "10"), ("alertas", 0),
                 ("intervalo_min", True)]
        for chave, valor in casos:
            with self.subTest(chave=chave, valor=valor):
                c = self.carregar(json.dumps({chave: valor}))
                self.assertEqual(c.get(chave), PADRAO[chave])
                c.fmt_temp(1), c.fmt_vento(1), c.texto_janela()

    def test_valores_validos_sao_mantidos(self):
        salvo = {"temperatura": "F", "vento": "mph", "alertas": False,
                 "antecedencia_min": 30, "intervalo_min": 30, "fontes_br": False,
                 "segundo_plano": True, "iniciar_sessao": True}
        self.assertEqual(self.carregar(json.dumps(salvo)).valores, salvo)

    def test_set_nao_altera_o_padrao(self):
        antes = dict(PADRAO)
        Config(self.caminho).set("vento", "ms")
        self.assertEqual(PADRAO, antes)

    def test_formatacao(self):
        c = Config(self.caminho)
        c.set("vento", "mph")
        self.assertEqual(c.fmt_vento(100), "62 mph")
        self.assertEqual(c.fmt_temp(-0.4), "0°")
        c.set("temperatura", "F")
        self.assertEqual(c.fmt_temp(-40), "-40°")
        for minutos, texto in ((30, "30 minutos"), (60, "1 hora"), (120, "2 horas")):
            c.set("antecedencia_min", minutos)
            self.assertEqual(c.texto_janela(), texto)


if __name__ == "__main__":
    unittest.main()
