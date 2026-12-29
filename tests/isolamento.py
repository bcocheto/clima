"""Aponta HOME, configuração e cache para uma pasta temporária antes de o app ser importado.

`clima.config` cria o `cfg` global na importação, então a ordem importa: todo `test_*.py` que usa o
app faz `import isolamento` antes do primeiro `clima`. `test_isolamento` cobra isso de cada arquivo,
e por isso a ordem em que o unittest carrega os testes não faz diferença.
"""
import atexit
import os
import sys
import tempfile

if "clima.config" in sys.modules:
    raise RuntimeError("`import isolamento` precisa vir antes de qualquer import de `clima`")

_TMP = tempfile.TemporaryDirectory(prefix="clima-testes-")
atexit.register(_TMP.cleanup)

RAIZ = _TMP.name
CASA_REAL = os.path.expanduser("~")

os.environ["HOME"] = os.path.join(RAIZ, "casa")
os.environ["XDG_CONFIG_HOME"] = os.path.join(RAIZ, "config")
os.environ["XDG_CACHE_HOME"] = os.path.join(RAIZ, "cache")
