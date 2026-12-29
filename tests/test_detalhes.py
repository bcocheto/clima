import unittest
import weakref
from types import MethodType
from unittest import mock

import isolamento  # noqa: F401
from clima import blocos, modelo
from clima.blocos import DETALHES
from clima.config import Config


def ar(pm25=8.0, pm10=14.0, horas=48):
    tempos = [f"2026-03-{1 + h // 24:02d}T{h % 24:02d}:00" for h in range(horas)]
    return {"time": tempos, "pm2_5": [pm25] * horas, "pm10": [pm10] * horas}


class TestConversoes(unittest.TestCase):
    def test_ponto_cardeal(self):
        casos = {0: "N", 22.4: "N", 22.5: "NE", 90: "L", 135: "SE", 180: "S",
                 225: "SO", 270: "O", 315: "NO", 337.5: "N", 360: "N"}
        for graus, ponto in casos.items():
            self.assertEqual(modelo.ponto_cardeal(graus), ponto, graus)
        self.assertIsNone(modelo.ponto_cardeal(None))

    def test_faixas_de_uv(self):
        casos = {0: "baixo", 2.4: "baixo", 2.5: "moderado", 5: "moderado", 6: "alto",
                 7.5: "muito alto", 10: "muito alto", 10.5: "extremo", 14: "extremo"}
        for indice, nome in casos.items():
            self.assertEqual(modelo.faixa_uv(indice), nome, indice)

    def test_vento_e_rajadas_na_unidade_escolhida(self):
        cfg = Config("/nao/existe.json")
        d = {"current": {"wind_speed_10m": 36.0, "wind_direction_10m": 45,
                         "wind_gusts_10m": 72.0}}
        for unidade, vento, rajada in (("kmh", "36 km/h NE", "72 km/h"),
                                       ("mph", "22 mph NE", "45 mph"),
                                       ("ms", "10 m/s NE", "20 m/s")):
            cfg.valores["vento"] = unidade
            self.assertEqual(modelo.texto_vento(d, cfg.fmt_vento), vento)
            self.assertEqual(modelo.texto_rajadas(d, cfg.fmt_vento), rajada)

    def test_sol_orvalho_e_visibilidade(self):
        d = {"daily": {"sunrise": ["2026-03-02T06:01"], "sunset": ["2026-03-02T18:59"]},
             "current": {"dew_point_2m": 23.0, "temperature_2m": 22.0}}
        self.assertEqual(modelo.texto_sol(d), "06:01 · 18:59")
        self.assertEqual(modelo.texto_orvalho(d, lambda t: f"{t:.0f}°"), "22°")
        for metros, texto in ((80, "80 m"), (4200, "4,2 km"), (24140, "24 km")):
            self.assertEqual(modelo.texto_visibilidade({"current": {"visibility": metros}}), texto)


class TestSolPolar(unittest.TestCase):
    def sol(self, nascer, por):
        return modelo.texto_sol({"daily": {"sunrise": [nascer], "sunset": [por]}})

    def test_nascer_igual_ao_por_nao_e_horario(self):
        # resposta real da Open-Meteo para Longyearbyen na noite polar
        self.assertEqual(self.sol("2026-12-29T00:00", "2026-12-29T00:00"), "não há hoje")
        self.assertEqual(self.sol("2026-06-29T00:00", "2026-06-30T00:00"), "não há hoje")


