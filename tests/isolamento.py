"""Aponta configuração e cache para uma pasta temporária antes de o app ser importado.

`clima.config` cria o `cfg` global na importação. No `make test`, o discover carrega os arquivos em
ordem alfabética e `test_api` importa este módulo antes de qualquer outro tocar em `clima.config`.
Teste novo que use o app deve importá-lo também, antes de `clima`.
"""
import atexit
import os
import tempfile

_TMP = tempfile.TemporaryDirectory(prefix="clima-testes-")
atexit.register(_TMP.cleanup)

os.environ["XDG_CONFIG_HOME"] = os.path.join(_TMP.name, "config")
os.environ["XDG_CACHE_HOME"] = os.path.join(_TMP.name, "cache")
