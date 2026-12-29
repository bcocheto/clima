import unittest
from types import MethodType, SimpleNamespace
from unittest import mock

import isolamento  # noqa: F401
from clima import busca, radar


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


class TestErroDoDialogo(unittest.TestCase):
    def test_erro_com_sinais_de_marcacao(self):
        falso = mock.Mock()
        with mock.patch.object(radar, "anunciar") as anunciar:
            radar.DialogoRadar._erro(falso, OSError("<urlopen error x>"))
        self.assertIn("&lt;urlopen error x&gt;", falso.estado.set_description.call_args.args[0])
        self.assertIn("<urlopen error x>", anunciar.call_args.args[1])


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

    def test_movimento_reduzido(self):
        reduzir = SimpleNamespace(REDUCE=1)

        def ligadas(animacoes, reduzido=None):
            valores = {"gtk-enable-animations": animacoes}
            if reduzido is not None:
                valores[radar.MOVIMENTO_REDUZIDO] = reduzido
            cfg = SimpleNamespace(find_property=valores.get, get_property=valores.__getitem__)
            # antes do GTK 4.22 não há nem a propriedade nem o enum
            gtk = SimpleNamespace(**({} if reduzido is None else {"ReducedMotion": reduzir}))
            with mock.patch.object(radar, "Gtk", gtk):
                return radar.animacoes_ligadas(cfg)

        self.assertTrue(ligadas(True, reduzido=0))
        self.assertFalse(ligadas(True, reduzido=1))
        self.assertFalse(ligadas(False, reduzido=0))
        self.assertTrue(ligadas(True))
        self.assertFalse(ligadas(False))


def rodar_em_thread(modulo, funcao):
    """Roda `funcao` com a thread síncrona e a fila do GLib só depois dela, como no app."""
    fila = []

    def thread(target, daemon):
        return SimpleNamespace(start=target)

    with mock.patch.object(modulo, "GLib", SimpleNamespace(idle_add=fila.append)), \
            mock.patch("threading.Thread", thread):
        funcao()
    for fn in fila:
        fn()


class TestFalhas(unittest.TestCase):
    """Os métodos rodam com um `self` falso: criar o widget exigiria display."""

    def _carregar(self, **obter):
        visao = mock.Mock(quadros=[(1, "/a", False)])
        pronto, erro = mock.Mock(), mock.Mock()
        with mock.patch.object(radar, "obter_quadros", **obter):
            rodar_em_thread(radar, lambda: radar.RadarView.carregar(visao, pronto, erro))
        return visao, pronto, erro

    def test_falha_de_rede_chama_ao_erro(self):
        falha = OSError("sem rede")
        visao, _, erro = self._carregar(side_effect=falha)
        erro.assert_called_once_with(falha)
        visao._receber.assert_not_called()

    def test_lista_vazia_e_falha(self):
        visao, pronto, erro = self._carregar(return_value=("h", []))
        erro.assert_called_once()
        pronto.assert_not_called()
        visao._receber.assert_not_called()  # os quadros anteriores ficam

    def test_sucesso(self):
        quadros = [(2, "/b", False)]
        visao, pronto, erro = self._carregar(return_value=("h", quadros))
        visao._receber.assert_called_once_with("h", quadros, pronto)
        erro.assert_not_called()

    def test_busca_por_nome_mostra_a_falha(self):
        dialogo = mock.Mock()
        dialogo.entrada.get_text.return_value = "Lisboa"
        with mock.patch.object(busca.api, "buscar_cidades", side_effect=OSError("sem rede")):
            rodar_em_thread(busca, lambda: busca.DialogoBusca._buscar(dialogo))
        dialogo._mostrar.assert_called_once_with("Lisboa", [], "sem rede")


