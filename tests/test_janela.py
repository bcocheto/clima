import unittest
from types import MethodType, SimpleNamespace
from unittest import mock

import isolamento  # noqa: F401
from clima import controlador, janela


class TestMudarConfig(unittest.TestCase):
    def test_busca_de_novo_so_quando_fontes_br_muda(self):
        falso = mock.Mock(cidade=None, _fontes_br=True)
        valores = {"fontes_br": True}
        with mock.patch.object(controlador, "cfg", valores):
            controlador.Controlador.ao_mudar_config(falso)  # outra preferência
            falso.buscar_todas.assert_not_called()
            valores["fontes_br"] = False
            controlador.Controlador.ao_mudar_config(falso)
            controlador.Controlador.ao_mudar_config(falso)
            falso.buscar_todas.assert_called_once_with(forcar=True)

    def test_janela_repassa_a_mudanca_ao_controlador(self):
        falsa = mock.Mock()
        falsa.controlador.store.cidades = []
        falsa.controlador.cidade = None
        janela.Janela._ao_mudar_config(falsa)
        falsa.controlador.ao_mudar_config.assert_called_once_with()
        falsa.get_application().acertar_segundo_plano.assert_called_once_with()


CIDADE = {"nome": "Ijuí", "regiao": "RS, Brasil", "lat": -28.4, "lon": -53.9}
OUTRA = {"nome": "Lajeado", "regiao": "RS, Brasil", "lat": -29.5, "lon": -52.0}
FAIXA = "Sem conexão. Mostrando a previsão atualizada às 14:05."


def previsao(antiga=False, **ajuste):
    atual = {"temperature_2m": 25, "weather_code": 0, "is_day": 1}
    return SimpleNamespace(antiga=antiga, dados={"current": atual, "ajuste": ajuste})


class TestAnuncios(unittest.TestCase):
    """O que o leitor de tela ouve em cada redesenho, com a janela trocada por um objeto falso."""

    def setUp(self):
        self.falsa = mock.Mock(_estado_anunciado=None, _pedido_manual=False)
        self.falsa.faixa.get_title.return_value = FAIXA
        self.falsa._mostrar_previsao.return_value = True
        self.falsa.controlador.cidade = CIDADE
        self.falsa.controlador.falhas = {}
        self.falsa.controlador.selecionada.side_effect = (
            lambda c: c is self.falsa.controlador.cidade
        )
        for nome in ("_redesenhar", "_anunciar_previsao", "_anunciar_estado"):
            setattr(self.falsa, nome, MethodType(getattr(janela.Janela, nome), self.falsa))
        remendo = mock.patch.object(janela, "anunciar")
        self.anunciar = remendo.start()
        self.addCleanup(remendo.stop)

    def ouvido(self):
        textos = [c.args[1] for c in self.anunciar.call_args_list]
        self.anunciar.reset_mock()
        return textos

    def falhar(self, falha="rede"):
        self.falsa.controlador.falhas = {janela.chave(CIDADE): falha} if falha else {}

    def buscar(self, falha=None, manual=False):
        """Uma busca inteira: o controlador esquece a falha ao começar e avisa ao terminar."""
        self.falsa._pedido_manual = self.falsa._pedido_manual or manual
        self.falhar(None)
        self.falsa._redesenhar()
        self.falhar(falha)
        janela.Janela._ao_concluir(self.falsa, None, CIDADE)
        return self.ouvido()

    def test_atualizacao_automatica_e_muda(self):
        self.assertEqual(self.buscar(), [])
        self.assertEqual(self.buscar(), [])

    def test_atualizar_a_pedido_anuncia_uma_vez(self):
        self.assertEqual(self.buscar(manual=True), ["Previsão de Ijuí atualizada"])
        self.assertFalse(self.falsa._pedido_manual)
        self.assertEqual(self.buscar(), [])

    def test_falha_a_pedido_anuncia_sempre(self):
        self.assertEqual(self.buscar("rede", manual=True), [FAIXA])
        self.assertEqual(self.buscar("rede", manual=True), [FAIXA])

    def test_falha_automatica_anuncia_so_na_mudanca(self):
        self.assertEqual(self.buscar("rede"), [FAIXA])
        self.assertEqual(self.buscar("rede"), [])
        self.falsa._redesenhar()  # como ao mudar uma preferência
        self.assertEqual(self.ouvido(), [])
        self.assertEqual(self.buscar(), [])  # voltou ao normal
        self.assertEqual(self.buscar("rede"), [FAIXA])

    def test_redesenho_no_meio_do_pedido_nao_o_consome(self):
        self.falsa._pedido_manual = True
        self.falsa._redesenhar()
        self.assertEqual(self.ouvido(), [])
        self.assertEqual(self.buscar(), ["Previsão de Ijuí atualizada"])

    def test_resultado_de_outra_cidade_nao_conta(self):
        self.falsa._pedido_manual = True
        janela.Janela._ao_concluir(self.falsa, None, OUTRA)
        self.assertEqual(self.ouvido(), [])
        self.assertTrue(self.falsa._pedido_manual)

    def test_primeira_previsao_diz_carregada_mesmo_a_pedido(self):
        for estado in ("carregando", "erro"):
            with self.subTest(estado=estado):
                self.falsa._estado_anunciado = (estado, janela.chave(CIDADE))
                self.falsa._pedido_manual = True
                janela.Janela._ao_concluir(self.falsa, None, CIDADE)
                self.assertEqual(self.ouvido(), ["Previsão de Ijuí carregada"])

    def test_trocar_de_cidade_esquece_o_pedido(self):
        self.falsa._pedido_manual = True
        self.falsa.controlador.store.cidades = [CIDADE, OUTRA]
        linha = mock.Mock()
        linha.get_index.return_value = 1
        janela.Janela._ao_selecionar(self.falsa, None, linha)
        self.assertIs(self.falsa.controlador.cidade, OUTRA)
        self.assertFalse(self.falsa._pedido_manual)

    def test_so_o_pedido_manual_libera_o_radar(self):
        janela.Janela._carregar(self.falsa)
        self.assertFalse(self.falsa._pedido_manual)
        self.falsa.mini_radar.esquecer_falha.assert_not_called()
        janela.Janela._carregar(self.falsa, True)
        self.assertTrue(self.falsa._pedido_manual)
        self.falsa.mini_radar.esquecer_falha.assert_called_once_with()


