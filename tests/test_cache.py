import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import isolamento  # noqa: F401
from clima.cache import Cache, pasta_cache

K, D = "-23.55,-46.64", {"current": {"campo novo": "ção"}, "outro": [1, None]}


class TestCache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name) / "clima"
        self.cache = Cache(self.pasta)
        self.arquivo = self.pasta / "previsoes" / f"{K}.json"

    def test_pasta_segue_xdg(self):
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": "/tmp/xdg"}):
            self.assertEqual(pasta_cache(), Path("/tmp/xdg/clima"))

    def test_guarda_a_previsao_como_veio(self):
        self.assertIsNone(self.cache.ler_previsao(K))
        self.cache.gravar_previsao(K, D, 123.5)
        self.assertEqual(self.cache.ler_previsao(K), (D, 123.5))
        self.assertEqual(json.loads(self.arquivo.read_text(encoding="utf-8")),
                         {"versao": 1, "coletado_em": 123.5, "dados": D})

    def test_arquivo_ruim_e_ignorado(self):
        self.arquivo.parent.mkdir(parents=True)
        for conteudo in (b"", b"{", b"\xff\xfe", b"[]", b"null", b'{"dados": {}, "coletado_em": 1}',
                         b'{"versao": 0, "dados": {}, "coletado_em": 1}',
                         b'{"versao": 1, "dados": [], "coletado_em": 1}',
                         b'{"versao": 1, "dados": {}, "coletado_em": "ontem"}'):
            with self.subTest(conteudo=conteudo):
                self.arquivo.write_bytes(conteudo)
                self.assertIsNone(self.cache.ler_previsao(K))

    def test_instante_absurdo_e_ignorado(self):
        self.arquivo.parent.mkdir(parents=True)
        for instante in ("NaN", "Infinity", "1e20", "-1", "1" + "0" * 400):
            with self.subTest(instante=instante[:10]):
                self.arquivo.write_text(f'{{"versao": 1, "dados": {{}}, "coletado_em": {instante}}}')
                self.assertIsNone(self.cache.ler_previsao(K))
                (self.pasta / "alertas.json").write_text(
                    f'{{"versao": 1, "chuva": {{"a": {instante}}}, "avisos": {{}}}}')
                self.assertEqual(self.cache.ler_alertas(), ({}, {}))

    def test_gravacao_interrompida_preserva_o_arquivo_anterior(self):
        self.cache.gravar_previsao(K, D, 1)
        with mock.patch("clima.cache.os.replace", side_effect=OSError("disco cheio")):
            self.cache.gravar_previsao(K, {}, 2)
        self.cache.gravar_previsao(K, {"x": object()}, 3)  # não serializável
        self.assertEqual(self.cache.ler_previsao(K), (D, 1))
        self.assertEqual(list(self.arquivo.parent.iterdir()), [self.arquivo])

    def test_manter_so_apaga_as_outras_cidades_e_mais_nada(self):
        self.cache.manter_so([K])  # sem pasta ainda
        self.cache.gravar_previsao(K, D, 1)
        self.cache.gravar_previsao("0.00,0.00", D, 1)
        municipios = self.pasta / "municipios.json"
        municipios.write_text("[]")
        self.cache.manter_so([K])
        self.assertEqual(list(self.arquivo.parent.iterdir()), [self.arquivo])
        self.assertTrue(municipios.exists())
        self.cache.apagar_previsao(K)
        self.cache.apagar_previsao(K)
        self.assertFalse(self.arquivo.exists())

    def test_alertas(self):
        self.assertEqual(self.cache.ler_alertas(), ({}, {}))
        self.cache.gravar_alertas({K: 1.0}, {K: {"7": 2.0}})
        self.assertEqual(self.cache.ler_alertas(), ({K: 1.0}, {K: {"7": 2.0}}))
        (self.pasta / "alertas.json").write_text('{"versao": 1, "chuva": {"a": "x"}, "avisos": [1]}')
        self.assertEqual(self.cache.ler_alertas(), ({}, {}))


if __name__ == "__main__":
    unittest.main()
