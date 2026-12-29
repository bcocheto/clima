import unittest
from datetime import date

import isolamento  # noqa: F401
from clima import painel_oficiais as p

DIA = date(2026, 12, 29)


class TestCelula(unittest.TestCase):
    def test_estados_da_fonte(self):
        dica = str
        self.assertEqual(p.celula(p.por_data(None), DIA, dica), ("…", "Consultando…"))
        for vazio in ([], False):
            self.assertEqual(p.celula(p.por_data(vazio), DIA, dica)[0], "—")

    def test_dia_ausente_ou_incompleto(self):
        sem_max = [{"data": DIA, "max": None, "min": 20}]
        self.assertEqual(p.celula(p.por_data(sem_max), DIA, str)[0], "—")
        self.assertEqual(p.celula(p.por_data(sem_max), date(2026, 1, 1), str)[0], "—")

    def test_valor_e_dica(self):
        x = {"data": DIA, "max": 30, "min": 20, "resumo": "Sol", "uv": 11}
        texto, dica = p.celula(p.por_data([x]), DIA, p.dica_cptec)
        self.assertRegex(texto, r"^\d+° / \d+°$")
        self.assertEqual(dica, "Sol\nÍndice UV: 11")

    def test_dica_inmet_sem_umidade(self):
        x = {"resumo": "Sol", "umidade": (None, None), "vento": "N fraco"}
        self.assertEqual(p.dica_inmet(x), "Sol\nVento: N fraco")
        x["umidade"] = (40, 90)
        self.assertEqual(p.dica_inmet(x), "Sol\nUmidade: 40–90%\nVento: N fraco")


class TestRodape(unittest.TestCase):
    def test_sol_so_com_os_dois_horarios(self):
        self.assertIn("nasce 05:20, põe 18:55",
                      p.texto_rodape([{"nascer": "05:20", "ocaso": "18:55"}]))
        for inmet in (None, False, [], [{"nascer": "05:20"}]):
            self.assertNotIn("Sol:", p.texto_rodape(inmet))


class TestParadas(unittest.TestCase):
    def test_linha_toda_vazia_tem_uma_parada_so(self):
        self.assertTrue(p.parada_unica(["—"] * 4))
        self.assertTrue(p.parada_unica(["…"] * 4))

    def test_linha_com_algum_dado_mantem_todas(self):
        self.assertFalse(p.parada_unica(["30° / 20°", "—", "—", "—"]))
        self.assertFalse(p.parada_unica(["30° / 20°"] * 4))  # iguais, mas com o que dizer


if __name__ == "__main__":
    unittest.main()