class TestIdade(unittest.TestCase):
    """O que se diz ao leitor de tela acompanha a idade da previsão."""

    def nomes(self, metodo, *args, falsa=None):
        with mock.patch.object(janela, "nomear") as nomear, \
                mock.patch.object(janela, "texto_quando", return_value="ontem às 14:05"), \
                mock.patch.object(janela, "_marcar"):
            metodo(falsa, *args)
        return nomear

    def test_temperatura_e_detalhes(self):
        for antiga, medido in ((False, "agora"), (True, "ontem às 14:05")):
            with self.subTest(antiga=antiga):
                falsa = mock.Mock()
                falsa.lbl_temp.get_label.return_value = "25°"
                nomear = self.nomes(
                    janela.Janela._mostrar_idade, mock.MagicMock(antiga=antiga), None, falsa=falsa
                )
                nomear.assert_any_call(falsa.lbl_temp, f"Temperatura {medido}: 25°")
                falsa.detalhes.datar.assert_called_once_with(medido)

    def test_linha_da_cidade(self):
        for antiga, medido in ((False, "Agora"), (True, "Ontem às 14:05")):
            with self.subTest(antiga=antiga):
                falsa = mock.Mock(_linhas={janela.chave(CIDADE): (mock.Mock(),) * 3})
                p = previsao(antiga)
                p.coletado = 0
                nomear = self.nomes(janela.Janela._preencher_linha, CIDADE, p, falsa=falsa)
                self.assertIn(f"Brasil. {medido}: 25°", nomear.call_args.kwargs["descricao"])

    def test_linha_esvazia_quando_a_previsao_vence(self):
        temp, linha = mock.Mock(), mock.Mock()
        falsa = mock.Mock(_linhas={janela.chave(CIDADE): (mock.Mock(), temp, linha)})
        falsa._esvaziar_linha = MethodType(janela.Janela._esvaziar_linha, falsa)
        falsa.controlador.previsao_de.return_value = None
        nomear = self.nomes(janela.Janela._atualizar_linha, CIDADE, falsa=falsa)
        temp.set_label.assert_called_once_with("")
        nomear.assert_called_once_with(linha, descricao="RS, Brasil")


