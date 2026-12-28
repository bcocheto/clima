import unittest
from unittest import mock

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


def est(**campos):
    return {"nome": "Frederico Westphalen", "km": 25, "temp": 23.6, "umidade": 89.0,
            "chuva_mm": 0.0, **campos}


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

    def test_descarta_sensor_absurdo(self):
        r = o.consenso(ATUAL, self.MODELOS, estacao=est(temp=-5.0, chuva_mm=90.0))
        self.assertEqual((r["temperature_2m"], r["votos_chuva"]), (22, "1/4"))
        self.assertFalse(any("INMET" in f for f in r["fontes"]))

    def test_raio(self):
        obs = {"lat": -27.3956, "lon": -53.4294}
        self.assertAlmostEqual(o.situar_estacao(obs, -27.36, -53.18)["km"], 25, delta=1)
        self.assertIsNone(o.situar_estacao(obs, -28.36, -53.18))
        self.assertIsNone(o.situar_estacao(None, -27.36, -53.18))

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


class TestModelos(unittest.TestCase):
    def test_parse(self):
        resp = {"current": {"temperature_2m": 27.0, "precipitation": 0.0, "cloud_cover": 86}}
        self.assertEqual(o.parse_modelo(resp)["temperature_2m"], 27.0)
        self.assertIsNone(o.parse_modelo({"current": {}}))


if __name__ == "__main__":
    unittest.main()
