"""Lógica pura sobre a resposta da Open-Meteo (sem GTK, fácil de testar)."""
from datetime import date, datetime, timedelta

_DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]


def horas_seguintes(dados, n=24):
    """Lista de (HH:MM, temperatura, prob. de chuva %, código do tempo) a partir da hora atual."""
    inicio = dados["current"]["time"][:13] + ":00"
    h = dados["hourly"]
    saida = []
    for t, temp, prob, cod in zip(
        h["time"], h["temperature_2m"], h["precipitation_probability"], h["weather_code"]
    ):
        if t >= inicio:
            saida.append((t[11:16], temp, prob or 0, cod))
            if len(saida) == n:
                break
    return saida


def dias(dados):
    d = dados["daily"]
    return [
        {"data": date.fromisoformat(t), "codigo": c, "max": mx, "min": mn, "chuva": p or 0}
        for t, c, mx, mn, p in zip(
            d["time"],
            d["weather_code"],
            d["temperature_2m_max"],
            d["temperature_2m_min"],
            d["precipitation_probability_max"],
        )
    ]


def nome_dia(indice, data):
    if indice == 0:
        return "Hoje"
    if indice == 1:
        return "Amanhã"
    return _DIAS[data.weekday()]


def chuva_em_minutos(dados, limiar_mm=0.1, janela_min=120):
    """Minutos até a próxima chuva (0 = já chovendo) ou None se não houver na janela.

    Na Open-Meteo, cada passo de minutely_15 é a soma dos 15 min anteriores.
    """
    m = dados.get("minutely_15")
    if not m:
        return None
    agora = datetime.fromisoformat(dados["current"]["time"])
    for t, mm in zip(m["time"], m["precipitation"]):
        delta = (datetime.fromisoformat(t) - agora).total_seconds() / 60
        if delta < 0:
            continue
        if delta > janela_min:
            break
        if (mm or 0) >= limiar_mm:
            minutos = int(max(0, delta - 15))
            if minutos == 0 and "ajuste" in dados and dados["ajuste"].get("chovendo") is not True:
                continue  # o modelo diz que chove agora, mas o consenso não confirma (ou venceu)
            return minutos
    return None


def fim_da_chuva(dados, inicio_min, folga_min, limiar_mm=0.1):
    """Minutos até o fim da chuva que começa em `inicio_min` (de `chuva_em_minutos`).

    Pancadas separadas por até `folga_min` contam como a mesma chuva.
    """
    m, agora = dados["minutely_15"], datetime.fromisoformat(dados["current"]["time"])
    fim = None
    for t, mm in zip(m["time"], m["precipitation"]):
        delta = (datetime.fromisoformat(t) - agora).total_seconds() / 60
        if delta < 0 or max(0, delta - 15) < inicio_min or (mm or 0) < limiar_mm:
            continue
        if fim is not None and delta - 15 - fim > folga_min:
            break
        fim = delta
    return fim


# ---------- blocos de detalhe (campo ausente, como em cache antigo, vira INDISPONIVEL) ----------
INDISPONIVEL = "indisponível"

_CARDEAIS = ("N", "NE", "L", "SE", "S", "SO", "O", "NO")

# IQAr, partículas, média de 24 h (MMA, Resolução Conama 506/2024):
# (concentração inicial, final, índice inicial, final), em µg/m³
_IQAR_MP25 = ((0, 15, 0, 40), (16, 50, 41, 80), (51, 75, 81, 120),
              (76, 125, 121, 200), (126, 300, 201, 400))
_IQAR_MP10 = ((0, 45, 0, 40), (46, 100, 41, 80), (101, 150, 81, 120),
              (151, 250, 121, 200), (251, 600, 201, 400))
_HORAS_MINIMAS_AR = 18  # das 24: abaixo disso a média não representa o dia


def _atual(dados, campo):
    return dados.get("current", {}).get(campo)


def _hoje(dados, campo):
    lista = dados.get("daily", {}).get(campo)
    return lista[0] if lista else None


