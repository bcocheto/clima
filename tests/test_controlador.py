import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import isolamento  # noqa: F401
from clima import controlador
from clima.store import Store, chave

SP = {"nome": "São Paulo", "regiao": "São Paulo, Brasil", "lat": -23.55, "lon": -46.64}
LISBOA = {"nome": "Lisboa", "regiao": "Portugal", "lat": 38.72, "lon": -9.14}
AVISO = {"id": 7, "titulo": "Chuvas Intensas", "severidade": "Perigo", "fim": "30/12 10:00"}


def previsao(mm=0.0):
    return {
        "current": {"time": "2026-12-29T12:00"},
        "minutely_15": {"time": ["2026-12-29T12:45"], "precipitation": [mm]},
    }


class Base(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        store = Store(Path(pasta.name) / "cidades.json")
        store.cidades = [dict(SP), dict(LISBOA)]
        self.valores = {"alertas": True, "antecedencia_min": 120, "fontes_br": True,
                        "intervalo_min": 10}
        cfg = mock.Mock()
        cfg.get.side_effect = self.valores.__getitem__
        cfg.texto_janela.return_value = "2 horas"
        self.trocar("cfg", cfg)
        # threads rodam na hora, na própria thread do teste
        self.trocar("main_thread", lambda fn, *a: fn(*a))
        self.trocar("threading.Thread", lambda target, daemon: mock.Mock(start=target))
        self.notificar = mock.Mock()
        self.c = controlador.Controlador(self.notificar, store)
        self.sp, self.lisboa = store.cidades
        self.sinais = []
        self.c.connect("previsao", lambda _c, cid, d: self.sinais.append(("previsao", cid, d)))
        self.c.connect("oficiais", lambda _c, cid: self.sinais.append(("oficiais", cid)))

    def trocar(self, alvo, novo):
        p = mock.patch(f"clima.controlador.{alvo}", novo)
        p.start()
        self.addCleanup(p.stop)


class TestTimer(Base):
    def test_rearmar_troca_o_timer_pelo_novo_intervalo(self):
        glib = mock.Mock()
        glib.timeout_add_seconds.side_effect = [11, 12]
        self.trocar("GLib", glib)
        self.c._armar_timer()
        glib.source_remove.assert_not_called()
        self.valores["intervalo_min"] = 30
        self.c._armar_timer()
        glib.source_remove.assert_called_once_with(11)
        self.assertEqual([c.args for c in glib.timeout_add_seconds.call_args_list],
                         [(600, self.c._tick), (1800, self.c._tick)])

    def test_tick_busca_e_continua(self):
        self.c.buscar_todas = mock.Mock()
        self.assertIs(self.c._tick(), True)
        self.c.buscar_todas.assert_called_once_with()


class TestPrevisao(Base):
    def setUp(self):
        super().setUp()
        self.c.buscar_oficiais = mock.Mock()

    def test_receber_guarda_sinaliza_e_notifica_uma_vez(self):
        d = previsao(2.0)
        self.c.cidade = self.sp
        self.c._ao_receber(self.sp, d)
        self.c._ao_receber(self.sp, d)
        self.assertIs(self.c.dados[chave(self.sp)], d)
        self.assertEqual(self.sinais, [("previsao", self.sp, d)] * 2)
        self.assertIs(self.sinais[0][1], self.sp)
        self.notificar.assert_called_once()
        self.assertEqual(self.notificar.call_args.args[0], f"chuva-{chave(self.sp)}")
        self.c.buscar_oficiais.assert_called_with(self.sp, previsoes=True)

    def test_previsoes_oficiais_so_para_a_cidade_na_tela(self):
        self.c._ao_receber(self.sp, previsao())
        self.c.buscar_oficiais.assert_called_once_with(self.sp, previsoes=False)

    def test_volta_a_notificar_depois_que_a_chuva_passa(self):
        for mm in (2.0, 0.0, 2.0):
            self.c._ao_receber(self.sp, previsao(mm))
        self.assertEqual(self.notificar.call_count, 2)

    def test_cidade_removida_durante_a_busca(self):
        self.c.store.remover(self.sp)
        self.c._ao_receber(self.sp, previsao(2.0))
        self.assertEqual((self.c.dados, self.sinais), ({}, []))
        self.notificar.assert_not_called()

    def test_busca_da_tela_guarda_sem_notificar(self):
        d, ok, erro = previsao(2.0), mock.Mock(), mock.Mock()
        self.trocar("em_thread", lambda trabalho, ok, erro: ok(trabalho()))
        self.trocar("observacao.previsao_refinada", mock.Mock(return_value=d))
        self.c.buscar(self.sp, ok, erro)
        ok.assert_called_once_with(d)
        self.assertIs(self.c.dados[chave(self.sp)], d)
        self.notificar.assert_not_called()
        self.assertEqual(self.sinais, [])

    def test_falha_de_uma_cidade_nao_impede_as_outras(self):
        d = previsao()
        refinada = mock.Mock(side_effect=[OSError("sem rede"), d])
        self.trocar("observacao.previsao_refinada", refinada)
        self.c.buscar_todas()
        self.assertEqual(self.c.dados, {chave(self.lisboa): d})
        # só cidade no Brasil consulta a estação do INMET
        self.assertEqual([c.args[2] for c in refinada.call_args_list], [self.sp, None])


class TestOficiais(Base):
    def test_avisos_base_silenciosa_depois_so_os_novos(self):
        self.c._ao_receber_oficiais(self.sp, {"avisos": False})  # falha não vira base
        self.c._ao_receber_oficiais(self.sp, {"avisos": []})
        self.notificar.assert_not_called()
        self.c._ao_receber_oficiais(self.sp, {"avisos": [AVISO]})
        self.c._ao_receber_oficiais(self.sp, {"avisos": [AVISO]})
        self.notificar.assert_called_once()
        self.assertEqual(self.notificar.call_args.args[0], f"aviso-{chave(self.sp)}-7")

    def test_codigos_sao_gravados_na_cidade(self):
        self.c._ao_receber_oficiais(self.sp, {"ibge": "3550308", "cptec_id": 244})
        salva = Store(self.c.store.caminho).cidades[0]
        self.assertEqual((salva["ibge"], salva["cptec"]), ("3550308", 244))

    def test_resposta_so_de_avisos_preserva_previsoes(self):
        self.c._ao_receber_oficiais(self.sp, {"avisos": [], "inmet": [1], "cptec": [2]})
        self.c._ao_receber_oficiais(self.sp, {"avisos": [AVISO]})
        self.assertEqual(self.c.oficiais[chave(self.sp)],
                         {"avisos": [AVISO], "inmet": [1], "cptec": [2]})

    def test_previsoes_no_maximo_a_cada_meia_hora(self):
        baixar = self.c._baixar_oficiais = mock.Mock(return_value={})
        self.c.buscar_oficiais(self.sp)
        self.c.buscar_oficiais(self.sp)
        self.c.buscar_oficiais(self.sp, forcar=True)
        self.assertEqual([c.args[1] for c in baixar.call_args_list], [True, False, True])

    def test_fora_do_brasil_ou_desligado_nao_busca(self):
        baixar = self.c._baixar_oficiais = mock.Mock(return_value={})
        self.c.buscar_oficiais(self.lisboa)
        self.valores["fontes_br"] = False
        self.c.buscar_oficiais(self.sp)
        baixar.assert_not_called()

    def test_lista_de_avisos_e_compartilhada(self):
        baixar = mock.Mock(return_value=[AVISO])
        self.trocar("fontes.baixar_avisos", baixar)
        self.assertEqual(self.c._avisos_todos(), [AVISO])
        self.assertEqual(self.c._avisos_todos(), [AVISO])
        baixar.assert_called_once_with()


class TestSemInterface(unittest.TestCase):
    def test_controlador_nao_importa_gtk(self):
        codigo = ("import sys, clima.controlador; "
                  "sys.exit(any(f'gi.repository.{m}' in sys.modules for m in ('Gtk', 'Adw')))")
        raiz = Path(__file__).resolve().parent.parent
        self.assertEqual(subprocess.run([sys.executable, "-c", codigo], cwd=raiz).returncode, 0)


if __name__ == "__main__":
    unittest.main()
