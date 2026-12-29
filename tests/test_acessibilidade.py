import unittest
from pathlib import Path
from unittest import mock

import isolamento  # noqa: F401
from clima import acessibilidade as a11y
from clima import grafico, radar

GRAUS = "{}°".format


def horas(*chuvas):
    return [(f"{10 + i:02d}:00", 20 + i, p, 2) for i, p in enumerate(chuvas)]


AVISO = {"severidade": "Grande Perigo", "titulo": "Tempestade", "inicio": "29/12 10:00",
         "fim": "30/12 10:00", "riscos": ["Alagamentos."], "instrucoes": []}


class TestTextos(unittest.TestCase):
    def test_cartoes(self):
        self.assertEqual(a11y.frase_bloco("Umidade", "62%"), "Umidade: 62%")
        self.assertEqual(
            a11y.frase_dia("Terça", "31°", "19°", 40),
            "Terça: máxima 31°, mínima 19°, chuva 40%",
        )

    def test_cidade_sem_regiao(self):
        self.assertEqual(a11y.frase_cidade("", "27°", "Nublado"), "Agora: 27°, Nublado")

    def test_cidade_com_previsao_antiga(self):
        self.assertEqual(
            a11y.frase_cidade("RS, Brasil", "27°", "Nublado", "ontem às 14:05"),
            "RS, Brasil. Ontem às 14:05: 27°, Nublado",
        )

    def test_periodos_de_chuva(self):
        self.assertEqual(a11y.periodos_de_chuva(horas(0, 29)), [])
        self.assertEqual(
            a11y.periodos_de_chuva(horas(30, 80, 0, 50)),
            [("10:00", "11:00"), ("13:00", "13:00")],
        )

    def test_resumo_com_chuva(self):
        self.assertEqual(
            a11y.resumo_horas(horas(10, 40, 70, 10, 30), GRAUS),
            "Próximas 5 horas: temperatura entre 20° e 24°. Chance de chuva de 30% ou mais "
            "das 11:00 às 12:00, às 14:00; a maior é 70%, às 12:00.",
        )

    def test_resumo_sem_chuva_e_sem_dados(self):
        self.assertEqual(
            a11y.resumo_horas(horas(0, 20), GRAUS),
            "Próximas 2 horas: temperatura entre 20° e 21°. Pouca chance de chuva, no máximo 20%.",
        )
        self.assertEqual(a11y.resumo_horas([], GRAUS), "Sem dados para as próximas horas.")

    def test_resumo_com_hora_sem_temperatura(self):
        com_buraco = [("10:00", None, 0, 2), ("11:00", 21, 0, 2)]
        self.assertIn("entre 21° e 21°", a11y.resumo_horas(com_buraco, GRAUS))
        self.assertIn("sem dados de temperatura", a11y.resumo_horas(com_buraco[:1], GRAUS))

    def test_meson_instala_todos_os_modulos(self):
        raiz = Path(__file__).resolve().parent.parent
        lista = (raiz / "meson.build").read_text()
        for modulo in (raiz / "clima").glob("*.py"):
            self.assertIn(f"'clima/{modulo.name}'", lista)

    def test_radar(self):
        self.assertEqual(a11y.descricao_radar(), "")
        self.assertEqual(
            a11y.descricao_radar("14:20", False),
            "Sem chuva na cidade agora, segundo as fontes combinadas. "
            "Quadro observado mais recente: 14:20.",
        )
        self.assertTrue(a11y.descricao_radar(None, True).startswith("Chovendo na cidade agora"))
        self.assertEqual(a11y.descricao_radar("14:20", True, "Carregando radar…"), "Carregando radar…")
        self.assertEqual(a11y.frase_quadro("14:20", True), "14:20, previsão")

    def test_avisos_dizem_a_severidade(self):
        self.assertIn("severidade Grande Perigo: Tempestade", a11y.frase_aviso(AVISO))
        self.assertEqual(
            a11y.detalhe_aviso(AVISO),
            "Vigente de 29/12 10:00 até 30/12 10:00. Riscos: Alagamentos.",
        )
        self.assertEqual(
            a11y.resumo_avisos([AVISO]), "1 aviso oficial do INMET: Grande Perigo, Tempestade"
        )

    def test_celula_da_comparacao(self):
        self.assertEqual(
            a11y.frase_fonte("INMET", "Hoje", "30° / 20°"), "INMET, Hoje: máxima 30°, mínima 20°"
        )
        self.assertEqual(a11y.frase_fonte("INMET", "Hoje", "…"), "INMET, Hoje: consultando")
        self.assertEqual(a11y.frase_fonte("INMET", "Hoje", "—"), "INMET, Hoje: sem dados")

    def test_resultados_da_busca(self):
        self.assertEqual(a11y.frase_resultados(0), "Nenhuma cidade encontrada.")
        self.assertEqual(a11y.frase_resultados(1), "1 cidade encontrada.")
        self.assertEqual(a11y.frase_resultados(3), "3 cidades encontradas.")

    def test_nomear_ignora_o_que_nao_veio(self):
        widget = mock.Mock()
        a11y.nomear(widget)
        widget.update_property.assert_not_called()
        a11y.nomear(widget, descricao="d")
        widget.update_property.assert_called_once_with(
            [a11y.Gtk.AccessibleProperty.DESCRIPTION], ["d"]
        )


