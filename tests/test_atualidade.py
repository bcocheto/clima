import copy
import io
import json
import unittest
import urllib.error
from datetime import datetime

import isolamento  # noqa: F401
from clima import atualidade as a
from clima import modelo

T0 = datetime(2026, 12, 29, 14, 5).timestamp()  # hora do computador; a cidade pode ter outro fuso
HORA = 3600


def previsao(hora="2026-12-29T14:00", dias=3):
    datas = [f"2026-12-{29 + i}" for i in range(dias)]
    horas = [f"{d}T{h:02d}:00" for d in datas for h in range(24)]
    return {
        "current": {"time": hora, "temperature_2m": 20.0, "campo_futuro": 1},
        "hourly": {"time": horas, "temperature_2m": [20.0] * len(horas),
                   "precipitation_probability": [0] * len(horas), "weather_code": [0] * len(horas)},
        "daily": {"time": datas, "weather_code": [0] * dias, "temperature_2m_max": [30, 31, 32][:dias],
                  "temperature_2m_min": [10] * dias, "precipitation_probability_max": [0] * dias,
                  "campo_futuro": [1, 2, 3][:dias]},
        "minutely_15": {"time": ["2026-12-29T14:15", "2026-12-29T15:00"],
                        "precipitation": [1.0, 0.0]},
        "ajuste": {"chovendo": False, "fontes": ["METAR"]},
    }


class TestLer(unittest.TestCase):
    def test_recente_passa_sem_mudanca(self):
        d = previsao()
        p = a.ler(d, T0, T0 + 600)
        self.assertIs(p.dados, d)
        self.assertFalse(p.antiga)
        self.assertFalse(a.ler(d, T0 + 600, T0).antiga)  # relógio atrasado depois da coleta

    def test_limite_do_agora(self):
        self.assertFalse(a.ler(previsao(), T0, T0 + a.IDADE_MAX_AGORA_S).antiga)
        self.assertTrue(a.ler(previsao(), T0, T0 + a.IDADE_MAX_AGORA_S + 1).antiga)

    def test_relogio_anda_e_a_chuva_passada_some(self):
        d = previsao()
        self.assertEqual(modelo.chuva_em_minutos(a.ler(d, T0, T0).dados), None)  # consenso: não
        p = a.ler(d, T0, T0 + 1800)
        self.assertEqual(p.dados["current"]["time"], "2026-12-29T14:30")
        self.assertIsNone(modelo.chuva_em_minutos(p.dados))
        self.assertEqual(modelo.horas_seguintes(p.dados)[0][0], "14:00")

    def chuva_apos(self, chovendo, minutos):
        """O modelo põe chuva em todos os passos; o consenso da coleta disse `chovendo`."""
        d = previsao()
        d["minutely_15"] = {"time": [f"2026-12-29T{h}:{m:02d}" for h in (14, 15, 16)
                                     for m in (0, 15, 30, 45)], "precipitation": [1.0] * 12}
        d["ajuste"] = {"chovendo": chovendo, "fontes": ["METAR"]}
        p = a.ler(d, T0, T0 + minutos * 60)
        return modelo.chuva_em_minutos(p.dados), p.dados["ajuste"].get("chovendo")

    def test_consenso_vale_enquanto_a_previsao_vale_como_agora(self):
        for minutos in (20, 50, 60):
            with self.subTest(minutos=minutos):
                seco, chovendo = self.chuva_apos(False, minutos)
                self.assertNotEqual(seco, 0)
                self.assertIs(chovendo, False)
                self.assertEqual(self.chuva_apos(True, minutos), (0, True))

    def test_sem_consenso_valido_nao_afirma_que_chove_agora(self):
        for chovendo in (False, True):
            with self.subTest(chovendo=chovendo):
                minutos, consenso = self.chuva_apos(chovendo, 61)
                self.assertNotEqual(minutos, 0)
                self.assertIsNone(consenso)

    def test_dias_que_passaram_saem_de_todas_as_colunas(self):
        d = previsao()
        original = copy.deepcopy(d)
        p = a.ler(d, T0, T0 + 24 * HORA)
        self.assertEqual(modelo.dias(p.dados)[0]["max"], 31)
        self.assertEqual(p.dados["daily"]["campo_futuro"], [2, 3])
        self.assertEqual(p.dados["current"]["campo_futuro"], 1)
        self.assertEqual(modelo.horas_seguintes(p.dados)[0][0], "14:00")
        self.assertEqual(d, original)

    def test_sem_previsao_para_hoje(self):
        self.assertIsNone(a.ler(previsao(), T0, T0 + 3 * 24 * HORA))
        self.assertIsNone(a.ler(previsao(dias=1), T0, T0 + 9 * HORA + 600))  # só resta uma hora


class TestTextos(unittest.TestCase):
    def test_quando(self):
        for horas, texto in ((1, "às 14:05"), (12, "ontem às 14:05"), (40, "em 29/12 às 14:05")):
            self.assertEqual(a.texto_quando(T0, T0 + horas * HORA), texto)

    def test_falha(self):
        http = urllib.error.HTTPError("u", 502, "x", {}, io.BytesIO())
        self.addCleanup(http.close)
        self.assertEqual(a.texto_falha(http), "Serviço de previsão indisponível")
        for erro in (urllib.error.URLError("x"), TimeoutError(), ConnectionResetError()):
            self.assertEqual(a.texto_falha(erro), "Sem conexão")
        self.assertIn("inesperada", a.texto_falha(json.JSONDecodeError("x", "", 0)))


if __name__ == "__main__":
    unittest.main()
