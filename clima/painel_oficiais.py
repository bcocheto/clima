"""Seções das fontes oficiais do Brasil: avisos do INMET e comparação entre as previsões.

As funções sem widget (`por_data`, `celula`, `texto_rodape`, `dica_*`) são puras.
"""
from gi.repository import Gtk

from . import modelo
from .acessibilidade import (
    anunciar,
    detalhe_aviso,
    frase_aviso,
    frase_fonte,
    nomear,
    resumo_avisos,
)
from .blocos import limpar, rotulo
from .codigos import descrever
from .config import cfg

_CLASSE_SEVERIDADE = {"Perigo Potencial": "sev-potencial", "Perigo": "sev-perigo",
                      "Grande Perigo": "sev-grande"}


class SecaoAvisos(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.append(rotulo("Avisos oficiais · INMET", ["clima-secao"]))
        self._lista = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.append(self._lista)
        self._mostrado = ()  # o que está na tela; () = nada ainda

    def mostrar(self, ativo, avisos):
        """`avisos`: lista, None enquanto carrega ou False se a consulta falhou."""
        self.set_visible(ativo)
        if not ativo:
            return
        # recriar os cartões sem necessidade tiraria o foco e fecharia o aviso aberto
        atual = list(avisos) if isinstance(avisos, list) else avisos
        if atual == self._mostrado:
            return
        self._mostrado = atual
        limpar(self._lista)
        if avisos is None:
            self._lista.append(_card_simples("Consultando avisos do INMET…"))
        elif avisos is False:
            self._lista.append(
                _card_simples("Não foi possível consultar os avisos do INMET agora.")
            )
            anunciar(self, "Não foi possível consultar os avisos do INMET agora.")
        elif not avisos:
            self._lista.append(_card_simples("Nenhum aviso oficial ativo para esta cidade."))
        else:
            for a in avisos:
                self._lista.append(_card_aviso(a))
            anunciar(self, resumo_avisos(avisos))


def _card_simples(texto):
    card = Gtk.Box(css_classes=["clima-card", "clima-aviso"])
    card.append(rotulo(texto, ["clima-meta"], wrap=True))
    return card


def _card_aviso(a):
    classe = _CLASSE_SEVERIDADE.get(a["severidade"], "sev-potencial")
    cab = Gtk.Box(spacing=10)
    cab.append(rotulo(a["severidade"], ["clima-chip", classe], valign=Gtk.Align.CENTER))
    cab.append(rotulo(a["titulo"], ["heading"], hexpand=True))
    cab.append(rotulo(f'até {a["fim"]}', ["clima-meta"], valign=Gtk.Align.CENTER))

    corpo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=10)
    corpo.append(rotulo(f'Vigente de {a["inicio"]} até {a["fim"]}', ["clima-meta"]))
    for titulo, itens in (("Riscos", a["riscos"]), ("O que fazer", a["instrucoes"])):
        if itens:
            corpo.append(rotulo(titulo, ["clima-secao"]))
            for item in itens:
                corpo.append(rotulo(f"• {item}", wrap=True))
    corpo.append(rotulo("Fonte: INMET", ["clima-meta"], margin_top=4))

    exp = Gtk.Expander(label_widget=cab, child=corpo)
    nomear(exp, frase_aviso(a))  # a severidade em palavras, e não só na cor
    # o corpo não recebe foco: ao abrir, ele é lido
    exp.connect(
        "notify::expanded",
        lambda e, _p: e.get_expanded() and anunciar(e, detalhe_aviso(a)),
    )
    card = Gtk.Box(css_classes=["clima-card", "clima-alerta", classe])
    card.append(exp)
    exp.set_hexpand(True)
    return card


def por_data(lista):
    if lista is None:
        return "carregando"
    if not lista:
        return "indisponivel"
    return {x["data"]: x for x in lista}


def dica_open_meteo(x):
    return f'{descrever(x["codigo"])[0]}\nChance de chuva: {x["chuva"]}%'


def dica_inmet(x):
    u = x["umidade"]
    return (f'{x["resumo"]}\nUmidade: {u[0]}–{u[1]}%\nVento: {x["vento"]}'
            if u[0] is not None else f'{x["resumo"]}\nVento: {x["vento"]}')


def dica_cptec(x):
    return f'{x["resumo"]}\nÍndice UV: {x["uv"]}'


