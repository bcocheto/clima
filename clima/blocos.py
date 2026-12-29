"""Peças da tela de previsão. Os blocos de detalhe passam todos por `Bloco` (para um dado novo,
basta uma linha em `DETALHES`); os cartões dos próximos dias, por `bloco_dia`."""
import weakref

from gi.repository import Gtk

from . import modelo
from .acessibilidade import frase_bloco, frase_dia, nomear
from .codigos import descrever
from .config import cfg


# o texto do cartão é lido de uma vez, pelo nome do FlowBoxChild: os rótulos internos ficam de fora
_MUDO = Gtk.AccessibleRole.PRESENTATION


def rotulo(texto="", classes=(), **kw):
    return Gtk.Label(label=texto, xalign=0, css_classes=list(classes), **kw)


def fraco(metodo, *fixos):
    """Callback de sinal que não segura o dono do método; recebe `fixos` no lugar dos argumentos.

    Um filho que chama um método da janela (ou um controlador de eventos, do próprio widget) forma
    um ciclo que passa pelas referências do GTK. O coletor do Python não enxerga esse ciclo, e a
    janela ficaria na memória depois de fechada.

    Em troca, alguém precisa guardar o dono: se o objeto Python dele sumir, o callback vira um nada.
    """
    ref = weakref.WeakMethod(metodo)

    def chamar(*recebidos):
        vivo = ref()
        return vivo(*(fixos or recebidos)) if vivo else None

    return chamar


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
        "Velocidade a 10 metros do solo e a direção de onde o vento vem "
        "(N norte, L leste, S sul, O oeste).",
        lambda d: modelo.texto_vento(d, cfg.fmt_vento),
    ),
    (
        "Rajadas",
        "Picos de vento na hora anterior à medição, a 10 metros do solo.",
        lambda d: modelo.texto_rajadas(d, cfg.fmt_vento),
    ),
    (
        "Chance de chuva hoje",
        "Maior probabilidade de chuva em qualquer momento do dia de hoje.",
        lambda d: f'{modelo.dias(d)[0]["chuva"]}%',
    ),
    (
        "Índice UV agora",
        "Radiação ultravioleta, na escala da OMS. A partir de 3, proteja a pele.",
        modelo.texto_uv_agora,
    ),
    (
        "UV máximo hoje",
        "Maior índice ultravioleta previsto para hoje, na escala da OMS.",
        modelo.texto_uv_maximo,
    ),
    (
        "Nascer · pôr do sol",
        "Horários de hoje, no fuso da cidade.",
        modelo.texto_sol,
    ),
    (
        "Ponto de orvalho",
        "Temperatura em que o ar condensa. Acima de uns 20 °C o tempo fica abafado.",
        lambda d: modelo.texto_orvalho(d, cfg.fmt_temp),
    ),
    (
        "Visibilidade",
        "Distância a que se enxerga. Cai com neblina, chuva forte ou fumaça.",
        modelo.texto_visibilidade,
    ),
    (
        "Qualidade do ar",
        "Escala brasileira IQAr (MMA, Conama 506/2024): 0–40 boa, 41–80 moderada, 81–120 ruim, "
        "121–200 muito ruim, acima de 200 péssima.\n"
        "Parcial: considera só as partículas MP2,5 e MP10, média das últimas 24 h.\n"
        "Estimativa do modelo CAMS, não é medição de estação.",
        modelo.texto_qualidade_ar,
    ),
    (
        "MP2,5 · MP10 (µg/m³)",
        "Partículas inaláveis no ar, média das últimas 24 h (estimativa do modelo CAMS).",
        modelo.texto_particulas,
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
        self._quando = "agora"
        self._cabecalho = rotulo(titulo, ["clima-meta"], accessible_role=_MUDO)
        self.append(self._cabecalho)
        self._valor = rotulo(classes=["clima-valor"], accessible_role=_MUDO)
        self.append(self._valor)

    def definir(self, texto):
        self._valor.set_label(texto)
        self._nomear()

    def datar(self, quando):
        """Na tela, o título só perde o "agora": a data da medição aparece no topo dos detalhes."""
        self._quando = quando
        antigo = self._titulo.replace(" agora", "")
        self._cabecalho.set_label(self._titulo if quando == "agora" else antigo)
        self._nomear()

    def _nomear(self):
        # o foco do teclado para no FlowBoxChild em volta, então é ele que leva a frase
        titulo = self._titulo.replace("agora", self._quando)
        nomear(self.get_parent() or self, frase_bloco(titulo, self._valor.get_label()), self._dica)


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

    def datar(self, quando):
        """`quando`: "agora" ou o momento da medição, para quem ouve em vez de ver."""
        nomear(self, f"Detalhes do tempo {quando}")
        for bloco, _valor in self._blocos:
            bloco.datar(quando)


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
