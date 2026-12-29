import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import isolamento  # noqa: F401
from clima import controlador
from clima.cache import Cache
from clima.store import Store, chave

SP = {"nome": "São Paulo", "regiao": "São Paulo, Brasil", "lat": -23.55, "lon": -46.64}
LISBOA = {"nome": "Lisboa", "regiao": "Portugal", "lat": 38.72, "lon": -9.14}
AVISO = {"id": "7", "titulo": "Chuvas Intensas", "severidade": "Perigo", "fim": "30/12 10:00"}


def previsao(mm=0.0):
    return {
        "current": {"time": "2026-12-29T12:00"},
        "daily": {"time": ["2026-12-29", "2026-12-30"]},
        "hourly": {"time": [f"2026-12-29T{h:02d}:00" for h in range(24)]
                   + [f"2026-12-30T{h:02d}:00" for h in range(24)]},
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
        self.glib = mock.Mock()
        self.glib.timeout_add_seconds.side_effect = range(100, 200)
        self.trocar("GLib", self.glib)
        self.notificar = mock.Mock()
        self.store, self.cache = store, Cache(Path(pasta.name) / "cache")
        self.sp, self.lisboa = store.cidades
        self.c = self.novo()
        self.sinais = []
        self.c.connect("previsao", lambda _c, cid, d: self.sinais.append(("previsao", cid, d)))
        self.c.connect("oficiais", lambda _c, cid: self.sinais.append(("oficiais", cid)))
        self.c.connect("falha", lambda _c, cid: self.sinais.append(("falha", cid)))

    def novo(self):
        """Outro controlador com os mesmos arquivos, como depois de reiniciar o app."""
        return controlador.Controlador(self.notificar, self.store, self.cache)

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

    def test_falha_do_ar_nao_apaga_o_valor_que_havia(self):
        ar = {"time": ["2026-12-29T12:00"], "pm2_5": [1.0], "pm10": [2.0]}
        self.c._ao_receber(self.sp, {**previsao(), "ar": ar})
        self.c._ao_receber(self.sp, {**previsao(), "ar": None})
        self.assertEqual(self.c.dados[chave(self.sp)]["ar"], ar)
        self.assertEqual(self.cache.ler_previsao(chave(self.sp))[0]["ar"], ar)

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

    def test_busca_da_tela_segue_o_mesmo_caminho_da_periodica(self):
        d = previsao(2.0)
        self.trocar("observacao.previsao_refinada", mock.Mock(return_value=d))
        self.c.buscar(self.sp)
        self.assertIs(self.c.dados[chave(self.sp)], d)
        self.assertEqual(self.sinais, [("previsao", self.sp, d)])
        self.notificar.assert_called_once()

    def test_cidade_recem_atualizada_nao_e_buscada_de_novo(self):
        refinada = mock.Mock(side_effect=lambda *_: previsao())
        self.trocar("observacao.previsao_refinada", refinada)
        self.c.buscar(self.sp)  # a janela abriu
        self.c.buscar_todas()  # e em seguida o controlador atualiza todas
        self.assertEqual([c.args[0] for c in refinada.call_args_list], [SP["lat"], LISBOA["lat"]])
        self.c.buscar(self.sp, forcar=True)
        self.assertEqual(refinada.call_count, 3)

    def test_relogio_atrasado_nao_trava_as_buscas(self):
        self.c._ao_receber(self.sp, previsao())
        self.c.coletas[chave(self.sp)] = time.time() + 86400
        self.assertTrue(self.c.vencida(self.sp))
        self.assertTrue(self.c._reservar(self.sp, forcar=False))

    def test_cidade_em_curso_nao_e_buscada_em_paralelo(self):
        self.assertTrue(self.c._reservar(self.sp, forcar=False))
        self.assertFalse(self.c._reservar(self.sp, forcar=True))
        self.c._ao_falhar(self.sp, OSError())
        self.assertTrue(self.c._reservar(self.sp, forcar=False))

    def test_preferencia_que_muda_durante_a_busca_refaz_a_busca(self):
        self.c._reservar(self.sp, forcar=False)
        self.valores["fontes_br"] = False
        refinada = mock.Mock(return_value=previsao())
        self.trocar("observacao.previsao_refinada", refinada)
        self.c._ao_receber(self.sp, previsao())
        refinada.assert_called_once_with(SP["lat"], SP["lon"], None)

    def test_falha_e_sinalizada_e_some_quando_a_busca_da_certo(self):
        erro = OSError("sem rede")
        refinada = mock.Mock(side_effect=erro)
        self.trocar("observacao.previsao_refinada", refinada)
        self.c.buscar_todas()
        self.assertEqual(self.sinais, [("falha", self.sp), ("falha", self.lisboa)])
        self.assertEqual(self.c.falhas, {chave(self.sp): erro, chave(self.lisboa): erro})
        refinada.side_effect = lambda *_: previsao()
        self.c.buscar_todas()
        self.assertEqual(self.c.falhas, {})

    def test_falha_de_uma_cidade_nao_impede_as_outras(self):
        d = previsao()
        refinada = mock.Mock(side_effect=[OSError("sem rede"), d])
        self.trocar("observacao.previsao_refinada", refinada)
        self.c.buscar_todas()
        self.assertEqual(self.c.dados, {chave(self.lisboa): d})
        # só cidade no Brasil consulta a estação do INMET
        self.assertEqual([c.args[2] for c in refinada.call_args_list], [self.sp, None])


class TestDisco(Base):
    def setUp(self):
        super().setUp()
        self.c.buscar_oficiais = mock.Mock()

    def test_reinicio_mostra_a_ultima_previsao_sem_notificar(self):
        d = previsao(2.0)
        self.c._ao_receber(self.sp, d)
        self.notificar.reset_mock()
        outro = self.novo()
        self.assertEqual(outro.previsao_de(self.sp).dados, d)
        self.assertIsNone(outro.previsao_de(self.lisboa))
        self.notificar.assert_not_called()

    def test_remover_apaga_tudo_da_cidade(self):
        self.c._ao_receber(self.sp, previsao(2.0))
        self.c._registrar_avisos(chave(self.sp), [AVISO])
        self.c.remover(self.sp)
        self.assertEqual(self.c.dados, {})
        self.assertIsNone(self.cache.ler_previsao(chave(self.sp)))
        self.assertEqual(self.cache.ler_alertas(), ({}, {}))
        self.c._ao_receber(self.sp, previsao())  # resposta atrasada não ressuscita o arquivo
        self.assertIsNone(self.cache.ler_previsao(chave(self.sp)))

    def test_previsao_gravada_que_nao_serve_e_trocada_por_outra(self):
        k, nova = chave(self.sp), previsao()
        self.cache.gravar_previsao(k, {"current": {}}, time.time() - 1800)
        self.trocar("observacao.previsao_refinada", mock.Mock(return_value=nova))
        outro = self.novo()
        outro.buscar_oficiais = mock.Mock()
        self.assertIsNone(outro.previsao_de(self.sp))
        self.assertIs(outro.dados[k], nova)
        self.assertFalse(outro.descartar_do_disco(self.sp))  # a da rede não é descartada

    def test_reinicio_nao_repete_o_alerta_de_chuva(self):
        self.c._ao_receber(self.sp, previsao(2.0))
        outro = self.novo()
        outro.buscar_oficiais = mock.Mock()
        outro._ao_receber(self.sp, previsao(2.0))
        self.notificar.assert_called_once()

    def test_episodio_de_horas_atras_nao_cala_uma_chuva_nova(self):
        self.cache.gravar_alertas({chave(self.sp): time.time() - controlador.EPISODIO_S - 1}, {})
        outro = self.novo()
        outro.buscar_oficiais = mock.Mock()
        outro._ao_receber(self.sp, previsao(2.0))
        self.notificar.assert_called_once()

    def test_reinicio_notifica_so_avisos_que_surgiram_com_o_app_fechado(self):
        self.c._ao_receber_oficiais(self.sp, {"avisos": [AVISO]})  # base silenciosa
        outro = self.novo()
        outro._ao_receber_oficiais(self.sp, {"avisos": [AVISO, {**AVISO, "id": "8"}]})
        self.assertEqual([c.args[0] for c in self.notificar.call_args_list],
                         [f"aviso-{chave(self.sp)}-8"])

    def test_avisos_antigos_saem_do_disco_e_os_ativos_ficam(self):
        k, velho = chave(self.sp), time.time() - controlador.AVISO_ESQUECER_S - 1
        self.cache.gravar_alertas({}, {k: {"1": velho, "7": velho}})
        self.assertEqual(self.novo()._registrar_avisos(k, [AVISO]), [])
        self.assertEqual(self.cache.ler_alertas()[1], {k: {"7": velho}})


class TestEpisodioDeChuva(Base):
    """Cada atualização vem com o próprio relógio: `hora` é o `current.time` da cidade."""
    T0 = 1_000_000.0

    def setUp(self):
        super().setUp()
        self.minuto = 0
        self.trocar("time", mock.Mock(time=lambda: self.T0 + self.minuto * 60))
        self.c.buscar_oficiais = mock.Mock()

    def atualizar(self, minuto, *chuvas):
        """`minuto` desde as 12:00; `chuvas`: fins dos passos com chuva, em minutos desde as 12:00."""
        def hora(m):
            return f"2026-12-29T{12 + m // 60:02d}:{m % 60:02d}"

        self.minuto = minuto
        d = previsao()
        d["current"]["time"] = hora(minuto)
        d["minutely_15"] = {"time": [hora(m) for m in chuvas], "precipitation": [1.0] * len(chuvas)}
        self.c._ao_receber(self.sp, d)

    def reabrir(self):
        self.c = self.novo()
        self.c.buscar_oficiais = mock.Mock()

    def test_chuva_nova_depois_de_reabrir_volta_a_avisar(self):
        self.atualizar(0, 30, 45)
        self.reabrir()
        self.atualizar(60, 105)  # outra chuva, chegando em 30 min
        self.assertEqual(self.notificar.call_count, 2)

    def test_outra_chuva_avisa_mesmo_antes_do_fim_previsto_da_anterior(self):
        self.atualizar(0, 30, 45, 60, 75)  # avisada, com fim previsto às 13:15
        self.reabrir()
        self.atualizar(60, 135)  # 13:00: a próxima só começa às 14:00
        self.assertEqual(self.notificar.call_count, 2)

    def test_previsao_que_oscila_nao_repete_o_aviso(self):
        self.atualizar(0, 30, 45, 60, 75)
        self.atualizar(15, 30)  # encurtou
        self.atualizar(30, 90)  # voltou a se estender até perto do fim já avisado
        self.notificar.assert_called_once()

    def test_mesma_chuva_nao_avisa_de_novo(self):
        casos = {
            "segue chovendo": ((30, 45, 60, 75), (60, 75, 90)),
            "pancada logo em seguida": ((30, 45), (45, 75)),
            "pancadas em sequência na mesma previsão": ((30, 45, 75, 90), (60, 90, 105)),
        }
        for nome, (primeira, (minuto, *depois)) in casos.items():
            with self.subTest(nome):
                self.cache.gravar_alertas({}, {})
                self.notificar.reset_mock()
                self.reabrir()
                self.atualizar(0, *primeira)
                self.reabrir()
                self.atualizar(minuto, *depois)
                self.notificar.assert_called_once()

    def test_fim_muito_no_futuro_e_ignorado(self):
        self.cache.gravar_alertas({chave(self.sp): self.T0 + controlador.EPISODIO_S + 60}, {})
        self.reabrir()
        self.atualizar(0, 30)
        self.notificar.assert_called_once()


class TestNovaTentativa(Base):
    def setUp(self):
        super().setUp()
        self.c.buscar_oficiais = mock.Mock()
        self.rede = mock.Mock(side_effect=OSError("sem rede"))
        self.trocar("observacao.previsao_refinada", self.rede)

    def agendadas(self):
        return [c.args[0] for c in self.glib.timeout_add_seconds.call_args_list]

    def disparar(self):
        self.assertIs(self.glib.timeout_add_seconds.call_args.args[1](), False)

    def test_recuo_crescente_com_um_timer_para_todas(self):
        self.valores["intervalo_min"] = 60
        self.c.buscar_todas()
        self.assertEqual(self.agendadas(), [60])  # duas cidades falharam, um timer
        for _ in range(4):
            self.disparar()
        self.assertEqual(self.agendadas(), [60, 120, 300, 600, 1800])
        self.assertEqual(self.rede.call_count, 10)
        self.disparar()  # acabou o recuo: fica para o intervalo normal
        self.assertEqual(len(self.agendadas()), 5)

    def test_nao_passa_do_intervalo_configurado(self):
        self.valores["intervalo_min"] = 5
        self.c.buscar_todas()
        for _ in range(2):
            self.disparar()
        self.assertEqual(self.agendadas(), [60, 120])

    def test_tenta_so_as_que_falharam_sem_limpar_a_falha(self):
        self.rede.side_effect = [previsao(), OSError("sem rede")]
        self.c.buscar_todas()
        self.rede.side_effect = OSError("sem rede")
        self.rede.reset_mock()
        self.c.buscar = mock.Mock()
        self.disparar()
        self.assertEqual([c.args[0] for c in self.rede.call_args_list], [LISBOA["lat"]])
        self.c.buscar.assert_not_called()

    def test_falha_logo_depois_de_um_sucesso_tambem_e_refeita(self):
        self.rede.side_effect = lambda *_: previsao()
        self.c.buscar_todas()
        self.rede.side_effect = OSError("sem rede")
        self.c.buscar(self.sp, forcar=True)  # Atualizar, segundos depois
        self.disparar()
        self.assertEqual(self.agendadas(), [60, 120])

    def test_atualizar_durante_o_recuo_nao_duplica_o_timer(self):
        self.c.buscar_todas()
        self.c.buscar(self.sp, forcar=True)
        self.assertEqual(self.agendadas(), [60])
        self.rede.side_effect = lambda *_: previsao()
        self.c.buscar(self.sp, forcar=True)
        self.glib.source_remove.assert_not_called()  # a outra cidade ainda espera a dela
        self.c.buscar(self.lisboa, forcar=True)
        self.glib.source_remove.assert_called_once_with(100)

    def test_timer_que_dispara_durante_o_pedido_manual(self):
        self.c.store.remover(self.lisboa)
        self.c.buscar_todas()
        self.trocar("threading.Thread", mock.Mock())  # a resposta do pedido ainda não chegou
        self.c.buscar(self.sp, forcar=True)
        self.disparar()
        self.assertEqual(self.agendadas(), [60])
        self.c._ao_falhar(self.sp, OSError("sem rede"))
        self.assertEqual(self.agendadas(), [60, 120])

    def test_sucesso_cancela_e_recomeca_o_recuo(self):
        self.c.buscar_todas()
        self.disparar()
        self.rede.side_effect = lambda *_: previsao()
        self.c.buscar_todas()
        self.glib.source_remove.assert_called_once_with(101)
        self.rede.side_effect = OSError("sem rede")
        self.c.buscar_todas(forcar=True)
        self.assertEqual(self.agendadas(), [60, 120, 60])

    def test_intervalo_normal_substitui_a_tentativa_pendente(self):
        self.c.buscar_todas()
        self.c._tick()
        self.glib.source_remove.assert_called_once_with(100)
        self.assertEqual(self.agendadas(), [60, 60])

    def test_remover_a_unica_cidade_com_falha_cancela(self):
        self.rede.side_effect = [previsao(), OSError("sem rede")]
        self.c.buscar_todas()
        self.c.remover(self.lisboa)
        self.glib.source_remove.assert_called_once_with(100)


class TestPrazoDoAgora(Base):
    def test_o_primeiro_a_vencer(self):
        self.assertIsNone(self.c.prazo_do_agora())
        self.trocar("time", mock.Mock(time=lambda: 10_000.0))
        self.c.coletas = {"vencida": 6_000.0, "a": 7_000.0, "b": 9_000.0}
        self.assertEqual(self.c.prazo_do_agora(), 600)
        self.c.coletas = {"vencida": 6_000.0, "relógio atrasado": 20_000.0}
        self.assertIsNone(self.c.prazo_do_agora())


class TestOficiais(Base):
    def test_falha_nas_previsoes_libera_nova_tentativa(self):
        self.c._baixar_oficiais = mock.Mock(return_value={"inmet": False, "cptec": []})
        self.c.buscar_oficiais(self.sp)
        self.c.buscar_oficiais(self.sp)
        self.assertEqual([c.args[1] for c in self.c._baixar_oficiais.call_args_list], [True, True])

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