def celula(dados_fonte, data, dica):
    """(texto, dica) de uma fonte num dia; `dados_fonte` vem de `por_data`."""
    x = dados_fonte.get(data) if isinstance(dados_fonte, dict) else None
    if dados_fonte == "carregando":
        return "…", "Consultando…"
    if x is None or x["max"] is None or x["min"] is None:
        return "—", "Sem dados desta fonte para este dia"
    return f'{cfg.fmt_temp(x["max"])} / {cfg.fmt_temp(x["min"])}', dica(x)


def parada_unica(textos):
    """Uma fonte com o mesmo "…" ou "—" em todos os dias é dita de uma vez: o Tab para só na
    primeira célula dela, e não em cada uma para ouvir o mesmo."""
    return len(set(textos)) == 1 and textos[0] in ("…", "—")


def texto_rodape(inmet):
    extra = ""
    if inmet:
        hoje = inmet[0]
        if hoje.get("nascer") and hoje.get("ocaso"):
            extra = f' Sol: nasce {hoje["nascer"]}, põe {hoje["ocaso"]} (INMET).'
    return "Máxima / mínima de cada fonte; passe o mouse para ver o resumo." + extra


class SecaoFontes(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.append(rotulo("Comparar fontes", ["clima-secao"]))
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                       css_classes=["clima-card"])
        self._grade = Gtk.Grid(column_spacing=12, row_spacing=10, column_homogeneous=True)
        card.append(self._grade)
        self._rodape = rotulo(classes=["clima-meta"], wrap=True)
        card.append(self._rodape)
        self.append(card)
        self._mostrado = None
        self._celulas = {}  # (linha, coluna) -> célula que recebe foco

    def mostrar(self, ativo, d, oficiais):
        """`d`: previsão da Open-Meteo; `oficiais`: {"inmet", "cptec"} da cidade."""
        self.set_visible(ativo)
        if not ativo:
            return
        om = {x["data"]: x for x in modelo.dias(d)}
        datas = sorted(om)[:4]
        nomes_dias = [modelo.nome_dia(j, dt) for j, dt in enumerate(datas)]
        linhas = [
            (nome, [celula(dados_fonte, dt, dica) for dt in datas])
            for nome, dados_fonte, dica in (
                ("Open-Meteo", om, dica_open_meteo),
                ("INMET", por_data(oficiais.get("inmet")), dica_inmet),
                ("CPTEC/INPE", por_data(oficiais.get("cptec")), dica_cptec),
            )
        ]
        self._rodape.set_label(texto_rodape(oficiais.get("inmet")))
        if (nomes_dias, linhas) == self._mostrado:  # nada mudou: não mexe no foco
            return
        self._mostrado = (nomes_dias, linhas)

        focada = next((pos for pos, cel in self._celulas.items() if cel.has_focus()), None)
        limpar(self._grade)
        self._celulas = {}

        self._grade.attach(rotulo("Fonte", ["clima-meta"]), 0, 0, 1, 1)
        for j, dia in enumerate(nomes_dias, start=1):
            r = rotulo(dia, ["clima-meta"])
            r.set_halign(Gtk.Align.CENTER)
            self._grade.attach(r, j, 0, 1, 1)

        for i, (nome, celulas) in enumerate(linhas, start=1):
            self._grade.attach(rotulo(nome, ["heading"]), 0, i, 1, 1)
            unica = parada_unica([texto for texto, _tip in celulas])
            for j, (dia, (texto, tip)) in enumerate(zip(nomes_dias, celulas), start=1):
                # GtkLabel e GtkBox não param o Tab em si mesmos; o GtkOverlay para
                cel = Gtk.Overlay(
                    halign=Gtk.Align.CENTER, tooltip_text=tip, focusable=not unica or j == 1,
                    css_classes=["clima-foco"], accessible_role=Gtk.AccessibleRole.GROUP,
                    child=rotulo(
                        texto, ["clima-valor"], accessible_role=Gtk.AccessibleRole.PRESENTATION
                    ),
                )
                if unica and j == 1:
                    todos = f"próximos {len(celulas)} dias"
                    nomear(cel, frase_fonte(nome, todos, texto), "")
                else:
                    nomear(cel, frase_fonte(nome, dia, texto), tip)
                self._grade.attach(cel, j, i, 1, 1)
                self._celulas[i, j] = cel
        if focada in self._celulas:
            alvo = self._celulas[focada]
            (alvo if alvo.get_focusable() else self._celulas[focada[0], 1]).grab_focus()
