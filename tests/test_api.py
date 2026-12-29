import gzip
import json
import unittest
import urllib.error
import urllib.parse
from unittest import mock

import isolamento  # noqa: F401
from clima import __version__, api


def resposta(corpo):
    r = mock.MagicMock()
    r.__enter__.return_value.read.return_value = corpo
    return r


class TestObterJson(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(api.urllib.request, "urlopen")
        self.urlopen = patch.start()
        self.addCleanup(patch.stop)
        self.urlopen.return_value = resposta(b'{"a": 1}')

    def pedido(self):
        return self.urlopen.call_args.args[0]

    def test_json_simples_sem_parametros(self):
        self.assertEqual(api.obter_json("https://exemplo.invalid/x"), {"a": 1})
        self.assertEqual(self.pedido().full_url, "https://exemplo.invalid/x")
        self.assertEqual(self.urlopen.call_args.kwargs["timeout"], 20)

    def test_parametros_codificados_e_timeout(self):
        api.obter_json("https://exemplo.invalid/x", {"name": "São José & cia"}, timeout=3)
        consulta = urllib.parse.urlsplit(self.pedido().full_url).query
        self.assertEqual(urllib.parse.parse_qs(consulta), {"name": ["São José & cia"]})
        self.assertEqual(self.urlopen.call_args.kwargs["timeout"], 3)

    def test_user_agent_vem_da_versao_e_nao_identifica_ninguem(self):
        api.obter_json("https://exemplo.invalid/x")
        agente = self.pedido().get_header("User-agent")
        self.assertEqual(agente, f"clima-gtk/{__version__}")
        for proibido in ("@", "://", "github", "cocheto"):
            self.assertNotIn(proibido, agente.lower())

    def test_descompacta_gzip(self):
        self.urlopen.return_value = resposta(gzip.compress(json.dumps([1, 2]).encode()))
        self.assertEqual(api.obter_json("https://exemplo.invalid/x"), [1, 2])

    def test_erros_sobem_para_quem_chamou(self):
        self.urlopen.return_value = resposta(b"<html>")
        with self.assertRaises(ValueError):
            api.obter_json("https://exemplo.invalid/x")
        self.urlopen.side_effect = urllib.error.URLError("sem rede")
        with self.assertRaises(urllib.error.URLError):
            api.obter_json("https://exemplo.invalid/x")


class TestOpenMeteo(unittest.TestCase):
    def test_buscar_cidades(self):
        dados = {"results": [
            {"name": "Recife", "admin1": "Pernambuco", "country": "Brasil",
             "country_code": "BR", "latitude": -8.05, "longitude": -34.88},
            {"name": "Ilha", "latitude": 1.0, "longitude": 2.0},
        ]}
        with mock.patch.object(api, "_get", return_value=dados) as get:
            cidades = api.buscar_cidades("rec", quantidade=3)
        self.assertEqual(cidades, [
            {"nome": "Recife", "regiao": "Pernambuco, Brasil", "pais": "BR",
             "lat": -8.05, "lon": -34.88},
            {"nome": "Ilha", "regiao": "", "pais": None, "lat": 1.0, "lon": 2.0},
        ])
        get.assert_called_once_with(
            api.GEOCODING_URL, {"name": "rec", "count": 3, "language": "pt", "format": "json"})

    def test_busca_sem_resultados(self):
        with mock.patch.object(api, "_get", return_value={}):
            self.assertEqual(api.buscar_cidades("zzz"), [])

    def test_previsao_pede_o_que_o_modelo_usa(self):
        with mock.patch.object(api, "_get", return_value={"ok": True}) as get:
            self.assertTrue(api.previsao(-8.05, -34.88)["ok"])
        url, params = get.call_args_list[0].args
        self.assertEqual(url, api.FORECAST_URL)
        self.assertEqual((params["latitude"], params["longitude"]), (-8.05, -34.88))
        self.assertEqual((params["forecast_days"], params["timezone"]), (7, "auto"))
        self.assertEqual(params["minutely_15"], "precipitation")
        for campo in ("temperature_2m", "apparent_temperature", "is_day", "wind_speed_10m"):
            self.assertIn(campo, params["current"].split(","))
        for campo in ("wind_direction_10m", "wind_gusts_10m", "uv_index",
                      "dew_point_2m", "visibility"):
            self.assertIn(campo, params["current"].split(","))
        for campo in ("uv_index_max", "sunrise", "sunset"):
            self.assertIn(campo, params["daily"].split(","))


class TestQualidadeDoAr(unittest.TestCase):
    HORAS = {"time": [], "pm2_5": [], "pm10": []}

    def setUp(self):
        api._ar.clear()
        self.addCleanup(api._ar.clear)
        self.agora = 1000.0
        self.get = mock.Mock(return_value={"hourly": self.HORAS})
        for alvo, novo in (("_get", self.get), ("time", mock.Mock(time=lambda: self.agora))):
            p = mock.patch.object(api, alvo, novo)
            p.start()
            self.addCleanup(p.stop)

    def test_pede_as_particulas(self):
        self.assertEqual(api.qualidade_do_ar(-8.05, -34.88), self.HORAS)
        url, params = self.get.call_args.args
        self.assertEqual(url, api.AR_URL)
        self.assertEqual(params, {"latitude": -8.05, "longitude": -34.88, "hourly": "pm2_5,pm10",
                                  "past_days": 1, "forecast_days": 1, "timezone": "auto"})

    def test_guarda_por_uma_hora_por_cidade(self):
        api.qualidade_do_ar(1.0, 2.0)
        self.agora += api.AR_VALIDADE_S - 1
        self.assertEqual(api.qualidade_do_ar(1.0, 2.0), self.HORAS)
        self.assertEqual(self.get.call_count, 1)
        api.qualidade_do_ar(3.0, 4.0)  # outra cidade
        self.agora += 1
        api.qualidade_do_ar(1.0, 2.0)
        self.assertEqual(self.get.call_count, 3)

    def test_falha_nao_e_guardada(self):
        for falha in (urllib.error.URLError("fora"), TimeoutError(), ValueError("html"), {}):
            self.get.side_effect = [falha, {"hourly": self.HORAS}]
            api._ar.clear()
            self.assertIsNone(api.qualidade_do_ar(1.0, 2.0))
            self.assertEqual(api.qualidade_do_ar(1.0, 2.0), self.HORAS)

if __name__ == "__main__":
    unittest.main()
