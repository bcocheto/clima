from gi.repository import Adw, GObject, Gtk

from .blocos import fraco
from .config import cfg

TEMPERATURAS = [("C", "Celsius (°C)"), ("F", "Fahrenheit (°F)")]
VENTOS = [("kmh", "Quilômetros por hora (km/h)"), ("mph", "Milhas por hora (mph)"),
          ("ms", "Metros por segundo (m/s)")]
ANTECEDENCIAS = [(30, "30 minutos"), (60, "1 hora"), (120, "2 horas")]
INTERVALOS = [(5, "5 minutos"), (10, "10 minutos"), (30, "30 minutos")]


class Preferencias(Adw.PreferencesDialog):
    """As mudanças valem na hora; `ao_mudar` avisa a janela para redesenhar."""

    def __init__(self, ao_mudar):
        super().__init__(title="Preferências")
        self._ao_mudar = ao_mudar
        definir = fraco(self._set)  # os interruptores não podem segurar o diálogo já fechado
        pagina = Adw.PreferencesPage()

        unidades = Adw.PreferencesGroup(title="Unidades")
        unidades.add(self._combo("Temperatura", "temperatura", TEMPERATURAS))
        unidades.add(self._combo("Vento", "vento", VENTOS))
        pagina.add(unidades)

        alertas = Adw.PreferencesGroup(
            title="Alertas de chuva",
            description="O app confere a previsão enquanto estiver aberto. Para receber avisos com a "
            "janela fechada, ligue o segundo plano, abaixo.",
        )
        ligado = Adw.SwitchRow(
            title="Avisar quando for chover",
            subtitle="Notificação do sistema",
            active=cfg.get("alertas"),
        )
        ligado.connect("notify::active", lambda r, _p: definir("alertas", r.get_active()))
        alertas.add(ligado)
        for linha in (
            self._combo("Avisar com antecedência de", "antecedencia_min", ANTECEDENCIAS),
            self._combo("Atualizar a cada", "intervalo_min", INTERVALOS),
        ):
            ligado.bind_property("active", linha, "sensitive", GObject.BindingFlags.SYNC_CREATE)
            alertas.add(linha)
        pagina.add(alertas)

        oficiais = Adw.PreferencesGroup(
            title="Fontes oficiais (Brasil)",
            description="Valem só para cidades no Brasil. Os avisos novos também geram "
            "notificação quando os alertas estão ligados.",
        )
        br = Adw.SwitchRow(
            title="Avisos e previsões oficiais",
            subtitle="INMET (avisos e previsão) e CPTEC/INPE",
            active=cfg.get("fontes_br"),
        )
        br.connect("notify::active", lambda r, _p: definir("fontes_br", r.get_active()))
        oficiais.add(br)
        pagina.add(oficiais)

        plano = Adw.PreferencesGroup(title="Segundo plano")
        self._segundo = Adw.SwitchRow(
            title="Continuar com a janela fechada",
            subtitle="Segue atualizando e avisando. Para encerrar, abra o app e use Sair (Ctrl+Q)",
        )
        self._iniciar = Adw.SwitchRow(
            title="Iniciar com a sessão", subtitle="Sem abrir a janela",
        )
        self._segundo.bind_property(
            "active", self._iniciar, "sensitive", GObject.BindingFlags.SYNC_CREATE
        )
        self.sincronizar_segundo_plano()
        for linha, chave in ((self._segundo, "segundo_plano"), (self._iniciar, "iniciar_sessao")):
            linha.connect("notify::active", lambda r, _p, k=chave: definir(k, r.get_active()))
            plano.add(linha)
        pagina.add(plano)
        self.add(pagina)

    def sincronizar_segundo_plano(self):
        """Põe os interruptores como está na configuração (o sistema pode recusar o pedido)."""
        self._segundo.set_active(cfg.get("segundo_plano"))
        self._iniciar.set_active(cfg.get("iniciar_sessao"))

    def _combo(self, titulo, chave, opcoes):
        linha = Adw.ComboRow(title=titulo, model=Gtk.StringList.new([t for _, t in opcoes]))
        atual = cfg.get(chave)
        linha.set_selected(next((i for i, (v, _) in enumerate(opcoes) if v == atual), 0))
        definir = fraco(self._set)
        linha.connect(
            "notify::selected", lambda r, _p: definir(chave, opcoes[r.get_selected()][0])
        )
        return linha

    def _set(self, chave, valor):
        if cfg.get(chave) == valor:
            return
        cfg.set(chave, valor)
        self._ao_mudar()
