import threading
import time
import unittest
from unittest import mock

import isolamento  # noqa: F401
from clima import observacao as o

ATUAL = {
    "temperature_2m": 24.2, "apparent_temperature": 28.7, "relative_humidity_2m": 83,
    "weather_code": 80, "precipitation": 0.4, "cloud_cover": 48,
}


def mod(temp, chuva, nuv, umid=70):
    return {"temperature_2m": temp, "relative_humidity_2m": umid,
            "precipitation": chuva, "cloud_cover": nuv}


class TestConsenso(unittest.TestCase):
    def test_modelo_sozinho_nao_basta_para_chuva(self):
        # caso real (Ametista do Sul): best_match dizia pancadas; 2 dos 3 outros, sem chuva
        modelos = {"icon": mod(27.0, 0.0, 86), "gfs": mod(26.7, 0.1, 0), "ecmwf": mod(24.8, 0.2, 96)}
        r = o.consenso(ATUAL, modelos)
        self.assertFalse(r["chovendo"])
        self.assertEqual(r["weather_code"], 3)  # nebulosidade mediana ~67% -> nublado
        self.assertGreater(r["temperature_2m"], 24.2)
        self.assertAlmostEqual(r["apparent_temperature"] - r["temperature_2m"], 4.5, places=0)

    def test_consenso_de_chuva(self):
        modelos = {"a": mod(22, 1.0, 100), "b": mod(21, 0.5, 100), "c": mod(22, 0.3, 100)}
        r = o.consenso(ATUAL, modelos)
        self.assertTrue(r["chovendo"])
        self.assertEqual(r["weather_code"], 80)

    def test_radar_confirma_chuva_com_um_voto(self):
        modelos = {"a": mod(22, 0.0, 90), "b": mod(22, 0.0, 90), "c": mod(22, 0.0, 90)}
        self.assertTrue(o.consenso(ATUAL, modelos, radar=True)["chovendo"])
        self.assertFalse(o.consenso(ATUAL, modelos, radar=False)["chovendo"])

    def test_metar_proximo_manda(self):
        metar = {"estacao": "SBPA", "km": 12, "temp": 28, "umidade": 55, "chuva": False, "nuvens": 15}
        modelos = {"a": mod(22, 1.0, 100), "b": mod(21, 1.0, 100), "c": mod(22, 1.0, 100)}
        r = o.consenso(ATUAL, modelos, metar=metar)
        self.assertEqual((r["temperature_2m"], r["relative_humidity_2m"]), (28, 55))
        self.assertFalse(r["chovendo"])
        self.assertEqual(r["weather_code"], 1)


class TestOrvalho(unittest.TestCase):
    ATUAL = {**ATUAL, "temperature_2m": 33.0, "relative_humidity_2m": 48, "dew_point_2m": 20.6}
    MODELOS = {"a": mod(33, 0.0, 10, 48)}

    def metar(self, umidade):
        return {"estacao": "SBPA", "km": 12, "temp": 33, "umidade": umidade,
                "chuva": False, "nuvens": 15}

    def test_orvalho_acompanha_a_umidade_corrigida(self):
        r = o.consenso(self.ATUAL, self.MODELOS, self.metar(30))
        self.assertEqual(r["dew_point_2m"], 13.1)
        self.assertEqual(o.consenso(self.ATUAL, self.MODELOS, self.metar(0))["dew_point_2m"], -30.2)

    def test_sem_correcao_o_orvalho_do_modelo_fica(self):
        self.assertNotIn("dew_point_2m", o.consenso(self.ATUAL, self.MODELOS))
        sem_campo = {k: v for k, v in self.ATUAL.items() if k != "dew_point_2m"}
        self.assertNotIn("dew_point_2m", o.consenso(sem_campo, self.MODELOS, self.metar(30)))

    def test_refinar_leva_o_orvalho_para_a_tela(self):
        with mock.patch.object(o, "modelos_atuais", return_value=self.MODELOS), \
                mock.patch.object(o, "metar_proximo", return_value=self.metar(30)), \
                mock.patch("clima.radar.eco_no_ponto", return_value=None):
            d = o.refinar({"current": dict(self.ATUAL)}, -27.36, -53.18)
        self.assertEqual(d["current"]["dew_point_2m"], 13.1)
        self.assertEqual(d["current_modelo"]["dew_point_2m"], 20.6)


def est(**campos):
    return {"nome": "Frederico Westphalen", "km": 25, "temp": 23.6, "umidade": 89.0,
            "chuva_mm": 0.0, "instante": time.time(), **campos}