def ponto_cardeal(graus):
    """Um dos 8 pontos, a partir dos graus meteorológicos (de onde o vento vem)."""
    return None if graus is None else _CARDEAIS[int((graus + 22.5) // 45) % 8]


def faixa_uv(indice):
    """Faixas da OMS, sobre o índice arredondado."""
    n = int(indice + 0.5)
    for limite, nome in ((2, "baixo"), (5, "moderado"), (7, "alto"), (10, "muito alto")):
        if n <= limite:
            return nome
    return "extremo"


def texto_uv(indice):
    return INDISPONIVEL if indice is None else f"{int(indice + 0.5)} {faixa_uv(indice)}"


def texto_uv_agora(dados):
    return texto_uv(_atual(dados, "uv_index"))


def texto_uv_maximo(dados):
    return texto_uv(_hoje(dados, "uv_index_max"))


def texto_vento(dados, fmt_vento):
    velocidade = _atual(dados, "wind_speed_10m")
    if velocidade is None:
        return INDISPONIVEL
    direcao = ponto_cardeal(_atual(dados, "wind_direction_10m"))
    return f"{fmt_vento(velocidade)} {direcao}" if direcao else fmt_vento(velocidade)


def texto_rajadas(dados, fmt_vento):
    rajada = _atual(dados, "wind_gusts_10m")
    return INDISPONIVEL if rajada is None else fmt_vento(rajada)


def texto_sol(dados):
    nascer, por = _hoje(dados, "sunrise"), _hoje(dados, "sunset")
    if not nascer or not por:
        return INDISPONIVEL
    if nascer[11:16] == por[11:16]:  # dia ou noite polar: a Open-Meteo manda 00:00 nos dois
        return "não há hoje"
    return f"{nascer[11:16]} · {por[11:16]}"


def texto_orvalho(dados, fmt_temp):
    orvalho = _atual(dados, "dew_point_2m")
    if orvalho is None:
        return INDISPONIVEL
    # a temperatura pode ter sido corrigida por observação; o orvalho nunca passa dela
    temp = _atual(dados, "temperature_2m")
    return fmt_temp(orvalho if temp is None else min(orvalho, temp))


def texto_visibilidade(dados):
    metros = _atual(dados, "visibility")
    if metros is None:
        return INDISPONIVEL
    if metros < 950:
        return f"{metros:.0f} m"
    if metros < 9950:
        return f"{metros / 1000:.1f} km".replace(".", ",")
    return f"{metros / 1000:.0f} km"


# ---------- qualidade do ar ----------
def _indice_parcial(concentracao, faixas):
    c = round(concentracao)  # o guia manda arredondar antes (x,5 para o par)
    for c_ini, c_fim, i_ini, i_fim in faixas:
        if c <= c_fim:
            break
    return round(i_ini + (i_fim - i_ini) / (c_fim - c_ini) * (c - c_ini))


def faixa_iqar(indice):
    for limite, nome in ((40, "Boa"), (80, "Moderada"), (120, "Ruim"), (200, "Muito ruim")):
        if indice <= limite:
            return nome
    return "Péssima"


def qualidade_ar(dados):
    """Médias de MP2,5 e MP10 nas 24 h até agora e o IQAr delas (o pior dos dois), ou None."""
    ar, agora = dados.get("ar"), _atual(dados, "time")
    if not ar or not agora:
        return None
    hora = agora[:13] + ":00"
    # pelo horário, não pelas últimas 24 posições: uma série já encerrada fica fora da janela
    inicio = (datetime.fromisoformat(hora) - timedelta(hours=23)).isoformat(timespec="minutes")
    medias = {}
    for campo in ("pm2_5", "pm10"):
        valores = [v for t, v in zip(ar.get("time", ()), ar.get(campo, ()))
                   if inicio <= t <= hora and v is not None]
        if len(valores) < _HORAS_MINIMAS_AR:
            return None
        medias[campo] = sum(valores) / len(valores)
    indice = max(_indice_parcial(medias["pm2_5"], _IQAR_MP25),
                 _indice_parcial(medias["pm10"], _IQAR_MP10))
    return {**medias, "indice": indice, "faixa": faixa_iqar(indice)}


def texto_qualidade_ar(dados):
    q = qualidade_ar(dados)
    return INDISPONIVEL if q is None else f'{q["faixa"]} · {q["indice"]}'


def texto_particulas(dados):
    q = qualidade_ar(dados)
    return INDISPONIVEL if q is None else f'{q["pm2_5"]:.0f} · {q["pm10"]:.0f}'