class TestVencimento(unittest.TestCase):
    """Sem resultado de busca, a tela precisa deixar de dizer "agora" por conta própria."""

    class Falsa:
        _cancelar_vencimento = janela.Janela._cancelar_vencimento
        _armar_vencimento = janela.Janela._armar_vencimento
        _ao_vencer = janela.Janela._ao_vencer

        def __init__(self, prazo):
            self._vencimento = None
            self.controlador = mock.Mock()
            self.controlador.store.cidades = [CIDADE, OUTRA]
            self.controlador.prazo_do_agora.return_value = prazo
            self._atualizar_linha, self._redesenhar = mock.Mock(), mock.Mock()

    def setUp(self):
        remendo = mock.patch.object(janela, "GLib")
        self.glib = remendo.start()
        self.glib.timeout_add_seconds.side_effect = [11, 12]
        self.addCleanup(remendo.stop)

    def test_um_timer_so_e_nenhum_sem_previsao_que_valha(self):
        falsa = self.Falsa(599.2)
        falsa._armar_vencimento()
        self.assertEqual(self.glib.timeout_add_seconds.call_args.args[0], 601)
        falsa._armar_vencimento()
        self.glib.source_remove.assert_called_once_with(11)
        falsa.controlador.prazo_do_agora.return_value = None
        falsa._armar_vencimento()
        self.assertIsNone(falsa._vencimento)
        self.assertEqual(self.glib.timeout_add_seconds.call_count, 2)

    def test_ao_vencer_redesenha_tudo(self):
        falsa = self.Falsa(10)
        falsa._armar_vencimento()
        falsa.controlador.prazo_do_agora.return_value = None
        self.assertIs(self.glib.timeout_add_seconds.call_args.args[1](), False)
        self.glib.source_remove.assert_not_called()  # o timer que disparou já saiu
        self.assertEqual(falsa._atualizar_linha.call_args_list, [mock.call(CIDADE), mock.call(OUTRA)])
        falsa._redesenhar.assert_called_once_with()


class TestAbrirRadar(unittest.TestCase):
    def test_so_afirma_chuva_com_previsao_que_vale(self):
        casos = ((None, None), (previsao(True, chovendo=True), None), (previsao(), None),
                 (previsao(chovendo=True), True), (previsao(chovendo=False), False))
        for p, esperado in casos:
            with self.subTest(p=p), mock.patch.object(janela, "DialogoRadar") as dialogo:
                falsa = mock.Mock()
                falsa.controlador.cidade = CIDADE
                falsa.controlador.previsao_de.return_value = p
                janela.Janela._abrir_radar(falsa)
                dialogo.assert_called_once_with(CIDADE, esperado)
                falsa._abrir_dialogo.assert_called_once_with(dialogo.return_value)


class TestDialogosAbertos(unittest.TestCase):
    """Quem usa `fraco` some com o diálogo na tela se a janela não o guardar."""

    class Falsa:
        _abrir_dialogo = janela.Janela._abrir_dialogo
        _ao_fechar_dialogo = janela.Janela._ao_fechar_dialogo
        _abrir_busca = janela.Janela._abrir_busca
        _abrir_preferencias = janela.Janela._abrir_preferencias

        def __init__(self):
            self._dialogos, self._prefs = set(), None

        def _adicionar(self, _cidade): ...

        def _ao_mudar_config(self): ...

    def test_guarda_ate_fechar(self):
        falsa = self.Falsa()
        with mock.patch.object(janela, "DialogoBusca") as busca, \
                mock.patch.object(janela, "Preferencias") as prefs:
            falsa._abrir_busca()
            falsa._abrir_preferencias()
        busca, prefs = busca.return_value, prefs.return_value
        self.assertEqual(falsa._dialogos, {busca, prefs})
        for dialogo in (busca, prefs):
            dialogo.present.assert_called_once_with(falsa)
        sinal, ao_fechar = busca.connect.call_args.args
        self.assertEqual(sinal, "closed")
        ao_fechar(busca)
        self.assertEqual((falsa._dialogos, falsa._prefs), ({prefs}, prefs))
        prefs.connect.call_args.args[1](prefs)
        self.assertEqual((falsa._dialogos, falsa._prefs), (set(), None))


if __name__ == "__main__":
    unittest.main()