class TestEstacao(unittest.TestCase):
    MODELOS = {"a": mod(22, 0.0, 90), "b": mod(22, 0.0, 90), "c": mod(22, 0.0, 90)}
    METAR = {"estacao": "SBPA", "km": 30, "temp": 28, "umidade": 55, "chuva": False, "nuvens": 15}

    def test_estacao_substitui_a_mediana_e_aparece_na_origem(self):
        r = o.consenso(ATUAL, self.MODELOS, estacao=est())
        self.assertEqual((r["temperature_2m"], r["relative_humidity_2m"]), (23.6, 89))
        self.assertIn("INMET Frederico Westphalen (25 km)", r["fontes"])

    def test_vence_a_medicao_mais_proxima(self):
        perto = o.consenso(ATUAL, self.MODELOS, self.METAR, estacao=est(km=25))
        longe = o.consenso(ATUAL, self.MODELOS, self.METAR, estacao=est(km=35))
        self.assertEqual((perto["temperature_2m"], longe["temperature_2m"]), (23.6, 28))
        self.assertEqual(perto["weather_code"], 1)  # o céu continua vindo do METAR

    def test_sem_umidade_mantem_a_que_havia(self):
        r = o.consenso(ATUAL, self.MODELOS, self.METAR, estacao=est(umidade=None))
        self.assertEqual((r["temperature_2m"], r["relative_humidity_2m"]), (23.6, 55))

    def test_chuva_da_hora_e_um_voto(self):
        seca = o.consenso(ATUAL, self.MODELOS, radar=True, estacao=est())
        self.assertTrue(seca["chovendo"])  # zero na última hora não desmente o radar
        self.assertFalse(o.consenso(ATUAL, self.MODELOS, estacao=est(chuva_mm=8.0))["chovendo"])
        dois = {**self.MODELOS, "a": mod(22, 1.0, 90)}
        self.assertTrue(o.consenso(ATUAL, dois, estacao=est(chuva_mm=8.0))["chovendo"])

    def test_limiar_de_chuva_da_estacao(self):
        dois = {**self.MODELOS, "a": mod(22, 1.0, 90)}  # com o ATUAL, 2 votos de modelos
        for mm, votos in ((0.9, "2/5"), (1.0, "3/5"), (None, "2/4")):
            with self.subTest(mm=mm):
                r = o.consenso(ATUAL, dois, estacao=est(chuva_mm=mm))
                self.assertEqual((r["votos_chuva"], r["chovendo"]), (votos, votos == "3/5"))

    def test_chuva_antiga_da_estacao_nao_conta(self):
        dois = {**self.MODELOS, "a": mod(22, 1.0, 90)}
        seco = {**ATUAL, "precipitation": 0.0}
        for minutos, conta in ((75, True), (76, False)):
            with self.subTest(minutos=minutos):
                antiga = est(chuva_mm=8.0, instante=1_000_000)
                agora = 1_000_000 + minutos * 60
                r = o.consenso(ATUAL, dois, estacao=antiga, agora=agora)
                self.assertEqual((r["votos_chuva"], r["chovendo"]), ("3/5" if conta else "2/4", conta))
                self.assertEqual(r["temperature_2m"], 23.6)  # a temperatura continua valendo
                r = o.consenso(seco, self.MODELOS, radar=True, estacao=antiga, agora=agora)
                self.assertIs(r["chovendo"], conta)

    def test_so_e_citada_quando_contribui(self):
        def citada(metar=self.METAR, radar=None, **campos):
            r = o.consenso(ATUAL, self.MODELOS, metar, radar, est(**campos))
            return any("INMET" in f for f in r["fontes"])

        self.assertFalse(citada(km=35))  # o METAR mais perto definiu tudo
        self.assertFalse(citada(km=35, chuva_mm=0.5))
        self.assertFalse(citada(km=35, chuva_mm=8.0, instante=time.time() - 80 * 60))
        self.assertTrue(citada(km=35, chuva_mm=8.0))
        self.assertTrue(citada(km=35, chuva_mm=0.5, radar=True))  # confirma o eco do radar
        self.assertTrue(citada(km=25))
        self.assertTrue(citada(metar=None))

    def test_descarta_sensor_absurdo(self):
        r = o.consenso(ATUAL, self.MODELOS, estacao=est(temp=-5.0, chuva_mm=90.0))
        self.assertEqual((r["temperature_2m"], r["votos_chuva"]), (22, "1/4"))
        self.assertFalse(any("INMET" in f for f in r["fontes"]))

    def test_raio(self):
        obs = {"lat": -27.3956, "lon": -53.4294}
        self.assertAlmostEqual(o.situar_estacao(obs, -27.36, -53.18)["km"], 25, delta=1)
        self.assertIsNone(o.situar_estacao(obs, -28.36, -53.18))
        self.assertIsNone(o.situar_estacao(None, -27.36, -53.18))

    def test_refinar_usa_a_estacao(self):
        obs = est(lat=-27.3956, lon=-53.4294)
        del obs["km"]
        cidade = {"nome": "X", "ibge": 1}
        with mock.patch("clima.api.obter_json", side_effect=OSError), \
                mock.patch("clima.fontes.estacao_inmet", return_value=obs) as inmet, \
                mock.patch("clima.radar.eco_no_ponto", return_value=None):
            d = o.refinar({"current": dict(ATUAL)}, -27.36, -53.18, cidade)
        inmet.assert_called_once_with(cidade)
        self.assertEqual(d["current"]["temperature_2m"], 23.6)
        self.assertEqual(d["current"]["relative_humidity_2m"], 89)
        self.assertEqual(d["ajuste"]["fontes"], ["INMET Frederico Westphalen (25 km)"])

    def test_refinar_sobrevive_a_queda_das_fontes(self):
        for cidade in (None, {"nome": "X", "ibge": 1}):
            with mock.patch("clima.api.obter_json", side_effect=OSError), \
                    mock.patch("clima.fontes.estacao_inmet", side_effect=OSError) as inmet, \
                    mock.patch("clima.radar.eco_no_ponto", side_effect=OSError):
                d = o.refinar({"current": dict(ATUAL)}, -27.36, -53.18, cidade)
            self.assertEqual(d["current"]["temperature_2m"], 24.2)
            self.assertEqual(inmet.called, cidade is not None)  # desligada: nem consulta


