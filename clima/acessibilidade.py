"""Textos para leitor de tela e os atalhos para aplicá-los nos widgets.

As funções de texto são puras (testáveis sem display); só `nomear` e `anunciar` tocam em widget.
"""
from gi.repository import GLib, Gtk

ESPERA_ANUNCIO_MS = 300  # do `map` da janela até o leitor de tela conhecê-la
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


class _Fila:
    """Anúncios de uma janela. Os feitos antes de o leitor de tela conhecê-la esperam aqui."""

    def __init__(self, janela):
        self.pronta = False
        self.espera = {}  # widget -> texto; um novo substitui o anterior, que já não vale
        if janela.get_mapped():
            self._agendar(janela)
        else:
            janela.connect("map", self._agendar)

    def _agendar(self, janela):
        if not self.pronta:
            GLib.timeout_add(ESPERA_ANUNCIO_MS, self._soltar, janela)

    def _soltar(self, janela):
        self.pronta = True
        textos, self.espera = self.espera.values(), {}
        for texto in textos:
            _falar(janela, texto)
        return False


def _falar(janela, texto):
    if janela.get_mapped():  # pode ter sido fechada nesse meio-tempo
        janela.announce(texto, Gtk.AccessibleAnnouncementPriority.MEDIUM)


def anunciar(widget, texto):
    """Pede ao leitor de tela que fale `texto`; None só cancela o que `widget` tinha na espera.

    Quem anuncia é a janela: o GTK descarta em silêncio o anúncio de um widget que o leitor de tela
    ainda não visitou, mesmo na tela. Sem efeito se o widget não está em uma janela.
    """
    janela = widget.get_root()
    if janela is None:
        return
    fila = getattr(janela, "_fila_de_anuncios", None)
    if fila is None:
        fila = janela._fila_de_anuncios = _Fila(janela)
    if fila.pronta:
        if texto:
            _falar(janela, texto)
        return
    fila.espera.pop(widget, None)
    if texto:
        fila.espera[widget] = texto


# ---------- textos ----------
def frase_bloco(titulo, valor):
    return f"{titulo}: {valor}"


def frase_dia(dia, maxima, minima, chuva):
    return f"{dia}: máxima {maxima}, mínima {minima}, chuva {chuva}%"


def frase_cidade(regiao, temperatura, condicao, quando="agora"):
    """`quando`: "agora" ou o momento da medição, como em "ontem às 14:05"."""
    tempo = f"{quando.capitalize()}: {temperatura}, {condicao}"
    return f"{regiao}. {tempo}" if regiao else tempo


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
