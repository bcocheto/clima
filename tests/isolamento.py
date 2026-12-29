"""Aponta configuração e cache para uma pasta temporária antes de o app ser importado.

`clima.config` cria o `cfg` global na importação; por isso todo teste importa este módulo primeiro.
"""
import atexit
import os
import tempfile

_TMP = tempfile.TemporaryDirectory(prefix="clima-testes-")
atexit.register(_TMP.cleanup)

os.environ["XDG_CONFIG_HOME"] = os.path.join(_TMP.name, "config")
os.environ["XDG_CACHE_HOME"] = os.path.join(_TMP.name, "cache")
