"""Decisões "devo notificar?" e o texto da chuva: funções puras, sem GTK, rede nem configuração."""
from . import modelo


def texto_chuva(minutos, janela):
    """`janela` é o período consultado por extenso, por exemplo "2 horas"."""
    if minutos is None:
        if janela == "1 hora":
            periodo = "na próxima hora"
        elif janela.endswith("horas"):
            periodo = f"nas próximas {janela}"
        else:
            periodo = f"nos próximos {janela}"
        return f"Sem chuva prevista {periodo}"
    if minutos <= 0:
        return "Chovendo agora"
    return f"Chuva prevista em cerca de {minutos} min"


def decidir_chuva(dados, ja_avisado, ligado, antecedencia_min):
    """Devolve (minutos, avisado): `minutos` é None quando não há o que notificar.

    Cada episódio de chuva gera um aviso só; sem chuva na janela, a cidade volta a poder avisar.
    Com os alertas desligados, o estado fica como estava.
    """
    if not ligado:
        return None, ja_avisado
    minutos = modelo.chuva_em_minutos(dados, janela_min=antecedencia_min)
    if minutos is None:
        return None, False
    return (None if ja_avisado else minutos), True


def decidir_avisos(avisos, conhecidos, ligado):
    """Devolve (novos, conhecidos): os avisos a notificar e os ids já vistos, atualizados.

    `conhecidos` None é a primeira consulta da cidade: serve de base e não notifica.
    """
    novos = []
    if conhecidos is not None and ligado:
        novos = [a for a in avisos if a["id"] not in conhecidos]
    return novos, (conhecidos or set()) | {a["id"] for a in avisos}
