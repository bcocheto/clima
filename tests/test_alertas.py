import unittest

import isolamento  # noqa: F401
from clima import alertas


def previsao(chuva_mm, atraso_min=45):
    """Previsão às 12:00 com `chuva_mm` no passo que termina em `atraso_min` minutos."""
    return {
        "current": {"time": "2026-12-29T12:00"},
        "minutely_15": {"time": [f"2026-12-29T12:{atraso_min}"], "precipitation": [chuva_mm]},
    }


class TestTextoChuva(unittest.TestCase):
    def test_textos(self):
        for janela, texto in (
            ("30 minutos", "nos próximos 30 minutos"),
            ("1 hora", "na próxima hora"),
            ("2 horas", "nas próximas 2 horas"),
        ):
            self.assertEqual(alertas.texto_chuva(None, janela), f"Sem chuva prevista {texto}")
        self.assertEqual(alertas.texto_chuva(0, "2 horas"), "Chovendo agora")
        self.assertEqual(
            alertas.texto_chuva(30, "2 horas"), "Chuva prevista em cerca de 30 min"
        )


class TestDecidirChuva(unittest.TestCase):
    def test_avisa_uma_vez_por_episodio(self):
        com, sem = previsao(2.0), previsao(0.0)
        self.assertEqual(alertas.decidir_chuva(com, False, True, 120), (30, True))
        self.assertEqual(alertas.decidir_chuva(com, True, True, 120), (None, True))
        self.assertEqual(alertas.decidir_chuva(sem, True, True, 120), (None, False))

    def test_chovendo_agora_notifica_com_zero(self):
        self.assertEqual(
            alertas.decidir_chuva(previsao(2.0, 15), False, True, 120), (0, True)
        )

    def test_respeita_a_antecedencia(self):
        self.assertEqual(alertas.decidir_chuva(previsao(2.0), False, True, 30), (None, False))

    def test_desligado_nao_mexe_no_estado(self):
        for d in (previsao(2.0), previsao(0.0)):
            self.assertEqual(alertas.decidir_chuva(d, True, False, 120), (None, True))
            self.assertEqual(alertas.decidir_chuva(d, False, False, 120), (None, False))


class TestDecidirAvisos(unittest.TestCase):
    A, B = {"id": 1}, {"id": 2}

    def test_primeira_consulta_e_silenciosa(self):
        self.assertEqual(alertas.decidir_avisos([self.A], None, True), ([], {1}))

    def test_so_os_novos(self):
        self.assertEqual(
            alertas.decidir_avisos([self.A, self.B], {1}, True), ([self.B], {1, 2})
        )

    def test_base_vazia_notifica(self):
        self.assertEqual(alertas.decidir_avisos([self.A], set(), True), ([self.A], {1}))

    def test_desligado_registra_sem_notificar(self):
        self.assertEqual(alertas.decidir_avisos([self.B], {1}, False), ([], {1, 2}))


if __name__ == "__main__":
    unittest.main()
