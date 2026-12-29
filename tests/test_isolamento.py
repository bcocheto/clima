import ast
import unittest
from pathlib import Path

import isolamento
from clima import config, fontes
from clima.store import Store


def modulos_importados(arquivo):
    """Nomes dos módulos importados no topo do arquivo, na ordem."""
    nomes = []
    for no in ast.parse(arquivo.read_text(encoding="utf-8")).body:
        if isinstance(no, ast.Import):
            nomes += [a.name for a in no.names]
        elif isinstance(no, ast.ImportFrom):
            nomes.append(no.module or "")
    return nomes


class TestIsolamento(unittest.TestCase):
    def test_todo_teste_isola_antes_de_importar_o_app(self):
        for arquivo in sorted(Path(__file__).parent.glob("test_*.py")):
            nomes = modulos_importados(arquivo)
            do_app = [i for i, n in enumerate(nomes) if n.split(".")[0] == "clima"]
            if do_app:
                with self.subTest(arquivo=arquivo.name):
                    self.assertIn("isolamento", nomes[:do_app[0]],
                                  "falta `import isolamento` antes de importar `clima`")

    def test_caminhos_do_app_ficam_na_pasta_temporaria(self):
        raiz = Path(isolamento.RAIZ)
        self.assertNotEqual(Path.home(), Path(isolamento.CASA_REAL))
        for caminho in (Path.home(), config.cfg.caminho, Store().caminho, fontes._pasta_cache()):
            with self.subTest(caminho=caminho):
                self.assertIn(raiz, caminho.parents)


if __name__ == "__main__":
    unittest.main()
