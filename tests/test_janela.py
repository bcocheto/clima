import unittest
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


if __name__ == "__main__":
    unittest.main()
