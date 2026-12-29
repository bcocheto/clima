"""Cliente da Open-Meteo (sem chave de API)."""
import gzip
import json
import time
import urllib.parse
import urllib.request

from . import __version__

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
AR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
USER_AGENT = f"clima-gtk/{__version__}"
AR_VALIDADE_S = 3600
_ar = {}  # "lat,lon" -> (instante da resposta, série horária)


def obter_json(url, params=None, timeout=20):
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        corpo = resp.read()
    if corpo[:2] == b"\x1f\x8b":  # alguns servidores (IBGE) respondem em gzip sem pedir
        corpo = gzip.decompress(corpo)
    return json.loads(corpo)


_get = obter_json


def buscar_cidades(nome, quantidade=8):
    dados = _get(
        GEOCODING_URL,
        {"name": nome, "count": quantidade, "language": "pt", "format": "json"},
    )
    return [
        {
            "nome": r["name"],
            "regiao": ", ".join(x for x in (r.get("admin1"), r.get("country")) if x),
            "pais": r.get("country_code"),
            "lat": r["latitude"],
            "lon": r["longitude"],
        }
        for r in dados.get("results", [])
    ]


def qualidade_do_ar(lat, lon):
    """MP2,5 e MP10 horários (CAMS) desde ontem, para a média de 24 h; None se a API falhar.

    O dado é horário: o que veio há menos de AR_VALIDADE_S é reaproveitado sem pedir de novo.
    Falha não é guardada, então a atualização seguinte tenta outra vez.
    """
    cidade = f"{lat:.2f},{lon:.2f}"
    quando, horas = _ar.get(cidade, (float("-inf"), None))
    if 0 <= time.time() - quando < AR_VALIDADE_S:
        return horas
    try:
        horas = _get(
            AR_URL,
            {
                "latitude": lat,
                "longitude": lon,
                "hourly": "pm2_5,pm10",
                "past_days": 1,
                "forecast_days": 1,
                "timezone": "auto",
            },
            timeout=8,
        )["hourly"]
    except Exception:
        return None
    _ar[cidade] = (time.time(), horas)  # mesmo que ninguém esteja mais esperando
    return horas


def previsao(lat, lon):
    return _get(
        FORECAST_URL,
        {
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
            "weather_code,wind_speed_10m,is_day,precipitation,cloud_cover,pressure_msl,"
            "wind_direction_10m,wind_gusts_10m,uv_index,dew_point_2m,visibility",
            "hourly": "temperature_2m,precipitation_probability,weather_code",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
            "precipitation_probability_max,uv_index_max,sunrise,sunset",
            "minutely_15": "precipitation",
            "forecast_minutely_15": 12,
            "forecast_days": 7,
            "timezone": "auto",
        },
    )
