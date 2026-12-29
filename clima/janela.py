import math
import time

from gi.repository import Adw, Gio, GLib, GObject, Gtk

from . import APP_ID, __version__, alertas, modelo
from .acessibilidade import anunciar, frase_cidade, nomear
from .atualidade import texto_falha, texto_quando
from .blocos import GradeDetalhes, bloco_dia, fraco, rotulo
from .busca import DialogoBusca
from .codigos import ambiente, descrever
from .config import cfg
from .grafico import Grafico
from .painel_oficiais import SecaoAvisos, SecaoFontes
from .prefs import Preferencias
from .radar import DialogoRadar, MiniRadar
from .store import chave


def _marcar(widget, classe, ligada):
    if ligada:
        widget.add_css_class(classe)
    else:
        widget.remove_css_class(classe)


def _chovendo(p):
    """O consenso das fontes sobre estar chovendo agora; None se a previsão `p` não serve mais."""
    if p is None or p.antiga:
        return None
    return p.dados.get("ajuste", {}).get("chovendo")


class Janela(Adw.ApplicationWindow):
    def __init__(self, app, controlador):
        super().__init__(
            application=app, title="Clima", default_width=1000, default_height=720
        )
        self.controlador = controlador
        self._ambiente = None
        self._prefs = None
        self._dialogos = set()  # os que estão abertos; ver `_abrir_dialogo`
        self._linhas = {}  # chave da cidade -> (ícone, temperatura, linha) na barra lateral
        self._estado_anunciado = None  # (estado, chave da cidade) já dito ao leitor de tela
        self._pedido_manual = False  # quem pediu para atualizar espera ouvir o resultado
        self._vencimento = None  # timer de quando uma previsão deixa de valer como "agora"
        self._sinais = [
            controlador.connect("previsao", self._ao_concluir),
            controlador.connect("falha", self._ao_concluir),
            controlador.connect("oficiais", self._ao_receber_oficiais),
        ]
        # `close-request` não serve: com um diálogo aberto, fecha só o diálogo e a janela continua;
        # `destroy` só chega quando some a última referência à janela
        self.connect("unrealize", fraco(self._ao_fechar))

        acao = Gio.SimpleAction.new("preferencias", None)
        acao.connect("activate", fraco(self._abrir_preferencias))
        self.add_action(acao)
        sobre = Gio.SimpleAction.new("sobre", None)
        sobre.connect("activate", fraco(self._mostrar_sobre))
        self.add_action(sobre)
        app.set_accels_for_action("win.preferencias", ["<Ctrl>comma"])

        self._montar()
        self._popular_cidades(0)
        self._armar_vencimento()
        self.connect("notify::is-active", fraco(self._ao_voltar))

    def _ao_fechar(self, *_):
        for s in self._sinais:
            self.controlador.disconnect(s)
        self._sinais = []
        self.controlador.cidade = None
        self._cancelar_vencimento()
        self._dialogos.clear()
        self.mini_radar.parar()

    # ---------- interface ----------
    def _montar(self):
        self.toasts = Adw.ToastOverlay()
        self.split = Adw.OverlaySplitView(
            min_sidebar_width=240, max_sidebar_width=340, sidebar_width_fraction=0.28
        )
        self.toasts.set_child(self.split)
        self.set_content(self.toasts)

        # barra lateral
        sb = Adw.ToolbarView()
        head = Adw.HeaderBar(title_widget=Adw.WindowTitle(title="Cidades", subtitle=""))
        self.btn_adicionar = add = Gtk.Button(
            icon_name="list-add-symbolic", tooltip_text="Adicionar cidade"
        )
        add.connect("clicked", fraco(self._abrir_busca))
        head.pack_start(add)
        menu = Gio.Menu()
        menu.append("Preferências", "win.preferencias")
        menu.append("Sobre o Clima", "win.sobre")
        menu.append("Sair", "app.sair")
        head.pack_end(
            Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                           tooltip_text="Menu")
        )
        sb.add_top_bar(head)
        self.lista = Gtk.ListBox(css_classes=["clima-cidades"])
        self.lista.connect("row-selected", fraco(self._ao_selecionar))
        nomear(self.lista, "Cidades")
        sb.set_content(Gtk.ScrolledWindow(child=self.lista))
        self.split.set_sidebar(sb)

        # conteúdo
        tv = Adw.ToolbarView(extend_content_to_top_edge=True)
        head = Adw.HeaderBar(show_title=False)
        head.add_css_class("flat")
        toggle = Gtk.ToggleButton(
            icon_name="sidebar-show-symbolic", tooltip_text="Mostrar cidades", active=True
        )
        toggle.bind_property(
            "active",
            self.split,
            "show-sidebar",
            GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE,
        )
        head.pack_start(toggle)
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Atualizar")
        refresh.connect("clicked", fraco(self._carregar, True))
        head.pack_end(refresh)
        radar = Gtk.Button(icon_name="weather-showers-symbolic", tooltip_text="Radar de chuva")
        radar.connect("clicked", fraco(self._abrir_radar))
        head.pack_end(radar)
        tv.add_top_bar(head)
        self.faixa = Adw.Banner(button_label="Tentar de novo")
        self.faixa.connect("button-clicked", fraco(self._carregar, True))
        tv.add_top_bar(self.faixa)
        self.faixa.bind_property(  # a margem do topo só reserva espaço para a barra de título
            "revealed", tv, "extend-content-to-top-edge", GObject.BindingFlags.INVERT_BOOLEAN
        )

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(
            Adw.StatusPage(
                icon_name="weather-clear-symbolic",
                title="Nenhuma cidade",
                description="Adicione uma cidade para ver a previsão.",
            ),
            "vazio",
        )
        spinner = Gtk.Spinner(
            spinning=True, width_request=32, height_request=32,
            halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
        )
        nomear(spinner, "Carregando previsão")
        self.stack.add_named(spinner, "carregando")
        tentar = Gtk.Button(
            label="Tentar de novo", halign=Gtk.Align.CENTER, css_classes=["pill", "suggested-action"]
        )
        tentar.connect("clicked", fraco(self._carregar, True))
        self.pagina_erro = Adw.StatusPage(icon_name="network-error-symbolic", child=tentar)
        self.stack.add_named(self.pagina_erro, "erro")
        self.stack.add_named(self._montar_dados(), "dados")
        tv.set_content(self.stack)
        self.split.set_content(tv)

    def _montar_dados(self):
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=10,
            margin_top=56, margin_bottom=24, margin_start=18, margin_end=18,
        )

        # topo: cidade + clima atual (estilo app Clima do Windows)
        self.lbl_cidade = rotulo(classes=["title-2"])
        self.lbl_regiao = rotulo(classes=["clima-meta"])
        box.append(self.lbl_cidade)
        box.append(self.lbl_regiao)
        self.lbl_coleta = rotulo(classes=["clima-meta"])
        box.append(self.lbl_coleta)

        hero = Gtk.Box(spacing=20, margin_top=6, margin_bottom=6)
        self.img_atual = Gtk.Image(pixel_size=112)
        hero.append(self.img_atual)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, spacing=2)
        self.lbl_temp = rotulo(classes=["clima-temp"])
        self.lbl_desc = rotulo(classes=["title-3"])
        chips = Gtk.Box(spacing=6, margin_top=4)
        self.chip_minmax = rotulo(
            classes=["clima-chip"],
            tooltip_text="Temperaturas máxima e mínima previstas para hoje",
        )
        self.chip_sensacao = rotulo(
            classes=["clima-chip"],
            tooltip_text="Como a temperatura é sentida, considerando vento e umidade",
        )
        chips.append(self.chip_minmax)
        chips.append(self.chip_sensacao)
        for w in (self.lbl_temp, self.lbl_desc, chips):
            col.append(w)
        hero.append(col)
        box.append(hero)

        # avisos oficiais (INMET) — só para cidades no Brasil
        self.secao_avisos = SecaoAvisos()
        box.append(self.secao_avisos)

        # aviso de chuva
        self.aviso = Gtk.Box(spacing=10, css_classes=["clima-card", "clima-aviso"])
        self.aviso_icone = Gtk.Image(pixel_size=20, accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self.aviso_texto = rotulo(wrap=True, hexpand=True)
        self.aviso.append(self.aviso_icone)
        self.aviso.append(self.aviso_texto)
        box.append(self.aviso)

        # detalhes em tiles
        self.lbl_medicao = rotulo(classes=["clima-secao"], visible=False)
        box.append(self.lbl_medicao)
        self.detalhes = GradeDetalhes()
        box.append(self.detalhes)

        # próximas horas
        box.append(rotulo("Próximas 24 horas", ["clima-secao"]))
        box.append(rotulo(
            "Linha: temperatura · Barras: chance de chuva · Passe o mouse ou use as setas",
            ["clima-meta"], margin_start=4, wrap=True,
        ))
        card = Gtk.Box(css_classes=["clima-card"])
        self.grafico = Grafico()
        card.append(self.grafico)
        box.append(card)

        # radar (mini, sempre animado) — fica junto das horas, que respondem "vai chover?"
        box.append(rotulo("Radar de chuva", ["clima-secao"]))
        self.mini_radar = MiniRadar(fraco(self._abrir_radar))
        box.append(self.mini_radar)

        # próximos dias
        box.append(rotulo("Próximos 7 dias", ["clima-secao"]))
        self.dias_box = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
            min_children_per_line=2, max_children_per_line=7,
            column_spacing=8, row_spacing=8,
        )
        nomear(self.dias_box, "Próximos 7 dias")
        box.append(self.dias_box)

        # comparação entre fontes — só para cidades no Brasil
        self.secao_fontes = SecaoFontes()
        box.append(self.secao_fontes)

        self.fundo = Gtk.ScrolledWindow(
            child=Adw.Clamp(maximum_size=960, child=box), css_classes=["clima-fundo"]
        )
        return self.fundo

    # ---------- cidades ----------
    def _popular_cidades(self, selecionar):
        while (r := self.lista.get_row_at_index(0)) is not None:
            self.lista.remove(r)
        self._linhas = {}
        for c in self.controlador.store.cidades:
            row = Adw.ActionRow(title=c["nome"], subtitle=c["regiao"], use_markup=False)
            icone = Gtk.Image(
                pixel_size=24, visible=False, accessible_role=Gtk.AccessibleRole.PRESENTATION
            )
            row.add_prefix(icone)
            temp = Gtk.Label(css_classes=["clima-valor", "numeric"])
            row.add_suffix(temp)
            rm = Gtk.Button(
                icon_name="list-remove-symbolic", valign=Gtk.Align.CENTER,
                css_classes=["flat", "circular"], tooltip_text="Remover cidade",
            )
            rm.connect("clicked", fraco(self._remover, c))
            nomear(rm, f'Remover {c["nome"]}')
            row.add_suffix(rm)
            self.lista.append(row)
            self._linhas[chave(c)] = (icone, temp, row)
            self._atualizar_linha(c)
        if self.controlador.store.cidades:
            n = max(0, min(selecionar, len(self.controlador.store.cidades) - 1))
            self.lista.select_row(self.lista.get_row_at_index(n))
        else:
            self.controlador.cidade = None
            self._redesenhar()

    def _atualizar_linha(self, cidade):
        k = chave(cidade)
        p = self.controlador.previsao_de(cidade)
        if k not in self._linhas:
            return
        if p is None:
            self._esvaziar_linha(cidade)  # o que estava lá, se havia, venceu de vez
            return
        try:
            self._preencher_linha(cidade, p)
        except Exception:
            if not self.controlador.descartar_do_disco(cidade):
                raise

    def _esvaziar_linha(self, cidade):
        icone, temp, row = self._linhas[chave(cidade)]
        icone.set_visible(False)
        temp.set_label("")
        row.set_tooltip_text(None)
        nomear(row, descricao=cidade["regiao"])

    def _preencher_linha(self, cidade, p):
        icone, temp, row = self._linhas[chave(cidade)]
        atual = p.dados["current"]
        desc, nome_icone = descrever(atual["weather_code"], bool(atual.get("is_day", 1)))
        icone.set_from_icon_name(nome_icone)
        icone.set_visible(True)
        temp.set_label(cfg.fmt_temp(atual["temperature_2m"]))
        for w in (icone, temp):
            _marcar(w, "clima-antigo", p.antiga)
        quando = texto_quando(p.coletado, time.time()) if p.antiga else "agora"
        row.set_tooltip_text(f'{desc} {quando} em {cidade["nome"]}')
        # a ActionRow liga a descrição ao subtítulo, o que venceria a propriedade
        row.reset_relation(Gtk.AccessibleRelation.DESCRIBED_BY)
        nomear(row, descricao=frase_cidade(
            cidade["regiao"], cfg.fmt_temp(atual["temperature_2m"]), desc, quando
        ))

    def _abrir_radar(self, *_):
        cidade = self.controlador.cidade
        if cidade:
            self._abrir_dialogo(
                DialogoRadar(cidade, _chovendo(self.controlador.previsao_de(cidade)))
            )

    def _abrir_busca(self, *_):
        self._abrir_dialogo(DialogoBusca(fraco(self._adicionar)))

    def _abrir_dialogo(self, dialogo):
        """Mostra o diálogo e o guarda até fechar.

        O GTK só segura a parte dele: sem uma referência no Python, o objeto daqui some com o
        diálogo ainda na tela, e os callbacks feitos com `fraco` deixam de responder.
        """
        self._dialogos.add(dialogo)
        dialogo.connect("closed", fraco(self._ao_fechar_dialogo))
        dialogo.present(self)

    def _ao_fechar_dialogo(self, dialogo):
        self._dialogos.discard(dialogo)
        if dialogo is self._prefs:
            self._prefs = None

    def _adicionar(self, cidade):
        self._popular_cidades(self.controlador.store.adicionar(cidade))  # selecionar já busca

    def _remover(self, cidade):
        self.controlador.remover(cidade)
        self._popular_cidades(0)
        # o botão que tinha o foco sumiu junto com a linha
        (self.lista.get_selected_row() or self.btn_adicionar).grab_focus()
        anunciar(self, f'{cidade["nome"]} removida')

    def _ao_selecionar(self, _lista, row):
        if row is None:
            return
        self.controlador.cidade = self.controlador.store.cidades[row.get_index()]
        self._pedido_manual = False  # era da cidade anterior
        self._carregar()

    # ---------- dados ----------
    def _carregar(self, forcar=False):
        """Mostra o que já se sabe da cidade selecionada e busca de novo se for preciso."""
        cidade = self.controlador.cidade
        if cidade is None:
            return
        if forcar:
            self._pedido_manual = True
            self.mini_radar.esquecer_falha()
        self.controlador.buscar_oficiais(cidade, previsoes=True, forcar=forcar)
        if forcar or self.controlador.vencida(cidade):
            self.controlador.buscar(cidade, forcar=forcar)
        self._redesenhar()

    def _ao_voltar(self, *_):
        """A janela voltou ao foco: depois de uma suspensão, o timer ainda pode demorar a vencer."""
        if self.is_active() and self.controlador.cidade and self.controlador.vencida(
            self.controlador.cidade
        ):
            self._carregar()

    def _cancelar_vencimento(self):
        if self._vencimento is not None:
            GLib.source_remove(self._vencimento)
            self._vencimento = None

    def _armar_vencimento(self):
        """Sem rede pode não haver resultado de busca nenhum na hora em que o "agora" vence."""
        self._cancelar_vencimento()
        prazo = self.controlador.prazo_do_agora()
        if prazo is not None:
            self._vencimento = GLib.timeout_add_seconds(
                math.ceil(prazo) + 1, fraco(self._ao_vencer)
            )

    def _ao_vencer(self):
        self._vencimento = None
        for c in self.controlador.store.cidades:
            self._atualizar_linha(c)
        self._redesenhar()
        self._armar_vencimento()
        return False

    def _redesenhar(self, concluida=False):
        """Escolhe o que mostrar pelo estado do controlador: previsão, espera, erro ou nada.

        `concluida`: foi o resultado de uma busca que pediu o redesenho.
        """
        cidade = self.controlador.cidade
        falha = self.controlador.falhas.get(chave(cidade)) if cidade is not None else None
        if cidade is not None:
            p = self.controlador.previsao_de(cidade)
            if p is not None and self._mostrar_previsao(cidade, p, falha):
                self._anunciar_previsao(cidade, falha, concluida)
                return
        self.faixa.set_revealed(False)
        if cidade is None:
            self.stack.set_visible_child_name("vazio")
        elif falha is None:
            self.stack.set_visible_child_name("carregando")
            self._anunciar_estado(
                ("carregando", chave(cidade)), f'Carregando previsão de {cidade["nome"]}'
            )
        else:
            self.pagina_erro.set_title(texto_falha(falha))
            self.pagina_erro.set_description(
                f'Não foi possível buscar a previsão de {cidade["nome"]}.'
            )
            self.stack.set_visible_child_name("erro")
            self._anunciar_estado(
                ("erro", chave(cidade)),
                f'{texto_falha(falha)}. Não foi possível buscar a previsão de {cidade["nome"]}.',
            )

    def _mostrar_previsao(self, cidade, p, falha):
        """False se era uma previsão gravada em disco que esta versão não sabe mostrar."""
        try:
            self._mostrar(cidade, p)
        except Exception:
            if self.controlador.descartar_do_disco(cidade):
                return False
            raise
        self._mostrar_idade(p, falha)
        return True

    def _anunciar_previsao(self, cidade, falha, concluida):
        """Com a previsão na tela: diz que ela chegou, que foi atualizada a pedido ou que falhou."""
        k = chave(cidade)
        anterior = self._estado_anunciado
        a_pedido = concluida and self._pedido_manual
        if falha is not None:
            if anterior != ("falha", k) or a_pedido:
                self._estado_anunciado = ("falha", k)
                anunciar(self, self.faixa.get_title())
            return
        if anterior == ("falha", k) and not concluida:
            return  # a falha saiu da tela só enquanto se tenta de novo: ainda não foi resolvida
        self._estado_anunciado = ("dados", k)
        if anterior in (("carregando", k), ("erro", k)):
            anunciar(self, f'Previsão de {cidade["nome"]} carregada')
        elif a_pedido:
            anunciar(self, f'Previsão de {cidade["nome"]} atualizada')

    def _anunciar_estado(self, estado, texto):
        """Anuncia ao leitor de tela só quando o estado muda, não a cada redesenho."""
        if self._estado_anunciado != estado:
            self._estado_anunciado = estado
            anunciar(self, texto)

    def _mostrar(self, cidade, p):
        d = p.dados
        atual = d["current"]
        dia = bool(atual.get("is_day", 1))
        desc, icone = descrever(atual["weather_code"], dia)
        dias = modelo.dias(d)

        # fundo conforme o tempo
        novo = ambiente(atual["weather_code"], dia)
        if novo != self._ambiente:
            if self._ambiente:
                self.fundo.remove_css_class(self._ambiente)
            self.fundo.add_css_class(novo)
            self._ambiente = novo

        self.lbl_cidade.set_label(cidade["nome"])
        self.lbl_regiao.set_label(cidade["regiao"])
        self.img_atual.set_from_icon_name(icone)
        self.img_atual.set_tooltip_text(desc)
        self.lbl_temp.set_label(cfg.fmt_temp(atual["temperature_2m"]))
        self.lbl_desc.set_label(desc)
        fontes_aj = d.get("ajuste", {}).get("fontes")
        self.lbl_desc.set_tooltip_text(
            "Ajustado por consenso: " + ", ".join(fontes_aj) if fontes_aj else None
        )
        self.chip_minmax.set_label(
            f'Máx {cfg.fmt_temp(dias[0]["max"])} · Mín {cfg.fmt_temp(dias[0]["min"])}'
        )
        self.chip_sensacao.set_label(f'Sensação {cfg.fmt_temp(atual["apparent_temperature"])}')

        self.detalhes.mostrar(d)

        minutos = modelo.chuva_em_minutos(d, janela_min=cfg.get("antecedencia_min"))
        self.aviso_texto.set_label(alertas.texto_chuva(minutos, cfg.texto_janela()))
        self.aviso_icone.set_from_icon_name(
            "weather-showers-symbolic" if minutos is not None else "weather-clear-symbolic"
        )
        if minutos is not None:
            self.aviso.add_css_class("chuva")
        else:
            self.aviso.remove_css_class("chuva")

        self.grafico.set_horas(modelo.horas_seguintes(d))
        self.mini_radar.definir_cidade(cidade, _chovendo(p))

        foco = self.get_focus()  # recriar os cartões não pode tirar o foco de quem navega neles
        focado = foco.get_index() if foco and foco.get_parent() is self.dias_box else None
        self.dias_box.remove_all()
        for i, dia_d in enumerate(dias):
            self.dias_box.append(bloco_dia(i, dia_d))
        if focado is not None and (filho := self.dias_box.get_child_at_index(focado)):
            filho.grab_focus()

        self.stack.set_visible_child_name("dados")
        self._mostrar_oficiais()

    def _mostrar_idade(self, p, falha):
        """Diz de quando é a previsão; antiga, ela deixa de ser apresentada como o tempo de agora."""
        quando = texto_quando(p.coletado, time.time())
        atualizando = p.antiga and falha is None
        self.lbl_coleta.set_label(f"Atualizado {quando}" + (" · atualizando…" if atualizando else ""))
        self.faixa.set_title(
            f"{texto_falha(falha)}. Mostrando a previsão atualizada {quando}." if falha else ""
        )
        self.faixa.set_revealed(falha is not None)

        for w in (self.img_atual, self.lbl_temp):
            _marcar(w, "clima-antigo", p.antiga)
        medido = quando if p.antiga else "agora"
        nomear(self.lbl_temp, f"Temperatura {medido}: {self.lbl_temp.get_label()}")
        self.detalhes.datar(medido)
        self.lbl_medicao.set_visible(p.antiga)
        if p.antiga:
            self.lbl_desc.set_label(f"{self.lbl_desc.get_label()}, {quando}")
            self.lbl_medicao.set_label(f"Condições medidas {quando}")
            self.aviso_texto.set_label("Sem dados recentes para dizer se vai chover nas próximas horas")
            self.aviso_icone.set_from_icon_name("dialog-question-symbolic")
            self.aviso.remove_css_class("chuva")

    # ---------- sobre ----------
    def _mostrar_sobre(self, *_):
        d = Adw.AboutDialog(
            application_name="Clima",
            application_icon=APP_ID,
            developer_name="Breno Cocheto",
            version=__version__,
            website="https://github.com/bcocheto/clima",
            issue_url="https://github.com/bcocheto/clima/issues",
            license_type=Gtk.License.GPL_3_0,
            copyright="© 2026 Breno Cocheto",
            comments="Previsão do tempo com avisos oficiais no Brasil.",
        )
        d.add_link("Dados meteorológicos: Open-Meteo.com", "https://open-meteo.com/")
        d.add_legal_section(
            "Fontes de dados",
            None,
            Gtk.License.CUSTOM,
            'Dados meteorológicos de <a href="https://open-meteo.com/">Open-Meteo.com</a> '
            '(licença <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>).\n\n'
            "Qualidade do ar: dados CAMS ENSEMBLE e previsão global do CAMS (Copernicus "
            'Atmosphere Monitoring Service), via <a href="https://open-meteo.com/">'
            "Open-Meteo.com</a>; o índice é calculado pelo app.\n\n"
            "Para cidades no Brasil: avisos, previsões e estações do INMET, previsão do CPTEC/INPE "
            "(via BrasilAPI) e códigos de município do IBGE.\n\n"
            'Nome da cidade em "Usar minha localização": Nominatim, dados © colaboradores do '
            '<a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> (licença ODbL).',
        )
        d.present(self)

    # ---------- preferências ----------
    def _abrir_preferencias(self, *_):
        self._prefs = Preferencias(fraco(self._ao_mudar_config))
        self._abrir_dialogo(self._prefs)

    def segundo_plano_recusado(self, texto):
        """O app desfez a preferência porque o sistema não a permitiu."""
        aviso = Adw.Toast(title=texto)
        if self._prefs:
            self._prefs.sincronizar_segundo_plano()
            self._prefs.add_toast(aviso)
        else:
            self.toasts.add_toast(aviso)

    def _ao_mudar_config(self):
        for c in self.controlador.store.cidades:
            self._atualizar_linha(c)
        self._redesenhar()
        self.controlador.ao_mudar_config()
        self.get_application().acertar_segundo_plano()

    # ---------- sinais do controlador ----------
    def _ao_concluir(self, _controlador, cidade, *_dados):
        """Uma busca deu certo ou falhou."""
        self._atualizar_linha(cidade)  # na falha, a previsão que estava lá pode ter ficado antiga
        if self.controlador.selecionada(cidade):
            self._redesenhar(concluida=True)
            self._pedido_manual = False
        self._armar_vencimento()

    def _ao_receber_oficiais(self, _controlador, cidade):
        if self.controlador.selecionada(cidade):
            self._mostrar_oficiais()

    def _mostrar_oficiais(self):
        cidade = self.controlador.cidade
        ativas = cidade is not None and self.controlador.fontes_ativas(cidade)
        p = self.controlador.previsao_de(cidade) if cidade is not None else None
        d = p.dados if p else None
        oficiais = self.controlador.oficiais.get(chave(cidade), {}) if cidade is not None else {}
        self.secao_avisos.mostrar(ativas, oficiais.get("avisos"))
        self.secao_fontes.mostrar(ativas and d is not None, d, oficiais)
