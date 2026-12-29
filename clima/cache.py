"""Última previsão de cada cidade e estado dos alertas em ~/.cache/clima.

    previsoes/<chave>.json  {"versao": 1, "coletado_em": <epoch>, "dados": <resposta como veio>}
    alertas.json            {"versao": 1, "chuva": {chave: epoch}, "avisos": {chave: {id: epoch}}}

É cache: arquivo ausente, corrompido ou de outra versão é ignorado, e falha ao gravar também.
"""
import json
import os
import tempfile
from pathlib import Path

VERSAO = 1


def pasta_cache():
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "clima"


_INSTANTE_MAX = 4102444800  # ano 2100: acima disso `datetime.fromtimestamp` pode estourar


def _numero(valor):
    """Um instante plausível; NaN e infinito também reprovam na comparação."""
    return type(valor) in (int, float) and 0 <= valor <= _INSTANTE_MAX


def _instantes(valor):
    return isinstance(valor, dict) and all(map(_numero, valor.values()))


class Cache:
    def __init__(self, pasta=None):
        self.pasta = Path(pasta) if pasta else pasta_cache()
        self._previsoes = self.pasta / "previsoes"

    # ---------- arquivos ----------
    def _ler(self, caminho):
        try:
            conteudo = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return None
        if isinstance(conteudo, dict) and conteudo.get("versao") == VERSAO:
            return conteudo
        return None

    def _gravar(self, caminho, conteudo):
        """Grava ao lado e troca de uma vez: quem lê nunca vê um arquivo pela metade."""
        temporario = None
        try:
            caminho.parent.mkdir(parents=True, exist_ok=True)
            fd, temporario = tempfile.mkstemp(dir=caminho.parent, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"versao": VERSAO, **conteudo}, f, ensure_ascii=False)
            os.replace(temporario, caminho)
        except (OSError, TypeError, ValueError):
            if temporario:
                Path(temporario).unlink(missing_ok=True)

    # ---------- previsões ----------
    def _caminho(self, chave):
        return self._previsoes / f"{chave}.json"

    def ler_previsao(self, chave):
        """(dados, coletado_em) ou None."""
        c = self._ler(self._caminho(chave))
        if c and isinstance(c.get("dados"), dict) and _numero(c.get("coletado_em")):
            return c["dados"], c["coletado_em"]
        return None

    def gravar_previsao(self, chave, dados, coletado):
        self._gravar(self._caminho(chave), {"coletado_em": coletado, "dados": dados})

    def apagar_previsao(self, chave):
        try:
            self._caminho(chave).unlink(missing_ok=True)
        except OSError:
            pass

    def manter_so(self, chaves):
        """Apaga previsões de cidades que não estão mais na lista e restos de gravação."""
        nomes = {f"{k}.json" for k in chaves}
        try:
            sobras = [p for p in self._previsoes.iterdir() if p.name not in nomes]
            for p in sobras:
                p.unlink(missing_ok=True)
        except OSError:
            pass

    # ---------- alertas ----------
    def ler_alertas(self):
        """(chuva, avisos): última vez que cada episódio foi visto e avisos já conhecidos."""
        c = self._ler(self.pasta / "alertas.json") or {}
        chuva, avisos = c.get("chuva"), c.get("avisos")
        if not _instantes(chuva):
            chuva = {}
        if not (isinstance(avisos, dict) and all(map(_instantes, avisos.values()))):
            avisos = {}
        return chuva, avisos

    def gravar_alertas(self, chuva, avisos):
        self._gravar(self.pasta / "alertas.json", {"chuva": chuva, "avisos": avisos})
