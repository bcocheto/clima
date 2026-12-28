import unittest

from clima import radar


class TestRadar(unittest.TestCase):
    def test_ida_e_volta_de_coordenadas(self):
        x, y = radar.mundo_px(-27.36, -53.18, 7)
        lat, lon = radar.px_para_latlon(x, y, 7)
        self.assertAlmostEqual(lat, -27.36, places=4)
        self.assertAlmostEqual(lon, -53.18, places=4)

    def test_tile_conhecido(self):
        x, y = radar.mundo_px(-27.36, -53.18, 7)
        self.assertEqual((int(x // 256), int(y // 256)), (45, 74))

    def test_quadros(self):
        host, q = radar.quadros_de({"host": "h", "radar": {
            "past": [{"time": 1, "path": "/a"}], "nowcast": [{"time": 2, "path": "/b"}]}})
        self.assertEqual(q, [(1, "/a", False), (2, "/b", True)])
        self.assertEqual(radar.url_radar(host, "/a", 7, 45, 74), "h/a/256/7/45/74/2/1_1.png")


class TestCache(unittest.TestCase):
    def setUp(self):
        radar._CACHE.clear()
        radar._DEMANDAS.clear()
        self.addCleanup(radar._CACHE.clear)
        self.addCleanup(radar._DEMANDAS.clear)

    def _faltas_por_ciclo(self, n):
        """Percorre n tiles duas vezes, baixando o que faltar; devolve as faltas de cada volta."""
        voltas = []
        for _ in range(2):
            faltas = [u for u in range(n) if radar._cache_get(u) is None and not radar._cache_put(u, "t")]
            voltas.append(len(faltas))
        return voltas

    def test_demanda_no_pior_alinhamento(self):
        self.assertEqual(radar.demanda(960, 200, 6), 5 * 2 * 7)
        self.assertEqual(radar.demanda(900, 552, 13), 5 * 4 * 14)

    def test_limite_cresce_so_quando_precisa(self):
        self.assertEqual(radar.limite_cache([]), radar.CACHE_MAX)
        self.assertEqual(radar.limite_cache([70]), radar.CACHE_MAX)
        self.assertEqual(radar.limite_cache([70, 280]), 350)

    def test_ciclo_maior_que_o_minimo_nao_rebaixa(self):
        radar._DEMANDAS.update(mini=70, dialogo=280)
        self.assertEqual(self._faltas_por_ciclo(350), [350, 0])

    def test_sem_demanda_registrada_o_ciclo_rebaixaria_tudo(self):
        self.assertEqual(self._faltas_por_ciclo(350), [350, 350])

    def test_apara_ao_fechar_o_dialogo(self):
        radar._DEMANDAS.update(mini=70, dialogo=280)
        self._faltas_por_ciclo(350)
        del radar._DEMANDAS["dialogo"]
        radar._cache_aparar()
        self.assertEqual(len(radar._CACHE), radar.CACHE_MAX)
        self.assertIn(349, radar._CACHE)
        self.assertNotIn(0, radar._CACHE)


class TestAnimacao(unittest.TestCase):
    def test_deve_animar(self):
        casos = [
            # tem_quadros, na_tela, tocando, automatico, animacoes_ligadas, esperado
            (True, True, False, True, True, True),  # mini-radar
            (True, True, False, True, False, False),  # mini com animações desligadas
            (True, True, True, False, False, True),  # play no diálogo é pedido explícito
            (True, True, False, False, True, False),  # diálogo parado
            (True, False, True, True, True, False),  # minimizada ou escondida
            (False, True, True, True, True, False),  # sem quadros
        ]
        for *args, esperado in casos:
            with self.subTest(args=args):
                self.assertIs(radar.deve_animar(*args), esperado)

    def test_indice_observado_ignora_previsao(self):
        self.assertEqual(radar.indice_observado([(1, "/a", False), (2, "/b", False), (3, "/c", True)]), 1)
        self.assertEqual(radar.indice_observado([(3, "/c", True)]), 0)
        self.assertEqual(radar.indice_observado([]), 0)

    def test_espera_atualizar(self):
        total = radar.ATUALIZAR_S
        self.assertEqual(radar.espera_atualizar(None, 1000), total)
        self.assertEqual(radar.espera_atualizar(1000, 1000), total)
        self.assertEqual(radar.espera_atualizar(1000, 1100), total - 100)
        self.assertEqual(radar.espera_atualizar(1000, 1000 + 5 * total), 0)  # voltou horas depois
        self.assertEqual(radar.espera_atualizar(5000, 1000), total)  # relógio atrasado


if __name__ == "__main__":
    unittest.main()
