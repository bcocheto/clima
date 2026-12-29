"""Textos para leitor de tela e os atalhos para aplicá-los nos widgets.

As funções de texto são puras (testáveis sem display); só `nomear` e `anunciar` tocam em widget.
"""
from gi.repository import Gtk

CHUVA_RELEVANTE = 30  # % de chance a partir da qual o resumo das horas cita o período


def nomear(widget, nome=None, descricao=None):
    """Define o nome e a descrição acessíveis; o que vier None fica como está."""
    pares = [
        (p, v)
        for p, v in ((Gtk.AccessibleProperty.LABEL, nome),
                     (Gtk.AccessibleProperty.DESCRIPTION, descricao))
        if v is not None
    ]
    if pares:
        widget.update_property([p for p, _ in pares], [v for _, v in pares])


def anunciar(widget, texto):
    """Pede ao leitor de tela que fale `texto` (sem efeito se o widget não está na tela)."""
    widget.announce(texto, Gtk.AccessibleAnnouncementPriority.MEDIUM)


# ---------- textos ----------
def frase_bloco(titulo, valor):
    return f"{titulo}: {valor}"


def frase_dia(dia, maxima, minima, chuva):
    return f"{dia}: máxima {maxima}, mínima {minima}, chuva {chuva}%"


def frase_cidade(regiao, temperatura, condicao):
    return f"{regiao}. Agora: {temperatura}, {condicao}" if regiao else (
        f"Agora: {temperatura}, {condicao}"
    )


def frase_hora(hora, condicao, temperatura, chuva):
    return f"{hora}: {condicao}, {temperatura}, chance de chuva {chuva}%"


def periodos_de_chuva(horas, limiar=CHUVA_RELEVANTE):
    """[(primeira hora, última hora)] dos trechos seguidos com chance de chuva >= `limiar`."""
    periodos, anterior = [], False
    for hora, _temp, prob, _cod in horas:
        chove = prob >= limiar
        if chove and anterior:
            periodos[-1] = (periodos[-1][0], hora)
        elif chove:
            periodos.append((hora, hora))
        anterior = chove
    return periodos


def resumo_horas(horas, fmt_temp):
    """Alternativa em texto do gráfico; `horas` é a saída de `modelo.horas_seguintes`."""
    if not horas:
        return "Sem dados para as próximas horas."
    temps = [h[1] for h in horas if h[1] is not None]  # a API pode mandar hora sem medição
    pico = max(horas, key=lambda h: h[2])
    texto = f"Próximas {len(horas)} horas: "
    if temps:
        texto += f"temperatura entre {fmt_temp(min(temps))} e {fmt_temp(max(temps))}. "
    else:
        texto += "sem dados de temperatura. "
    periodos = periodos_de_chuva(horas)
    if not periodos:
        return texto + f"Pouca chance de chuva, no máximo {pico[2]}%."
    trechos = ", ".join(
        f"às {ini}" if ini == fim else f"das {ini} às {fim}" for ini, fim in periodos
    )
    return texto + (
        f"Chance de chuva de {CHUVA_RELEVANTE}% ou mais {trechos}; "
        f"a maior é {pico[2]}%, às {pico[0]}."
    )


def frase_quadro(hora, previsto):
    return f"{hora}, previsão" if previsto else f"{hora}, observado"


def descricao_radar(hora_observada=None, chovendo=None, estado=None):
    """`estado` (carregando, erro) tem prioridade; `chovendo` None = sem informação."""
    if estado:
        return estado
    partes = []
    if chovendo is not None:
        partes.append(
            "Chovendo na cidade agora" if chovendo else "Sem chuva na cidade agora"
        )
        partes[-1] += ", segundo as fontes combinadas."
    if hora_observada:
        partes.append(f"Quadro observado mais recente: {hora_observada}.")
    return " ".join(partes)


def frase_aviso(a):
    return f'Aviso do INMET, severidade {a["severidade"]}: {a["titulo"]}, até {a["fim"]}'


def detalhe_aviso(a):
    partes = [f'Vigente de {a["inicio"]} até {a["fim"]}.']
    for titulo, itens in (("Riscos", a["riscos"]), ("O que fazer", a["instrucoes"])):
        if itens:
            partes.append(f'{titulo}: {" ".join(itens)}')
    return " ".join(partes)


def resumo_avisos(avisos):
    n = len(avisos)
    quantos = "1 aviso oficial" if n == 1 else f"{n} avisos oficiais"
    return f"{quantos} do INMET: " + "; ".join(
        f'{a["severidade"]}, {a["titulo"]}' for a in avisos
    )


def frase_fonte(fonte, dia, texto):
    """`texto` é o da célula da comparação: "31° / 19°", "…" (consultando) ou "—"."""
    if texto == "…":
        valor = "consultando"
    elif " / " in texto:
        maxima, minima = texto.split(" / ")
        valor = f"máxima {maxima}, mínima {minima}"
    else:
        valor = "sem dados"
    return f"{fonte}, {dia}: {valor}"


def frase_resultados(n):
    if not n:
        return "Nenhuma cidade encontrada."
    return "1 cidade encontrada." if n == 1 else f"{n} cidades encontradas."
