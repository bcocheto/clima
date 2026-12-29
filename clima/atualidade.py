"""Idade da previsão: até quando ela vale como "agora" e como ler uma previsão guardada.

Funções puras. `coletado` e `agora` são instantes em segundos (`time.time()`).
"""
import urllib.error
from datetime import datetime, timedelta
from typing import NamedTuple

# A Open-Meteo manda 3 h de chuva a cada 15 min e o alerta mais longo olha 2 h à frente: com mais de
# 1 h de idade já não dá para responder "vai chover?". É também o dobro do maior intervalo de
# atualização, então só se chega aqui depois de falhas seguidas ou com o app fechado.
IDADE_MAX_AGORA_S = 3600
PASSO_S = 15 * 60  # resolução do "agora" na Open-Meteo


class Previsao(NamedTuple):
    dados: dict
    coletado: float
    antiga: bool  # True: `current` não pode mais ser mostrado como o tempo de agora


def ler(dados, coletado, agora):
    """A previsão vista de `agora`: o relógio dela anda e os dias que já passaram saem.

    Devolve None quando não sobra previsão para hoje. Não altera `dados`; as medições de `current`
    ficam como foram coletadas. Só depende dos campos de tempo, não da lista de variáveis.
    """
    idade = max(0, agora - coletado)
    if idade >= PASSO_S:
        dados = _avancar(dados, idade)
        if dados is None:
            return None
    return Previsao(dados, coletado, idade > IDADE_MAX_AGORA_S)


def _avancar(dados, idade):
    momento = datetime.fromisoformat(dados["current"]["time"]) + timedelta(seconds=idade)
    hoje, hora = momento.strftime("%Y-%m-%d"), momento.strftime("%Y-%m-%dT%H:00")
    diario = dados["daily"]
    passados = sum(d < hoje for d in diario["time"])
    if passados == len(diario["time"]):
        return None
    if sum(h >= hora for h in dados["hourly"]["time"]) < 2:  # o gráfico precisa de dois pontos
        return None
    novo = {
        **dados,
        "current": {**dados["current"], "time": momento.strftime("%Y-%m-%dT%H:%M")},
        "daily": {k: v[passados:] if isinstance(v, list) else v for k, v in diario.items()},
    }
    # O consenso sobre estar chovendo vale pelo mesmo tempo que o céu mostrado; depois vira
    # "não se sabe" (None), e não silêncio que o modelo sozinho preencheria.
    if "ajuste" in dados and idade > IDADE_MAX_AGORA_S:
        novo["ajuste"] = {**dados["ajuste"], "chovendo": None}
    return novo


def texto_quando(coletado, agora):
    """"às 14:05", "ontem às 14:05" ou "em 28/12 às 14:05", no fuso do computador."""
    quando = datetime.fromtimestamp(coletado)
    dias = (datetime.fromtimestamp(agora).date() - quando.date()).days
    hora = quando.strftime("às %H:%M")
    if dias == 0:
        return hora
    return f"ontem {hora}" if dias == 1 else f"em {quando:%d/%m} {hora}"


def texto_falha(erro):
    if isinstance(erro, urllib.error.HTTPError):
        return "Serviço de previsão indisponível"
    if isinstance(erro, OSError):  # inclui URLError e tempo esgotado
        return "Sem conexão"
    return "Resposta inesperada do serviço de previsão"
