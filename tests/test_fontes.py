import unittest
from datetime import date, datetime, timezone
from unittest import mock

import isolamento  # noqa: F401
from clima import fontes, observacao

AVISO = {
    "id_aviso": "1", "descricao": "Tempestade", "severidade": "Perigo Potencial",
    "inicio": "2026-11-10 00:01", "fim": "2026-11-12 23:59", "encerrado": "False",
    "geocodes": "4300646,4314100",
    "riscos": "['Ventos de 60 km/h.', 'Queda de granizo.']",
    "instrucoes": "['Evite abrigar-se debaixo de \\u00e1rvores.']",
    "poligono": '{"type":"Polygon","coordinates":[[[-54,-28],[-52,-28],[-52,-27],[-54,-27],[-54,-28]]]}',
}
CIDADE = {"nome": "Ametista do Sul", "regiao": "Rio Grande do Sul, Brasil",
          "lat": -27.36, "lon": -53.03}


# respostas reais de /estacao/proxima/{ibge} em 28/12/2026, sem os campos que o app não lê
ESTACAO_SP = {
    "estacao": {"CODIGO": "A771", "DISTANCIA_EM_KM": "9", "GEOCODE": "3550308"},
    "dados": {"DC_NOME": "SÃO PAULO - INTERLAGOS", "CD_ESTACAO": "A771",
              "VL_LATITUDE": "-23.72444443", "VL_LONGITUDE": "-46.67749999",
              "DT_MEDICAO": "2026-12-28", "HR_MEDICAO": "1200",
              "TEM_INS": "25.1", "UMD_INS": "82", "CHUVA": "0"},
}
INSTANTE = datetime(2026, 12, 28, 12, tzinfo=timezone.utc).timestamp()


class TestEstacao(unittest.TestCase):
    def setUp(self):
        fontes._estacoes.clear()

    def test_parse(self):
        e = fontes.parse_estacao(ESTACAO_SP)
        self.assertEqual((e["estacao"], e["temp"], e["umidade"], e["chuva_mm"]),
                         ("A771", 25.1, 82.0, 0.0))
        self.assertEqual(e["instante"], INSTANTE)  # a hora da medição é UTC

    def test_sensor_sem_dado(self):
        def com(**campos):
            return fontes.parse_estacao({"dados": {**ESTACAO_SP["dados"], **campos}})

        self.assertIsNone(com(TEM_INS=None))  # caso real: a B860 só mede chuva
        self.assertIsNone(com(HR_MEDICAO=None))
        self.assertIsNone(com(UMD_INS=None)["umidade"])
        self.assertIsNone(fontes.parse_estacao({"error": "Nenhuma estação próxima encontrada"}))

    def test_descarta_valores_impossiveis(self):
        def com(**campos):
            return fontes.parse_estacao({"dados": {**ESTACAO_SP["dados"], **campos}})

        for umidade in ("NaN", "inf", "-1", "101"):
            self.assertIsNone(com(UMD_INS=umidade)["umidade"], umidade)
        for umidade in ("0", "100"):
            self.assertEqual(com(UMD_INS=umidade)["umidade"], float(umidade))
        for chuva in ("NaN", "inf", "-0.2"):
            self.assertIsNone(com(CHUVA=chuva)["chuva_mm"], chuva)
        self.assertIsNone(com(TEM_INS="NaN"))
        self.assertIsNone(com(VL_LATITUDE="NaN"))

    def test_umidade_nan_nao_derruba_o_consenso(self):
        obs = fontes.parse_estacao({"dados": {**ESTACAO_SP["dados"], "UMD_INS": "NaN"}})
        atual = {"temperature_2m": 24.0, "apparent_temperature": 25.0,
                 "relative_humidity_2m": 80, "weather_code": 3}
        r = observacao.consenso(atual, {}, estacao={**obs, "km": 9})
        self.assertEqual((r["temperature_2m"], r["relative_humidity_2m"]), (25.1, 80))

    def test_idade_aceita(self):
        obs = {"instante": INSTANTE}
        for idade, vale in ((-601, False), (-600, True), (0, True), (7200, True), (7201, False)):
            self.assertIs(fontes.estacao_recente(obs, INSTANTE + idade), vale, idade)
        self.assertFalse(fontes.estacao_recente(None, INSTANTE))

    def test_cache_e_validade(self):
        with mock.patch.object(fontes, "obter_json", return_value=ESTACAO_SP) as rede, \
                mock.patch.object(fontes.time, "time", return_value=INSTANTE + 3600) as relogio:
            self.assertEqual(fontes.estacao_inmet({"ibge": 3550308})["temp"], 25.1)
            fontes.estacao_inmet({"ibge": 3550308})
            self.assertEqual(rede.call_count, 1)
            relogio.return_value = INSTANTE + 2 * 3600 + 1  # mesma medição, agora velha
            self.assertIsNone(fontes.estacao_inmet({"ibge": 3550308}))

    def test_falha_de_rede_e_silenciosa_e_fica_em_cache(self):
        with mock.patch.object(fontes, "obter_json", side_effect=OSError) as rede:
            self.assertIsNone(fontes.estacao_inmet({"ibge": 1}))
            self.assertIsNone(fontes.estacao_inmet({"ibge": 1}))
            self.assertEqual(rede.call_count, 1)

    def test_sem_codigo_ibge_nao_vai_a_rede(self):
        with mock.patch.object(fontes, "municipios_em_cache", return_value=None), \
                mock.patch.object(fontes, "obter_json") as rede:
            self.assertIsNone(fontes.estacao_inmet(CIDADE))
            rede.assert_not_called()


