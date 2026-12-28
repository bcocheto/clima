import unittest
from unittest import mock

from clima import janela


class TestMudarConfig(unittest.TestCase):
    def test_busca_de_novo_so_quando_fontes_br_muda(self):
        falsa = mock.Mock(cidade=None, _fontes_br=True)
        falsa.store.cidades = []
        valores = {"fontes_br": True}
        with mock.patch.object(janela, "cfg", valores):
            janela.Janela._ao_mudar_config(falsa)  # outra preferência
            falsa._buscar_todas.assert_not_called()
            valores["fontes_br"] = False
            janela.Janela._ao_mudar_config(falsa)
            janela.Janela._ao_mudar_config(falsa)
            falsa._buscar_todas.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
