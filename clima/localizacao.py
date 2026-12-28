"""Cidade onde o usuário está: GeoClue (coordenadas) + Nominatim (nome da cidade).

- As coordenadas vêm do GeoClue, com precisão de cidade. A `Geoclue.Simple` usa sozinha o
  portal de localização quando roda dentro do Flatpak.
- O nome vem do Nominatim/OpenStreetMap, com as coordenadas arredondadas (~1 km) e uma única
  requisição por clique: https://operations.osmfoundation.org/policies/nominatim/
- Por fim a cidade é casada com a busca da Open-Meteo, para ser a mesma que o usuário
  adicionaria pelo nome (não duplica na lista).

As funções de interpretação são puras (testáveis sem rede); sem GeoClue, `disponivel()` é False.
"""
from gi.repository import Gio, GLib

from . import APP_ID, api
from .fontes import sem_acento
from .observacao import distancia_km

try:
    import gi

    gi.require_version("Geoclue", "2.0")
    from gi.repository import Geoclue
except (ImportError, ValueError):  # typelib não instalado
    Geoclue = None

REVERSO_URL = "https://nominatim.openstreetmap.org/reverse"
LIMITE_S = 15
RAIO_MESMA_CIDADE_KM = 60

MSG_INDISPONIVEL = "O serviço de localização não está disponível neste sistema."
MSG_DESLIGADO = (
    "A localização está desligada. Ative em Configurações › Privacidade e segurança › Localização."
)
MSG_NEGADA = (
    "Permissão de localização negada. Libere o Clima em "
    "Configurações › Privacidade e segurança › Localização."
)
MSG_PORTAL = (
    "Não foi possível obter a localização: a permissão foi negada ou o serviço está indisponível."
)
MSG_TEMPO = (
    "A localização demorou demais. Se apareceu um pedido de permissão, aceite e tente de novo."
)
MSG_FALHA = "Não foi possível obter a localização."
MSG_REDE = "Localização obtida, mas não deu para descobrir a cidade. Verifique a conexão."
MSG_SEM_CIDADE = "Nenhuma cidade encontrada na sua localização."


class ErroLocalizacao(Exception):
    """Falha com mensagem pronta para mostrar ao usuário."""


def disponivel():
    return Geoclue is not None


# ---------- peças puras ----------
def mensagem_de_erro(texto):
    """Mensagem para o usuário a partir do texto do erro D-Bus do GeoClue ou do portal.

    "Desligado", "negado" e "sem agente" chegam todos como AccessDenied; só o texto separa.
    """
    t = texto.lower()
    if "geolocation disabled" in t or "location services disabled" in t:
        return MSG_DESLIGADO
    if "no agent" in t or "serviceunknown" in t or "namehasnoowner" in t:
        return MSG_INDISPONIVEL
    if "already pending" in t:
        return MSG_TEMPO
    if "accessdenied" in t:
        return MSG_NEGADA
    if "start failed" in t:  # é tudo o que a libgeoclue conta quando o portal recusa
        return MSG_PORTAL
    return MSG_FALHA


def interpretar_reverso(resposta, lat, lon):
    """Cidade (dict do projeto) a partir da resposta do Nominatim; None se não houver cidade."""
    end = resposta.get("address") or {}
    nome = next(
        (end[c] for c in ("city", "town", "municipality", "village", "hamlet", "county")
         if end.get(c)),
        None,
    )
    if end.get("ISO3166-2-lvl4") == "BR-DF":  # o OSM devolve a região administrativa
        nome = "Brasília"
    if not nome:
        return None
    estado = end.get("state") or end.get("province")
    return {
        "nome": nome,
        "regiao": ", ".join(x for x in (estado, end.get("country")) if x),
        "pais": (end.get("country_code") or "").upper() or None,
        "lat": round(lat, 2),
        "lon": round(lon, 2),
    }


def casar_com_busca(cidade, resultados):
    """A mesma cidade nos resultados da busca por nome (a mais próxima), ou a própria `cidade`."""
    def km(r):
        return distancia_km(cidade["lat"], cidade["lon"], r["lat"], r["lon"])

    iguais = [
        r for r in resultados
        if sem_acento(r["nome"]) == sem_acento(cidade["nome"])
        and r.get("pais") == cidade["pais"]
        and km(r) <= RAIO_MESMA_CIDADE_KM
    ]
    return min(iguais, key=km, default=cidade)


# ---------- rede (chamar fora da thread principal) ----------
def cidade_em(lat, lon):
    """Cidade nas coordenadas; levanta ErroLocalizacao se não der para descobrir."""
    lat, lon = round(lat, 2), round(lon, 2)
    try:
        resposta = api.obter_json(
            REVERSO_URL,
            {"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 10,
             "accept-language": "pt-BR,pt,en"},
            timeout=10,
        )
    except Exception as e:  # rede, HTTP, JSON
        raise ErroLocalizacao(MSG_REDE) from e
    cidade = interpretar_reverso(resposta, lat, lon)
    if cidade is None:
        raise ErroLocalizacao(MSG_SEM_CIDADE)
    try:
        return casar_com_busca(cidade, api.buscar_cidades(cidade["nome"], 50))
    except Exception:  # a busca só refina: sem ela, vale o que o Nominatim disse
        return cidade


# ---------- GeoClue (chamar na thread principal) ----------
def obter_coordenadas(ok, erro, cancelavel, limite=LIMITE_S):
    """Chama `ok(lat, lon)` ou `erro(ErroLocalizacao)` na thread principal, sem bloquear.

    Se `cancelavel` for cancelado por quem chamou, nenhum dos dois é chamado.
    """
    if Geoclue is None:
        erro(ErroLocalizacao(MSG_INDISPONIVEL))
        return
    interno = Gio.Cancellable()  # separa "o tempo acabou" de "o usuário desistiu"
    ligacao = cancelavel.connect(lambda *_: interno.cancel())
    relogio = 0

    def expirou():
        nonlocal relogio
        relogio = 0
        interno.cancel()
        return GLib.SOURCE_REMOVE

    def pronto(_origem, resultado):
        nonlocal relogio
        tempo_esgotado = relogio == 0
        if relogio:
            GLib.source_remove(relogio)
            relogio = 0
        falha = local = None
        try:
            local = Geoclue.Simple.new_finish(resultado).get_location()
        except GLib.Error as e:
            falha = MSG_TEMPO if tempo_esgotado else mensagem_de_erro(e.message)
        if cancelavel.is_cancelled():
            return
        cancelavel.disconnect(ligacao)
        if local is None:
            erro(ErroLocalizacao(falha or MSG_FALHA))
        else:
            ok(local.get_property("latitude"), local.get_property("longitude"))

    relogio = GLib.timeout_add_seconds(limite, expirou)
    Geoclue.Simple.new(APP_ID, Geoclue.AccuracyLevel.CITY, interno, pronto)