class TestCargaDoMiniRadar(unittest.TestCase):
    """Quando o cartão carrega e o que ele anuncia, sobre um objeto falso (sem display)."""

    A = {"nome": "A", "lat": 1, "lon": 1}
    B = {"nome": "B", "lat": 2, "lon": 2}

    def setUp(self):
        self.mini = m = mock.Mock(
            cidade=None, _ok=False, _falhou=False, _carregando=False, _pedido_manual=False,
            _tentado_em=None, _anunciado=None,
        )
        m.radar = mock.Mock(lat=0, lon=0, quadros=[])
        m.radar.definir_cidade.side_effect = lambda lat, lon: setattr(m.radar, "lat", lat) or \
            setattr(m.radar, "lon", lon)
        for nome in ("definir_cidade", "esquecer_falha", "_carregar", "_pronto", "_erro",
                     "_ao_clicar"):
            setattr(m, nome, MethodType(getattr(radar.MiniRadar, nome), m))
        self.relogio = 1000.0
        for alvo, nome, novo in ((radar, "anunciar", None),
                                 (radar.time, "monotonic", lambda: self.relogio)):
            remendo = mock.patch.object(alvo, nome, **({"new": novo} if novo else {}))
            falso = remendo.start()
            self.addCleanup(remendo.stop)
            if nome == "anunciar":
                self.anunciar = falso

    def ouvido(self):
        textos = [c.args[1] for c in self.anunciar.call_args_list if c.args[1]]
        self.anunciar.reset_mock()
        return textos

    def cargas(self):
        return self.mini.radar.carregar.call_count

    def falhar(self):
        self.mini._erro(OSError())

    def test_redesenho_durante_a_carga_nao_carrega_de_novo(self):
        for _ in range(3):
            self.mini.definir_cidade(self.A)
        self.assertEqual(self.cargas(), 1)
        self.assertEqual(self.ouvido(), ["Carregando radar"])

    def test_redesenho_depois_da_falha_so_tenta_com_o_tempo(self):
        self.mini.definir_cidade(self.A)
        self.falhar()
        self.assertEqual(len(self.ouvido()), 2)  # carregando, indisponível
        for _ in range(3):
            self.mini.definir_cidade(self.A)
        self.assertEqual(self.cargas(), 1)
        self.relogio += radar.FALHA_S
        self.mini.definir_cidade(self.A)
        self.assertEqual(self.cargas(), 2)
        self.falhar()
        self.assertEqual(self.ouvido(), [])  # continua como já foi dito

    def test_outra_cidade_ou_atualizar_tentam_ja(self):
        self.mini.definir_cidade(self.A)
        self.falhar()
        self.mini.definir_cidade(self.B)
        self.assertEqual(self.cargas(), 2)
        self.falhar()
        self.mini.esquecer_falha()
        self.mini.definir_cidade(self.B)
        self.assertEqual(self.cargas(), 3)

    def test_clique_anuncia_sempre_o_resultado(self):
        self.mini.definir_cidade(self.A)
        self.falhar()
        self.ouvido()
        for _ in range(2):
            self.mini._ao_clicar()
            self.falhar()
            self.assertEqual(self.ouvido(), [
                "Carregando radar", "Radar indisponível. Ative o radar para tentar de novo."])
        self.mini._ao_clicar()
        self.mini.radar.quadros = [1]
        self.mini._pronto()
        self.assertEqual(self.ouvido(), ["Carregando radar", "Radar carregado"])
        self.mini._ao_clicar()  # com o radar no ar, abre o diálogo
        self.mini.abrir_dialogo.assert_called_once()

    def test_clique_sem_quadros_nao_diz_carregado(self):
        self.mini._ao_clicar()
        self.mini._pronto()
        self.assertEqual(self.ouvido(), ["Carregando radar", "Radar sem dados"])

    def test_clique_durante_a_carga_automatica(self):
        self.mini.definir_cidade(self.A)
        self.ouvido()
        self.mini._ao_clicar()
        self.mini.definir_cidade(self.A)  # um redesenho não apaga o pedido
        self.assertEqual(self.cargas(), 1)
        self.mini.radar.quadros = [1]
        self.mini._pronto()
        self.assertEqual(self.ouvido(), ["Radar carregado"])


if __name__ == "__main__":
    unittest.main()