class TestMetar(unittest.TestCase):
    def test_escolhe_o_mais_proximo_e_le_chuva(self):
        agora = 1_000_000
        lista = [
            {"icaoId": "LONGE", "lat": -29.0, "lon": -53.0, "obsTime": agora, "temp": 20, "rawOb": "x"},
            {"icaoId": "PERTO", "lat": -27.5, "lon": -53.2, "obsTime": agora, "temp": 22, "dewp": 21,
             "cover": "OVC", "rawOb": "METAR PERTO 121400Z 27007KT 9999 -RA OVC010 22/21 Q1016"},
        ]
        m = o.escolher_metar(lista, -27.36, -53.18, agora)
        self.assertEqual(m["estacao"], "PERTO")
        self.assertTrue(m["chuva"])
        self.assertGreater(m["umidade"], 90)

    def test_ignora_distante_ou_velho(self):
        lista = [{"icaoId": "A", "lat": -29, "lon": -53, "obsTime": 0, "temp": 20}]
        self.assertIsNone(o.escolher_metar(lista, -27.36, -53.18, 10_000))

    def test_vizinhanca_nao_e_chuva(self):
        lista = [{"icaoId": "A", "lat": -27.4, "lon": -53.2, "obsTime": 1, "temp": 20,
                  "rawOb": "METAR A 1Z 27007KT 9999 VCSH FEW040 20/10 Q1016"}]
        self.assertFalse(o.escolher_metar(lista, -27.36, -53.18, 2)["chuva"])


class TestArEmParalelo(unittest.TestCase):
    HORAS = {"time": ["2026-12-29T12:00"]}

    def setUp(self):
        o.api._ar.clear()
        self.addCleanup(o.api._ar.clear)
        self.liberar, self.respondeu = threading.Event(), threading.Event()
        self.addCleanup(self.liberar.set)
        self.previsao_pedida, self.ar_pedido = threading.Event(), threading.Event()

    def buscar(self, ar, espera):
        def get(url, params=None, timeout=20):
            if url == o.api.AR_URL:
                self.ar_pedido.set()
                return ar()
            self.previsao_pedida.set()
            return {"current": {}}

        with mock.patch.object(o.api, "_get", side_effect=get) as pedidos, \
                mock.patch.object(o, "refinar", side_effect=lambda d, *_: d), \
                mock.patch.object(o, "ESPERA_AR_S", espera):
            d = o.previsao_refinada(1.0, 2.0)
            self.assertTrue(self.ar_pedido.wait(5))
        self.assertEqual(pedidos.call_count, 2)
        return d

    def test_ar_travado_nao_segura_a_previsao(self):
        def travado():
            self.liberar.wait(5)
            self.respondeu.set()
            return {"hourly": self.HORAS}

        self.assertIsNone(self.buscar(travado, espera=0)["ar"])
        self.assertFalse(self.respondeu.is_set())
        self.assertTrue(self.previsao_pedida.is_set())

    def test_ar_entra_na_previsao(self):
        self.assertEqual(self.buscar(lambda: {"hourly": self.HORAS}, espera=5)["ar"], self.HORAS)


class TestModelos(unittest.TestCase):
    def test_parse(self):
        resp = {"current": {"temperature_2m": 27.0, "precipitation": 0.0, "cloud_cover": 86}}
        self.assertEqual(o.parse_modelo(resp)["temperature_2m"], 27.0)
        self.assertIsNone(o.parse_modelo({"current": {}}))


if __name__ == "__main__":
    unittest.main()
