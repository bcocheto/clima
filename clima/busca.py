from gi.repository import Adw, Gio, GLib, Gtk

from . import api, localizacao
from .acessibilidade import anunciar, frase_resultados, nomear
from .blocos import fraco


class DialogoBusca(Adw.Dialog):
    """Pesquisa de cidades (geocoding Open-Meteo) ou a cidade onde o usuário está."""

    def __init__(self, ao_escolher):
        super().__init__(title="Adicionar cidade", content_width=420, content_height=480)
        self._ao_escolher = ao_escolher
        self._resultados = []
        self._debounce = None
        self._consulta = ""
        self._localizando = None  # Gio.Cancellable enquanto busca a localização
        self.connect("closed", fraco(self._cancelar_localizacao))

        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=12,
            margin_top=12, margin_bottom=12, margin_start=12, margin_end=12,
        )
        self.entrada = Gtk.SearchEntry(placeholder_text="Nome da cidade")
        self.entrada.connect("search-changed", fraco(self._ao_digitar))
        nomear(self.entrada, "Nome da cidade")
        # o campo consome o Esc; sem isto o diálogo não fecharia pelo teclado
        self.entrada.connect("stop-search", fraco(self._ao_desistir))
        box.append(self.entrada)

        self.btn_local = Gtk.Button(
            child=Adw.ButtonContent(
                icon_name="find-location-symbolic", label="Usar minha localização"
            ),
            visible=localizacao.disponivel(),
        )
        self.btn_local.connect("clicked", fraco(self._ao_localizar))
        box.append(self.btn_local)

        self.status = Gtk.Label(css_classes=["dim-label"], wrap=True)
        box.append(self.status)

        self.lista = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self.lista.connect("row-activated", fraco(self._ao_ativar))
        nomear(self.lista, "Resultados da busca")
        box.append(Gtk.ScrolledWindow(child=self.lista, vexpand=True))
        tv.set_content(box)
        self.set_child(tv)
        self.set_focus(self.entrada)

    def _ao_desistir(self, *_):
        self.close()

    def _ao_digitar(self, entrada):
        self._cancelar_localizacao()
        if self._debounce:
            GLib.source_remove(self._debounce)
        self._debounce = GLib.timeout_add(400, self._buscar)

    def _buscar(self):
        self._debounce = None
        texto = self.entrada.get_text().strip()
        self._consulta = texto
        if len(texto) < 2:
            self._limpar()
            self.status.set_label("")
            return False
        self.status.set_label("Buscando…")
        anunciar(self, "Buscando…")

        import threading

        def run():
            try:
                res = api.buscar_cidades(texto)
            except Exception as e:
                erro = str(e)  # o Python apaga `e` ao sair do except, antes de a lambda rodar
                GLib.idle_add(lambda: (self._mostrar(texto, [], erro), False)[1])
                return
            GLib.idle_add(lambda: (self._mostrar(texto, res, None), False)[1])

        threading.Thread(target=run, daemon=True).start()
        return False

    # ---------- localização ----------
    def _cancelar_localizacao(self, *_):
        if self._localizando:
            self._localizando.cancel()
            self._localizando = None
            self.btn_local.set_sensitive(True)

    def _ao_localizar(self, *_):
        if self._debounce:
            GLib.source_remove(self._debounce)
            self._debounce = None
        self._consulta = None  # descarta resposta atrasada da busca por nome
        self._limpar()
        self._localizando = cancelavel = Gio.Cancellable()
        self.btn_local.set_sensitive(False)
        self.status.set_label("Buscando sua localização…")
        anunciar(self, "Buscando sua localização…")

        def terminar(cidade, erro):
            if cancelavel.is_cancelled():  # fechou o diálogo ou voltou a digitar
                return
            self._cancelar_localizacao()
            if erro:
                self.status.set_label(str(erro))
                anunciar(self, str(erro))
                return
            self._ao_escolher(cidade)
            self.close()

        def nomear(lat, lon):
            import threading

            def run():
                cidade = erro = None
                try:
                    cidade = localizacao.cidade_em(lat, lon)
                except Exception as e:
                    erro = e
                GLib.idle_add(lambda: (terminar(cidade, erro), False)[1])

            threading.Thread(target=run, daemon=True).start()

        localizacao.obter_coordenadas(nomear, lambda e: terminar(None, e), cancelavel)

    # ---------- resultados ----------
    def _limpar(self):
        self._resultados = []
        while (r := self.lista.get_row_at_index(0)) is not None:
            self.lista.remove(r)

    def _mostrar(self, texto, resultados, erro):
        if texto != self._consulta:  # resposta atrasada
            return
        self._limpar()
        self._resultados = resultados
        for c in resultados:
            self.lista.append(
                Adw.ActionRow(
                    title=c["nome"], subtitle=c["regiao"], activatable=True, use_markup=False
                )
            )
        if erro:
            self.status.set_label(f"Falha na busca: {erro}")
            anunciar(self, f"Falha na busca: {erro}")
        else:
            self.status.set_label("" if resultados else "Nenhuma cidade encontrada.")
            anunciar(self, frase_resultados(len(resultados)))

    def _ao_ativar(self, _lista, row):
        self._ao_escolher(self._resultados[row.get_index()])
        self.close()
