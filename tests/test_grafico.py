"""Geometria, dica e desenho do gráfico sem criar o widget (dispensa display)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import isolamento  # noqa: F401
from clima import grafico
from clima.config import Config
from clima.grafico import BASE, PX, TOPO, Grafico
from gi.repository import Gdk, Gtk

LARGURA, ALTURA = 2 * PX + 300, 170


def falso(temps, probs=None):
    probs = probs or [0] * len(temps)
    g = mock.Mock(hover=None)
    g.horas = [(f"{h:02d}:00", t, p, 0) for h, (t, p) in enumerate(zip(temps, probs))]
    g.get_width.return_value = LARGURA
    g.get_height.return_value = ALTURA
    g._x = lambda i: Grafico._x(g, i)
    g._y = lambda t: Grafico._y(g, t)
    return g


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Config(Path(tmp.name) / "config.json")
        p = mock.patch.object(grafico, "cfg", self.cfg)
        p.start()
        self.addCleanup(p.stop)


class TestGeometria(Base):
    def test_indice_arredonda_e_prende_nas_bordas(self):
        g = falso([1, 2, 3, 4])  # passo de 100 px
        for x, i in ((-50, 0), (PX, 0), (PX + 49, 0), (PX + 51, 1), (PX + 300, 3), (9999, 3)):
            self.assertEqual(Grafico._indice(g, x), i, x)

    def test_indice_sem_pontos_suficientes(self):
        for temps in ([], [1]):
            self.assertIsNone(Grafico._indice(falso(temps), 10))

    def test_x_e_y(self):
        g = falso([10, 20, 30])
        self.assertEqual([g._x(i) for i in range(3)], [PX, PX + 150, LARGURA - PX])
        self.assertEqual(g._y(30), TOPO)
        self.assertEqual(g._y(10), ALTURA - BASE)

    def test_temperatura_constante_nao_divide_por_zero(self):
        self.assertEqual(falso([20, 20])._y(20), ALTURA - BASE)

    def test_medida(self):
        self.assertEqual(Grafico.do_measure(Grafico, Gtk.Orientation.VERTICAL, -1),
                         (170, 170, -1, -1))
        self.assertEqual(Grafico.do_measure(Grafico, Gtk.Orientation.HORIZONTAL, -1)[:2], (240, 240))


class TestInteracao(Base):
    def test_set_horas_limpa_o_destaque(self):
        g = falso([1, 2])
        g.hover = 1
        Grafico.set_horas(g, [])
        self.assertEqual((g.horas, g.hover), ([], None))
        g.queue_draw.assert_called_once_with()

    def test_mover_so_redesenha_quando_muda_de_coluna(self):
        g = falso([1, 2])
        g._indice.return_value = 1
        Grafico._ao_mover(g, None, 5, 0)
        Grafico._ao_mover(g, None, 6, 0)
        g.queue_draw.assert_called_once_with()
        g.trigger_tooltip_query.assert_called_once_with()
        Grafico._ao_sair(g, None)
        self.assertIsNone(g.hover)

    def test_sem_destaque_nao_ha_dica(self):
        self.assertFalse(Grafico._dica(falso([1, 2]), None, 0, 0, False, mock.Mock()))

    def test_dica(self):
        self.cfg.set("temperatura", "F")
        g = falso([20] * 24, [40] * 24)
        g.hover = 12
        dica = mock.Mock()
        self.assertTrue(Grafico._dica(g, None, 0, 0, False, dica))
        texto = dica.set_text.call_args.args[0]
        for trecho in ("12:00 — Céu limpo", "68°", "40%"):
            self.assertIn(trecho, texto)


class TestDesenho(Base):
    def desenhar(self, g):
        cor = Gdk.RGBA()
        cor.parse("#336699")
        g.get_color.return_value = cor
        snapshot = mock.Mock()
        with mock.patch.object(grafico, "Adw") as adw:
            adw.StyleManager.get_default.return_value.get_accent_color_rgba.return_value = cor
            Grafico.do_snapshot(g, snapshot)
        return snapshot

    def test_menos_de_dois_pontos_nao_desenha(self):
        self.assertEqual(self.desenhar(falso([1])).method_calls, [])

    def test_barras_so_com_chance_de_chuva_e_rotulos_a_cada_3h(self):
        g = falso([1, 2, 3, 4, 5, 6, 7], [0, 50, 0, 100, 0, 0, 0])
        snapshot = self.desenhar(g)
        self.assertEqual(snapshot.append_color.call_count, 2)
        snapshot.append_stroke.assert_called_once()
        snapshot.append_fill.assert_not_called()
        horas = [c.args[1] for c in g._texto.call_args_list if ":" in c.args[1]]
        self.assertEqual(horas, ["00:00", "03:00", "06:00"])

    def test_destaque_ganha_faixa_ponto_e_rotulo(self):
        g = falso([1, 2, 3, 4])
        g.hover = 2
        snapshot = self.desenhar(g)
        self.assertEqual(snapshot.append_color.call_count, 1)
        snapshot.append_fill.assert_called_once()
        self.assertIn("02:00", [c.args[1] for c in g._texto.call_args_list])


class TestHoraSemTemperatura(TestDesenho):
    def test_geometria_ignora_a_hora_sem_medicao(self):
        g = falso([10, None, 30])
        self.assertEqual((g._y(30), g._y(10)), (TOPO, ALTURA - BASE))

    def test_desenho_pula_o_ponto(self):
        for temps in ([None, 2, 3, 4], [1, None, 3, 4], [None] * 4):
            for hover in (None, temps.index(None)):
                with self.subTest(temps=temps, hover=hover):
                    g = falso(temps)
                    g.hover = hover
                    snapshot = self.desenhar(g)
                    snapshot.append_fill.assert_not_called()  # sem ponto onde não há medição
                    rotulos = [c.args[1] for c in g._texto.call_args_list]
                    self.assertNotIn(None, rotulos)

    def test_dica_e_teclado(self):
        g = falso([None, 20])
        g.hover = 0
        dica = mock.Mock()
        self.assertTrue(Grafico._dica(g, None, 0, 0, False, dica))
        self.assertIn("Temperatura: indisponível", dica.set_text.call_args.args[0])
        with mock.patch.object(grafico, "anunciar") as anunciar:
            self.assertTrue(Grafico._ao_teclar(g, None, Gdk.KEY_Home, None, Gdk.ModifierType(0)))
        self.assertIn("indisponível", anunciar.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