class TestTeclado(unittest.TestCase):
    """Os manipuladores de tecla, chamados sobre um widget falso (sem display)."""

    def teclar(self, classe, falso, nome, estado=0):
        return classe._ao_teclar(falso, None, getattr(grafico.Gdk, f"KEY_{nome}"), 0, estado)

    def test_grafico_anda_pelas_horas(self):
        falso = mock.Mock(horas=horas(10, 40, 70), hover=None)
        with mock.patch.object(grafico, "anunciar") as anunciar:
            for tecla, esperado in (("Right", 0), ("Right", 1), ("End", 2), ("Right", 2),
                                    ("Left", 1), ("Home", 0), ("Left", 0)):
                with self.subTest(tecla=tecla, esperado=esperado):
                    self.assertTrue(self.teclar(grafico.Grafico, falso, tecla))
                    self.assertEqual(falso.hover, esperado)
        self.assertEqual(
            anunciar.call_args_list[1].args[1],
            "11:00: Parcialmente nublado, 21°, chance de chuva 40%",
        )

    def test_grafico_deixa_passar_o_que_nao_e_dele(self):
        falso = mock.Mock(horas=horas(10, 40), hover=None)
        self.assertFalse(self.teclar(grafico.Grafico, falso, "Tab"))
        ctrl = grafico.Gdk.ModifierType.CONTROL_MASK
        self.assertFalse(self.teclar(grafico.Grafico, falso, "Right", ctrl))
        falso.hover = 1  # Esc tira o destaque; sem destaque, fica para quem vem depois
        self.assertTrue(self.teclar(grafico.Grafico, falso, "Escape"))
        self.assertFalse(self.teclar(grafico.Grafico, falso, "Escape"))

    def test_mapa_do_radar(self):
        falso = mock.Mock(cx=1000, cy=1000)
        passo = radar.PASSO_TECLADO_PX
        for tecla in ("Right", "Right", "Up"):
            self.assertTrue(self.teclar(radar.RadarView, falso, tecla))
        self.assertEqual((falso.cx, falso.cy), (1000 + 2 * passo, 1000 - passo))
        self.teclar(radar.RadarView, falso, "plus")
        self.teclar(radar.RadarView, falso, "minus")
        self.assertEqual(falso.mudar_zoom.call_args_list, [mock.call(1), mock.call(-1)])
        self.teclar(radar.RadarView, falso, "Home")
        falso.centralizar.assert_called_once_with()
        self.assertFalse(self.teclar(radar.RadarView, falso, "Tab"))

    def test_mini_radar_abre_com_enter_e_espaco(self):
        falso = mock.Mock()
        for tecla in ("Return", "KP_Enter", "space"):
            self.assertTrue(self.teclar(radar.MiniRadar, falso, tecla))
        self.assertEqual(falso._ao_clicar.call_count, 3)
        self.assertFalse(self.teclar(radar.MiniRadar, falso, "Tab"))


class JanelaFalsa:
    """Só o que `anunciar` usa de uma janela; `mapear` faz o papel do GTK."""

    def __init__(self, mapeada=False):
        self.mapeada, self.ditos, self.ao_mapear = mapeada, [], None

    def get_root(self):
        return self

    def get_mapped(self):
        return self.mapeada

    def connect(self, _sinal, funcao):
        self.ao_mapear = funcao

    def mapear(self):
        self.mapeada = True
        self.ao_mapear(self)

    def announce(self, texto, _prioridade):
        self.ditos.append(texto)


class TestAnunciar(unittest.TestCase):
    def setUp(self):
        remendo = mock.patch.object(a11y.GLib, "timeout_add")
        self.timeout = remendo.start()
        self.addCleanup(remendo.stop)

    def passar_o_tempo(self):
        _ms, funcao, *args = self.timeout.call_args.args
        self.assertFalse(funcao(*args))  # não se repete

    def filho(self, janela):
        return mock.Mock(get_root=lambda: janela)

    def test_espera_a_janela_aparecer(self):
        janela = JanelaFalsa()
        a11y.anunciar(self.filho(janela), "Carregando")
        self.timeout.assert_not_called()
        janela.mapear()
        self.assertEqual(janela.ditos, [])  # o leitor de tela ainda não a conhece
        self.passar_o_tempo()
        self.assertEqual(janela.ditos, ["Carregando"])
        a11y.anunciar(self.filho(janela), "Pronto")  # daí em diante, na hora
        self.assertEqual(janela.ditos, ["Carregando", "Pronto"])

    def test_na_espera_o_novo_substitui_o_do_mesmo_widget(self):
        janela = JanelaFalsa(mapeada=True)
        previsao, radar_, busca = (self.filho(janela) for _ in range(3))
        a11y.anunciar(previsao, "Carregando previsão")
        a11y.anunciar(radar_, "Carregando radar")
        a11y.anunciar(busca, "Buscando")
        a11y.anunciar(previsao, "Previsão carregada")
        a11y.anunciar(busca, None)  # cancela
        self.passar_o_tempo()
        self.assertCountEqual(janela.ditos, ["Previsão carregada", "Carregando radar"])

    def test_sem_janela_ou_ja_fechada(self):
        a11y.anunciar(self.filho(None), "Nada")
        janela = JanelaFalsa(mapeada=True)
        a11y.anunciar(janela, "Tarde demais")
        janela.mapeada = False
        self.passar_o_tempo()
        self.assertEqual(janela.ditos, [])

    def test_none_depois_de_pronta_nao_fala(self):
        janela = JanelaFalsa(mapeada=True)
        a11y.anunciar(janela, "Um")
        self.passar_o_tempo()
        a11y.anunciar(janela, None)
        self.assertEqual(janela.ditos, ["Um"])


if __name__ == "__main__":
    unittest.main()
