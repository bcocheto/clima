import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import isolamento  # noqa: F401
from clima.store import PADRAO, Store, chave, pasta_config

NATAL = {"nome": "São Gonçalo", "regiao": "RN, Brasil", "lat": -5.793, "lon": -35.329}


class TestCaminhos(unittest.TestCase):
    def test_pasta_config(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/tmp/xdg"}):
            self.assertEqual(pasta_config(), Path("/tmp/xdg/clima"))
            self.assertEqual(Store().caminho, Path("/tmp/xdg/clima/cidades.json"))
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "", "HOME": "/tmp/casa"}):
            self.assertEqual(pasta_config(), Path("/tmp/casa/.config/clima"))

    def test_chave_agrupa_pontos_proximos(self):
        self.assertEqual(chave({"lat": -5.793, "lon": -35.329}), "-5.79,-35.33")


class TestStore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.caminho = Path(tmp.name) / "cidades.json"

    def test_arquivo_invalido_ou_vazio_cai_no_padrao(self):
        for conteudo in ("{", "[]", '{"nome": "x"}', "null"):
            with self.subTest(conteudo=conteudo):
                self.caminho.write_text(conteudo, encoding="utf-8")
                self.assertEqual(Store(self.caminho).cidades, PADRAO)

    def test_entradas_invalidas_sao_descartadas(self):
        ruins = [
            {"nome": "sem posição", "regiao": ""}, {**NATAL, "lat": "-5.79"}, {**NATAL, "lat": None},
            {**NATAL, "lon": float("nan")}, {**NATAL, "lat": 91}, {**NATAL, "lon": True},
            {**NATAL, "lat": 10**400}, {**NATAL, "nome": ""}, {"lat": 1, "lon": 2}, "texto", None,
        ]
        self.caminho.write_text(json.dumps([*ruins, NATAL]), encoding="utf-8")
        self.assertEqual(Store(self.caminho).cidades, [NATAL])
        self.caminho.write_text(json.dumps(ruins), encoding="utf-8")
        self.assertEqual(Store(self.caminho).cidades, PADRAO)

    def test_regiao_ausente_vira_texto_vazio(self):
        self.caminho.write_text('[{"nome": "x", "lat": 1, "lon": 2, "ibge": 5}]', encoding="utf-8")
        self.assertEqual(Store(self.caminho).cidades,
                         [{"nome": "x", "lat": 1, "lon": 2, "ibge": 5, "regiao": ""}])

    def test_padrao_nao_e_mutado(self):
        s = Store(self.caminho)
        s.cidades[0]["nome"] = "outro"
        s.adicionar(NATAL)
        self.assertEqual([c["nome"] for c in PADRAO], ["São Paulo"])

    def test_grava_acentos_legiveis(self):
        Store(self.caminho).adicionar(NATAL)
        self.assertIn("São Gonçalo", self.caminho.read_text(encoding="utf-8"))
        self.assertEqual(Store(self.caminho).cidades[1], NATAL)

    def test_adicionar_ponto_proximo_nao_duplica(self):
        s = Store(self.caminho)
        i = s.adicionar(NATAL)
        self.assertEqual(s.adicionar({**NATAL, "nome": "vizinha", "lat": -5.791}), i)
        self.assertEqual(len(s.cidades), 2)

    def test_remover_todas_volta_ao_padrao_na_proxima_leitura(self):
        s = Store(self.caminho)
        s.remover(PADRAO[0])
        self.assertEqual(s.cidades, [])
        self.assertEqual(Store(self.caminho).cidades, PADRAO)


if __name__ == "__main__":
    unittest.main()
