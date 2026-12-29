"""Cidades favoritas em ~/.config/clima/cidades.json."""
import json
import os
from pathlib import Path

PADRAO = [
    {"nome": "São Paulo", "regiao": "São Paulo, Brasil", "lat": -23.5475, "lon": -46.6361}
]


def chave(cidade):
    return f"{cidade['lat']:.2f},{cidade['lon']:.2f}"


def pasta_config():
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "clima"


def _caminho_padrao():
    return pasta_config() / "cidades.json"


def _numero(valor, limite):
    return type(valor) in (int, float) and -limite <= valor <= limite  # NaN também reprova


def _validar(entrada):
    """A cidade pronta para uso, ou None se faltar nome ou posição (arquivo editado à mão)."""
    if not isinstance(entrada, dict):
        return None
    nome = entrada.get("nome")
    if not (isinstance(nome, str) and nome.strip()):
        return None
    if not (_numero(entrada.get("lat"), 90) and _numero(entrada.get("lon"), 180)):
        return None
    regiao = entrada.get("regiao")
    return {**entrada, "regiao": regiao if isinstance(regiao, str) else ""}


class Store:
    def __init__(self, caminho=None):
        self.caminho = Path(caminho) if caminho else _caminho_padrao()
        self.cidades = self._ler()

    def _ler(self):
        try:
            dados = json.loads(self.caminho.read_text(encoding="utf-8"))
            if isinstance(dados, list):
                cidades = [c for c in map(_validar, dados) if c]
                if cidades:
                    return cidades
        except (OSError, ValueError):
            pass
        return [dict(c) for c in PADRAO]

    def salvar(self):
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        self.caminho.write_text(
            json.dumps(self.cidades, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def adicionar(self, cidade):
        """Adiciona se ainda não existir; devolve o índice da cidade."""
        for i, c in enumerate(self.cidades):
            if chave(c) == chave(cidade):
                return i
        self.cidades.append(cidade)
        self.salvar()
        return len(self.cidades) - 1

    def remover(self, cidade):
        self.cidades = [c for c in self.cidades if chave(c) != chave(cidade)]
        self.salvar()
