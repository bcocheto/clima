"""Peças da tela de previsão. Os blocos de detalhe passam todos por `Bloco` (para um dado novo,
basta uma linha em `DETALHES`); os cartões dos próximos dias, por `bloco_dia`."""
from gi.repository import Gtk

from . import modelo
from .acessibilidade import frase_bloco, frase_dia, nomear
from .codigos import descrever
from .config import cfg


# o texto do cartão é lido de uma vez, pelo nome do FlowBoxChild: os rótulos internos ficam de fora
_MUDO = Gtk.AccessibleRole.PRESENTATION


def rotulo(texto="", classes=(), **kw):
    return Gtk.Label(label=texto, xalign=0, css_classes=list(classes), **kw)


def limpar(container):
    while (filho := container.get_first_child()) is not None:
        container.remove(filho)


# (título, dica, função que tira o texto do valor da resposta da Open-Meteo)
DETALHES = (
    (
        "Sensação térmica",
        "Como a temperatura é sentida pelo corpo, considerando vento e umidade.",
        lambda d: cfg.fmt_temp(d["current"]["apparent_temperature"]),
    ),
    (
        "Umidade",
        "Umidade relativa do ar. Valores altos deixam o calor mais abafado.",
        lambda d: f'{d["current"]["relative_humidity_2m"]:.0f}%',
    ),
    (
        "Vento",
        "Velocidade do vento a 10 metros do solo.",
        lambda d: cfg.fmt_vento(d["current"]["wind_speed_10m"]),
    ),
    (
        "Chance de chuva hoje",
        "Maior probabilidade de chuva em qualquer momento do dia de hoje.",
        lambda d: f'{modelo.dias(d)[0]["chuva"]}%',
    ),
)


class Bloco(Gtk.Box):
    """Cartão com título, valor e dica."""

    def __init__(self, titulo, dica):
        super().__init__(
            orientation=Gtk.Orientation.VERTICAL, spacing=2,
            css_classes=["clima-card"], tooltip_text=dica,
        )
        self._titulo, self._dica = titulo, dica
        self.append(rotulo(titulo, ["clima-meta"], accessible_role=_MUDO))
        self._valor = rotulo(classes=["clima-valor"], accessible_role=_MUDO)
        self.append(self._valor)

    def definir(self, texto):
        self._valor.set_label(texto)
        # o foco do teclado para no FlowBoxChild em volta, então é ele que leva a frase
        nomear(self.get_parent() or self, frase_bloco(self._titulo, texto), self._dica)


class GradeDetalhes(Gtk.FlowBox):
    """Um `Bloco` para cada item de `DETALHES`."""

    def __init__(self):
        super().__init__(
            selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
            min_children_per_line=2, max_children_per_line=4,
            column_spacing=8, row_spacing=8,
        )
        self._blocos = []
        for titulo, dica, valor in DETALHES:
            bloco = Bloco(titulo, dica)
            self.append(bloco)
            self._blocos.append((bloco, valor))

    def mostrar(self, d):
        for bloco, valor in self._blocos:
            bloco.definir(valor(d))


def bloco_dia(i, d):
    """Cartão de um dia, já dentro do FlowBoxChild que recebe o foco."""
    nome, icone = descrever(d["codigo"])
    dica = (
        f'{modelo.nome_dia(i, d["data"]):s} — {nome}\n'
        f'Máxima: {cfg.fmt_temp(d["max"])}  ·  Mínima: {cfg.fmt_temp(d["min"])}\n'
        f'Chance de chuva: {d["chuva"]}%'
    )
    tile = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=4,
        css_classes=["clima-card", "clima-dia"], tooltip_text=dica,
    )
    rot = rotulo(modelo.nome_dia(i, d["data"]), ["heading"], accessible_role=_MUDO)
    rot.set_halign(Gtk.Align.CENTER)
    tile.append(rot)
    tile.append(Gtk.Image(
        icon_name=icone, pixel_size=32, margin_top=2, margin_bottom=2, accessible_role=_MUDO
    ))
    for texto, classe in ((cfg.fmt_temp(d["max"]), "clima-valor"),
                          (cfg.fmt_temp(d["min"]), "clima-meta"),
                          (f'{d["chuva"]}%', "clima-chuva-pct")):
        r = rotulo(texto, [classe], accessible_role=_MUDO)
        r.set_halign(Gtk.Align.CENTER)
        tile.append(r)
    filho = Gtk.FlowBoxChild(child=tile)
    frase = frase_dia(
        modelo.nome_dia(i, d["data"]), cfg.fmt_temp(d["max"]), cfg.fmt_temp(d["min"]), d["chuva"]
    )
    nomear(filho, frase, nome)
    return filho
