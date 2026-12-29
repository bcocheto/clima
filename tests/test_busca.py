"""Lógica do diálogo de busca, chamada com um `self` falso: não abre janela nem usa rede."""
import threading
import unittest
from unittest import mock

import isolamento  # noqa: F401
from clima import busca

CIDADE = {"nome": "Recife", "regiao": "Pernambuco, Brasil", "lat": -8.05, "lon": -34.88}


class ThreadNaHora:
    def __init__(self, target, daemon=None):
        self.start = target


class Base(unittest.TestCase):
    def setUp(self):
        self.dialogo = mock.Mock(_debounce=None, _localizando=None, _consulta="", _resultados=[])
        self.glib = self.patch(busca, "GLib")
        self.glib.idle_add.side_effect = lambda f: f()
        self.patch(threading, "Thread", ThreadNaHora)

    def patch(self, alvo, nome, *args):
        p = mock.patch.object(alvo, nome, *args)
        self.addCleanup(p.stop)
        return p.start()


class TestBuscaPorNome(Base):
    def test_digitar_reinicia_a_espera(self):
        self.glib.timeout_add.side_effect = [7, 8]
        busca.DialogoBusca._ao_digitar(self.dialogo, None)
        busca.DialogoBusca._ao_digitar(self.dialogo, None)
        self.glib.source_remove.assert_called_once_with(7)
        self.assertEqual(self.dialogo._debounce, 8)
        self.assertEqual(self.dialogo._cancelar_localizacao.call_count, 2)

    def test_texto_curto_nao_consulta(self):
        self.dialogo.entrada.get_text.return_value = " r "
        with mock.patch.object(busca.api, "buscar_cidades") as buscar:
            busca.DialogoBusca._buscar(self.dialogo)
        buscar.assert_not_called()
        self.dialogo._limpar.assert_called_once_with()
        self.assertEqual(self.dialogo._consulta, "r")

    def test_resultado_chega_a_tela(self):
        self.dialogo.entrada.get_text.return_value = " Recife "
        with mock.patch.object(busca.api, "buscar_cidades", return_value=[CIDADE]) as buscar:
            self.assertFalse(busca.DialogoBusca._buscar(self.dialogo))
        buscar.assert_called_once_with("Recife")
        self.dialogo._mostrar.assert_called_once_with("Recife", [CIDADE], None)

    def test_erro_chega_a_tela(self):
        self.dialogo.entrada.get_text.return_value = "Recife"
        with mock.patch.object(busca.api, "buscar_cidades", side_effect=OSError("sem rede")):
            busca.DialogoBusca._buscar(self.dialogo)
        self.dialogo._mostrar.assert_called_once_with("Recife", [], "sem rede")


class TestResultados(Base):
    def setUp(self):
        super().setUp()
        self.adw = self.patch(busca, "Adw")
        self.dialogo._consulta = "rec"

    def mostrar(self, texto, resultados, erro=None):
        busca.DialogoBusca._mostrar(self.dialogo, texto, resultados, erro)

    def test_resposta_atrasada_e_ignorada(self):
        self.mostrar("re", [CIDADE])
        self.dialogo._limpar.assert_not_called()
        self.dialogo.lista.append.assert_not_called()

    def test_lista_e_mensagens(self):
        self.mostrar("rec", [CIDADE])
        self.assertEqual(self.dialogo._resultados, [CIDADE])
        self.assertEqual(self.adw.ActionRow.call_args.kwargs["title"], "Recife")
        self.dialogo.status.set_label.assert_called_with("")
        self.mostrar("rec", [])
        self.dialogo.status.set_label.assert_called_with("Nenhuma cidade encontrada.")
        self.mostrar("rec", [], "sem rede")
        self.dialogo.status.set_label.assert_called_with("Falha na busca: sem rede")

    def test_limpar_esvazia_a_lista(self):
        linhas = ["a", "b"]
        self.dialogo.lista.get_row_at_index.side_effect = lambda _i: linhas[0] if linhas else None
        self.dialogo.lista.remove.side_effect = linhas.remove
        busca.DialogoBusca._limpar(self.dialogo)
        self.assertEqual((linhas, self.dialogo._resultados), ([], []))

    def test_escolher_uma_linha(self):
        self.dialogo._resultados = [{"nome": "x"}, CIDADE]
        busca.DialogoBusca._ao_ativar(self.dialogo, None, mock.Mock(get_index=lambda: 1))
        self.dialogo._ao_escolher.assert_called_once_with(CIDADE)
        self.dialogo.close.assert_called_once_with()


class TestLocalizacao(Base):
    def setUp(self):
        super().setUp()
        self.obter = self.patch(busca.localizacao, "obter_coordenadas")
        self.cidade_em = self.patch(busca.localizacao, "cidade_em")

    def localizar(self):
        busca.DialogoBusca._ao_localizar(self.dialogo)
        nomear, falhar, cancelavel = self.obter.call_args.args
        return nomear, falhar, cancelavel

    def test_descarta_busca_por_nome_pendente(self):
        self.dialogo._debounce = 5
        self.localizar()
        self.glib.source_remove.assert_called_once_with(5)
        self.assertIsNone(self.dialogo._consulta)
        self.dialogo.btn_local.set_sensitive.assert_called_with(False)

    def test_sucesso_escolhe_a_cidade(self):
        self.cidade_em.return_value = CIDADE
        nomear, _, _ = self.localizar()
        nomear(-8.05, -34.88)
        self.cidade_em.assert_called_once_with(-8.05, -34.88)
        self.dialogo._ao_escolher.assert_called_once_with(CIDADE)
        self.dialogo.close.assert_called_once_with()

    def test_erros_aparecem_no_status(self):
        self.cidade_em.side_effect = OSError("sem nome")
        nomear, falhar, _ = self.localizar()
        nomear(0, 0)
        self.dialogo.status.set_label.assert_called_with("sem nome")
        falhar("negado")
        self.dialogo.status.set_label.assert_called_with("negado")
        self.dialogo._ao_escolher.assert_not_called()

    def test_cancelado_nao_mexe_na_tela(self):
        nomear, _, cancelavel = self.localizar()
        cancelavel.cancel()
        nomear(0, 0)
        self.dialogo._ao_escolher.assert_not_called()
        self.dialogo.close.assert_not_called()

    def test_cancelar(self):
        cancelavel = mock.Mock()
        self.dialogo._localizando = cancelavel
        busca.DialogoBusca._cancelar_localizacao(self.dialogo)
        cancelavel.cancel.assert_called_once_with()
        self.assertIsNone(self.dialogo._localizando)
        self.dialogo.btn_local.set_sensitive.assert_called_once_with(True)


if __name__ == "__main__":
    unittest.main()
