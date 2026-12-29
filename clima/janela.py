from gi.repository import Adw, Gio, GObject, Gtk

from . import APP_ID, __version__, alertas, modelo
from .acessibilidade import anunciar, frase_cidade, nomear
from .blocos import GradeDetalhes, bloco_dia, rotulo
from .busca import DialogoBusca
from .codigos import ambiente, descrever
from .config import cfg
from .grafico import Grafico
from .painel_oficiais import SecaoAvisos, SecaoFontes
from .prefs import Preferencias
from .radar import DialogoRadar, MiniRadar
from .store import chave


class Janela(Adw.ApplicationWindow):
    def __init__(self, app, controlador):
        super().__init__(
            application=app, title="Clima", default_width=1000, default_height=720
        )
        self.controlador = controlador
        self._ambiente = None
        self._linhas = {}  # chave da cidade -> (ícone, temperatura) na barra lateral
        self._sinais = [
            controlador.connect("previsao", self._ao_receber),
            controlador.connect("oficiais", self._ao_receber_oficiais),
        ]
        # `close-request` não serve: com um diálogo aberto, fecha só o diálogo e a janela continua;
        # `destroy` só chega quando some a última referência à janela
        self.connect("unrealize", self._ao_fechar)

        acao = Gio.SimpleAction.new("preferencias", None)
        acao.connect("activate", lambda *_: Preferencias(self._ao_mudar_config).present(self))
        self.add_action(acao)
        sobre = Gio.SimpleAction.new("sobre", None)
        sobre.connect("activate", lambda *_: self._mostrar_sobre())
        self.add_action(sobre)
        app.set_accels_for_action("win.preferencias", ["<Ctrl>comma"])

        self._montar()
        self._popular_cidades(0)

    def _ao_fechar(self, *_):
        for s in self._sinais:
            self.controlador.disconnect(s)
        self._sinais = []
        self.controlador.cidade = None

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
        add.connect("clicked", self._abrir_busca)
        head.pack_start(add)
        menu = Gio.Menu()
        menu.append("Preferências", "win.preferencias")
        menu.append("Sobre o Clima", "win.sobre")
        head.pack_end(
            Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                           tooltip_text="Menu")
        )
        sb.add_top_bar(head)
        self.lista = Gtk.ListBox(css_classes=["clima-cidades"])
        self.lista.connect("row-selected", self._ao_selecionar)
        nomear(self.lista, "Cidades")
        sb.set_content(Gtk.ScrolledWindow(child=self.lista))
        self.split.set_sidebar(sb)

        # conteúdo
        tv = Adw.ToolbarView(extend_content_to_top_edge=True)
        head = Adw.HeaderBar(show_title=False)
        head.add_css_class("flat")
        toggle = Gtk.ToggleButton(
            icon_name="view-sidebar-start-symbolic", tooltip_text="Mostrar cidades", active=True
        )
        toggle.bind_property(
            "active",
            self.split,
            "show-sidebar",
            GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE,
        )
        head.pack_start(toggle)
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Atualizar")
        refresh.connect("clicked", lambda *_: self._carregar(forcar=True))
        head.pack_end(refresh)
        radar = Gtk.Button(icon_name="weather-showers-symbolic", tooltip_text="Radar de chuva")
        radar.connect("clicked", self._abrir_radar)
        head.pack_end(radar)
        tv.add_top_bar(head)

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
        self.detalhes = GradeDetalhes()
        nomear(self.detalhes, "Detalhes do tempo agora")
        box.append(self.detalhes)

        # próximas horas
        box.append(rotulo("Próximas 24 horas", ["clima-secao"]))
        box.append(rotulo(
            "Linha: temperatura · Barras: chance de chuva · Passe o mouse sobre uma hora",
            ["clima-meta"], margin_start=4,
        ))
        card = Gtk.Box(css_classes=["clima-card"])
        self.grafico = Grafico()
        card.append(self.grafico)
        box.append(card)

        # radar (mini, sempre animado) — fica junto das horas, que respondem "vai chover?"
        box.append(rotulo("Radar de chuva", ["clima-secao"]))
        self.mini_radar = MiniRadar(lambda c, chovendo: DialogoRadar(c, chovendo).present(self))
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
            rm.connect("clicked", lambda _b, c=c: self._remover(c))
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
            self.stack.set_visible_child_name("vazio")

    def _atualizar_linha(self, cidade):
        k = chave(cidade)
        if k not in self._linhas or k not in self.controlador.dados:
            return
        icone, temp, row = self._linhas[k]
        atual = self.controlador.dados[k]["current"]
        desc, nome_icone = descrever(atual["weather_code"], bool(atual.get("is_day", 1)))
        icone.set_from_icon_name(nome_icone)
        icone.set_visible(True)
        temp.set_label(cfg.fmt_temp(atual["temperature_2m"]))
        row.set_tooltip_text(f'{desc} agora em {cidade["nome"]}')
        # a ActionRow liga a descrição ao subtítulo, o que venceria a propriedade
        row.reset_relation(Gtk.AccessibleRelation.DESCRIBED_BY)
        nomear(row, descricao=frase_cidade(
            cidade["regiao"], cfg.fmt_temp(atual["temperature_2m"]), desc
        ))

    def _abrir_radar(self, *_):
        if self.controlador.cidade:
            d = self.controlador.dados.get(chave(self.controlador.cidade), {})
            chovendo = d.get("ajuste", {}).get("chovendo")
            DialogoRadar(self.controlador.cidade, chovendo).present(self)

    def _abrir_busca(self, *_):
        DialogoBusca(self._adicionar).present(self)

    def _adicionar(self, cidade):
        self._popular_cidades(self.controlador.store.adicionar(cidade))
        self.controlador.buscar_todas()

    def _remover(self, cidade):
        self.controlador.store.remover(cidade)
        self._popular_cidades(0)
        # o botão que tinha o foco sumiu junto com a linha
        (self.lista.get_selected_row() or self.btn_adicionar).grab_focus()
        anunciar(self, f'{cidade["nome"]} removida')

    def _ao_selecionar(self, _lista, row):
        if row is None:
            return
        self.controlador.cidade = self.controlador.store.cidades[row.get_index()]
        self._carregar()

    # ---------- dados ----------
    def _carregar(self, forcar=False):
        cidade = self.controlador.cidade
        if cidade is None:
            return
        k = chave(cidade)
        self.controlador.buscar_oficiais(cidade, previsoes=True, forcar=forcar)
        if k in self.controlador.dados and not forcar:
            self._mostrar(cidade, self.controlador.dados[k])
            return
        esperando = k not in self.controlador.dados
        if esperando:
            self.stack.set_visible_child_name("carregando")
            anunciar(self, f'Carregando previsão de {cidade["nome"]}')

        def ok(d):
            self._atualizar_linha(cidade)
            if self.controlador.cidade is cidade:
                self._mostrar(cidade, d)
                if esperando or forcar:
                    estado = "carregada" if esperando else "atualizada"
                    anunciar(self, f'Previsão de {cidade["nome"]} {estado}')

        def erro(e):
            self.toasts.add_toast(Adw.Toast(title=f"Falha ao buscar previsão: {e}"))
            if self.controlador.cidade is cidade and k in self.controlador.dados:
                self._mostrar(cidade, self.controlador.dados[k])

        self.controlador.buscar(cidade, ok, erro)

    def _mostrar(self, cidade, d):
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
        nomear(self.lbl_temp, f'Temperatura agora: {cfg.fmt_temp(atual["temperature_2m"])}')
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
        self.mini_radar.definir_cidade(cidade, d.get("ajuste", {}).get("chovendo"))

        foco = self.get_focus()  # recriar os cartões não pode tirar o foco de quem navega neles
        focado = foco.get_index() if foco and foco.get_parent() is self.dias_box else None
        self.dias_box.remove_all()
        for i, dia_d in enumerate(dias):
            self.dias_box.append(bloco_dia(i, dia_d))
        if focado is not None and (filho := self.dias_box.get_child_at_index(focado)):
            filho.grab_focus()

        self.stack.set_visible_child_name("dados")
        self._mostrar_oficiais()

    # ---------- sobre ----------
    def _mostrar_sobre(self):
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
            "Para cidades no Brasil: avisos, previsões e estações do INMET, previsão do CPTEC/INPE "
            "(via BrasilAPI) e códigos de município do IBGE.\n\n"
            'Nome da cidade em "Usar minha localização": Nominatim, dados © colaboradores do '
            '<a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> (licença ODbL).',
        )
        d.present(self)

    # ---------- preferências ----------
    def _ao_mudar_config(self):
        for c in self.controlador.store.cidades:
            self._atualizar_linha(c)
        cidade, dados = self.controlador.cidade, self.controlador.dados
        if cidade is not None and chave(cidade) in dados:
            self._mostrar(cidade, dados[chave(cidade)])
        self.controlador.ao_mudar_config()

    # ---------- sinais do controlador ----------
    def _ao_receber(self, _controlador, cidade, d):
        self._atualizar_linha(cidade)
        if self.controlador.selecionada(cidade):
            self._mostrar(self.controlador.cidade, d)

    def _ao_receber_oficiais(self, _controlador, cidade):
        if self.controlador.selecionada(cidade):
            self._mostrar_oficiais()

    def _mostrar_oficiais(self):
        cidade = self.controlador.cidade
        ativas = cidade is not None and self.controlador.fontes_ativas(cidade)
        k = chave(cidade) if cidade is not None else None
        d = self.controlador.dados.get(k)
        oficiais = self.controlador.oficiais.get(k, {})
        self.secao_avisos.mostrar(ativas, oficiais.get("avisos"))
        self.secao_fontes.mostrar(ativas and d is not None, d, oficiais)