class TestQualidadeDoAr(unittest.TestCase):
    def dados(self, **kw):
        return {"current": {"time": "2026-03-02T12:15"}, "ar": ar(**kw)}

    def test_limites_das_faixas(self):
        for pm25, pm10, indice, faixa in (
            (0, 0, 0, "Boa"), (15, 45, 40, "Boa"), (16, 0, 41, "Moderada"),
            (0, 100, 80, "Moderada"), (51, 0, 81, "Ruim"), (0, 210, 168, "Muito ruim"),
            (126, 0, 201, "Péssima"),
        ):
            q = modelo.qualidade_ar(self.dados(pm25=pm25, pm10=pm10))
            self.assertEqual((q["indice"], q["faixa"]), (indice, faixa), (pm25, pm10))

    def test_media_das_24_horas_ate_agora(self):
        d = self.dados()
        # índices 13..36 são as 24 h até 02/03 12:00; o resto não pode entrar na conta
        d["ar"]["pm2_5"] = [500] * 13 + [10] * 12 + [30] * 12 + [500] * 11
        self.assertEqual(modelo.qualidade_ar(d)["pm2_5"], 20)
        self.assertEqual(modelo.texto_particulas(d), "20 · 14")

    def test_serie_encerrada_nao_vale_como_as_ultimas_24_horas(self):
        d = self.dados()  # a série acaba em 02/03 23:00
        for hora, vale in (("03T00:15", True), ("03T05:00", True), ("03T06:00", False),
                           ("04T05:00", False)):
            with self.subTest(hora=hora):
                d["current"]["time"] = f"2026-03-{hora}"
                self.assertIs(modelo.qualidade_ar(d) is not None, vale)

    def test_sem_horas_suficientes_ou_sem_api(self):
        poucas = self.dados()
        poucas["ar"]["pm10"] = [None] * 48
        for d in (poucas, {"current": {"time": "2026-03-02T12:00"}, "ar": None}):
            self.assertEqual(modelo.texto_qualidade_ar(d), "indisponível")
            self.assertEqual(modelo.texto_particulas(d), "indisponível")


class TestCacheAntigo(unittest.TestCase):
    def test_nenhum_bloco_quebra_sem_os_campos_novos(self):
        d = {
            "current": {"time": "2026-03-02T12:00", "temperature_2m": 25.0,
                        "apparent_temperature": 26.0, "relative_humidity_2m": 60,
                        "wind_speed_10m": 10.0},
            "daily": {"time": ["2026-03-02"], "weather_code": [0], "temperature_2m_max": [30.0],
                      "temperature_2m_min": [20.0], "precipitation_probability_max": [10]},
        }
        textos = {titulo: valor(d) for titulo, _dica, valor in DETALHES}
        self.assertEqual(textos["Vento"], "10 km/h")
        for titulo in ("Rajadas", "Índice UV agora", "UV máximo hoje", "Nascer · pôr do sol",
                       "Ponto de orvalho", "Visibilidade", "Qualidade do ar",
                       "MP2,5 · MP10 (µg/m³)"):
            self.assertEqual(textos[titulo], "indisponível", titulo)


class TestIdadeDosDetalhes(unittest.TestCase):
    def test_nome_do_bloco_acompanha_a_medicao(self):
        falso = mock.Mock(_titulo="Índice UV agora", _dica="d", _quando="agora")
        falso._valor.get_label.return_value = "5 moderado"
        falso._nomear = MethodType(blocos.Bloco._nomear, falso)
        with mock.patch.object(blocos, "nomear") as nomear:
            blocos.Bloco.datar(falso, "ontem às 14:05")
            blocos.Bloco.definir(falso, "5 moderado")  # um valor novo não perde a data
            blocos.Bloco.datar(falso, "agora")
        self.assertEqual([c.args[1] for c in nomear.call_args_list], [
            "Índice UV ontem às 14:05: 5 moderado", "Índice UV ontem às 14:05: 5 moderado",
            "Índice UV agora: 5 moderado"])
        self.assertEqual([c.args[0] for c in falso._cabecalho.set_label.call_args_list],
                         ["Índice UV", "Índice UV agora"])

    def test_grade_repassa_a_data(self):
        bloco = mock.Mock()
        falsa = mock.Mock(_blocos=[(bloco, None)])
        with mock.patch.object(blocos, "nomear") as nomear:
            blocos.GradeDetalhes.datar(falsa, "às 14:05")
        nomear.assert_called_once_with(falsa, "Detalhes do tempo às 14:05")
        bloco.datar.assert_called_once_with("às 14:05")


class TestFraco(unittest.TestCase):
    class Dono:
        def __init__(self):
            self.recebido = []

        def ouvir(self, *args):
            self.recebido.append(args)
            return True

    def test_repassa_os_argumentos_ou_os_fixos(self):
        dono = self.Dono()
        self.assertTrue(blocos.fraco(dono.ouvir)("botao", 1))
        blocos.fraco(dono.ouvir, "cidade")("botao")
        self.assertEqual(dono.recebido, [("botao", 1), ("cidade",)])

    def test_nao_segura_o_dono(self):
        dono = self.Dono()
        ref, chamar = weakref.ref(dono), blocos.fraco(dono.ouvir)
        del dono
        self.assertIsNone(ref())
        self.assertIsNone(chamar("botao"))


if __name__ == "__main__":
    unittest.main()