class TestFontes(unittest.TestCase):
    def test_localizacao(self):
        self.assertTrue(fontes.no_brasil(CIDADE))
        self.assertFalse(fontes.no_brasil({"nome": "Lisboa", "regiao": "Lisboa, Portugal"}))
        self.assertFalse(fontes.no_brasil({**CIDADE, "pais": "PT"}))
        self.assertEqual(fontes.uf_da_cidade(CIDADE), "RS")
        self.assertEqual(fontes.uf_da_cidade({"regiao": "São Paulo, Brasil"}), "SP")

    def test_municipio_por_nome_e_uf(self):
        lista = [{"id": 1, "nome": "Bom Jesus", "uf": "PB"},
                 {"id": 2, "nome": "Bom Jesus", "uf": "RS"},
                 {"id": 3, "nome": "São Paulo", "uf": "SP"}]
        rs = {"nome": "Bom Jesus", "regiao": "Rio Grande do Sul, Brasil"}
        self.assertEqual(fontes.escolher_municipio(lista, rs), 2)
        sp = {"nome": "Sao Paulo", "regiao": "São Paulo, Brasil"}
        self.assertEqual(fontes.escolher_municipio(lista, sp), 3)

    def test_avisos_por_codigo_ibge(self):
        r = fontes.avisos_da_cidade([AVISO, AVISO], CIDADE, 4300646)  # duplicado
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["titulo"], "Tempestade")
        self.assertEqual(r[0]["fim"], "12/11 23:59")
        self.assertEqual(r[0]["riscos"][1], "Queda de granizo.")
        self.assertEqual(fontes.avisos_da_cidade([AVISO], CIDADE, 9999999), [])

    def test_avisos_por_poligono_e_encerrados(self):
        self.assertEqual(len(fontes.avisos_da_cidade([AVISO], CIDADE, None)), 1)
        longe = {**CIDADE, "lat": -10.0, "lon": -40.0}
        self.assertEqual(fontes.avisos_da_cidade([AVISO], longe, None), [])
        self.assertEqual(
            fontes.avisos_da_cidade([{**AVISO, "encerrado": "True"}], CIDADE, 4300646), []
        )

    def test_ordena_por_severidade(self):
        grave = {**AVISO, "id_aviso": "2", "severidade": "Grande Perigo"}
        r = fontes.avisos_da_cidade([AVISO, grave], CIDADE, 4300646)
        self.assertEqual([a["severidade"] for a in r], ["Grande Perigo", "Perigo Potencial"])

    def test_previsao_inmet_com_e_sem_periodos(self):
        dados = {"4300646": {
            "10/11/2026": {"tarde": {"temp_max": "27", "temp_min": "14", "resumo": "Sol",
                                     "umidade_min": "30", "umidade_max": "90",
                                     "dir_vento": "NE", "int_vento": "Fracos",
                                     "nascer": "05h37", "ocaso": "18h50"}},
            "12/11/2026": {"temp_max": "25", "temp_min": "16", "resumo": "Nublado"},
        }}
        r = fontes.parse_previsao_inmet(dados, 4300646)
        self.assertEqual([(d["data"], d["max"], d["min"]) for d in r],
                         [(date(2026, 11, 10), 27, 14), (date(2026, 11, 12), 25, 16)])
        self.assertEqual(r[0]["vento"], "NE, fracos")

    def test_cptec(self):
        achados = [{"id": 5, "nome": "Ametista", "estado": "PR"},
                   {"id": 446, "nome": "Ametista do Sul", "estado": "RS"}]
        self.assertEqual(fontes.escolher_cptec(achados, CIDADE), 446)
        r = fontes.parse_previsao_cptec({"clima": [
            {"data": "2026-11-10", "min": 14, "max": 27, "condicao_desc": "Sol", "indice_uv": 11}]})
        self.assertEqual(r[0]["uv"], 11)


if __name__ == "__main__":
    unittest.main()
