"""Atualização dos dados: cache, timer, buscas em thread e notificações.

Não conhece a interface (só GLib, GObject e Gio): pertence ao `App`, e a janela assina os sinais.
"""
import threading
import time

from gi.repository import Gio, GLib, GObject

from . import alertas, fontes, observacao
from .config import cfg
from .store import Store, chave
from .tarefas import em_thread, main_thread


class Controlador(GObject.Object):
    __gsignals__ = {
        # (cidade, dados): chegou uma previsão da atualização periódica
        "previsao": (GObject.SignalFlags.RUN_FIRST, None, (object, object)),
        # (cidade): mudaram os avisos ou as previsões oficiais dela
        "oficiais": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, notificar, store=None):
        """`notificar(id, Gio.Notification)`: normalmente `Gio.Application.send_notification`."""
        super().__init__()
        self._notificar = notificar
        self.store = store or Store()
        self.cidade = None  # a que está na tela; None = nenhuma (ou sem janela)
        self.dados = {}  # cache por chave da cidade
        self.oficiais = {}  # chave da cidade -> {"avisos", "inmet", "cptec"} (None/ausente = carregando, False = falhou)
        self._avisados = set()  # chaves das cidades com o alerta de chuva já enviado
        self._avisos_vistos = {}  # chave -> ids de avisos já conhecidos
        self._oficiais_t = {}  # quando as previsões oficiais foram pedidas
        self._avisos_cache = (0, [])
        self._lock = threading.Lock()
        self._timer = None
        self._fontes_br = cfg.get("fontes_br")  # para notar quando a preferência muda

    # ---------- timer ----------
    def iniciar(self):
        """Liga a atualização periódica e faz a primeira busca de todas as cidades."""
        self._armar_timer()
        GLib.timeout_add_seconds(1, lambda: (self.buscar_todas(), False)[1])

    def _armar_timer(self):
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add_seconds(cfg.get("intervalo_min") * 60, self._tick)

    def _tick(self):
        self.buscar_todas()
        return True

    def ao_mudar_config(self):
        self._armar_timer()
        if self.cidade is not None:
            self.buscar_oficiais(self.cidade)
        if cfg.get("fontes_br") != self._fontes_br:  # a estação do INMET entra ou sai do "agora"
            self._fontes_br = cfg.get("fontes_br")
            self.buscar_todas()

    # ---------- previsão ----------
    def _guardar(self, cidade, d):
        """Único ponto em que uma previsão entra no cache."""
        self.dados[chave(cidade)] = d

    def _baixar(self, cidade):
        oficial = cidade if self.fontes_ativas(cidade) else None
        return observacao.previsao_refinada(cidade["lat"], cidade["lon"], oficial)

    def buscar(self, cidade, ok, erro):
        """Busca pedida pela tela: responde em `ok(dados)` ou `erro(exceção)` e não notifica."""
        def recebido(d):
            self._guardar(cidade, d)
            ok(d)

        em_thread(lambda: self._baixar(cidade), recebido, erro)

    def buscar_todas(self):
        """Atualização em segundo plano: falhas são ignoradas e a chuva próxima gera notificação."""
        cidades = list(self.store.cidades)

        def trabalho():
            for c in cidades:
                try:
                    d = self._baixar(c)
                except Exception:
                    continue
                main_thread(self._ao_receber, c, d)

        threading.Thread(target=trabalho, daemon=True).start()

    def _acompanhada(self, cidade):
        """False se a cidade foi removida enquanto a busca corria."""
        k = chave(cidade)
        return any(chave(c) == k for c in self.store.cidades)

    def selecionada(self, cidade):
        return self.cidade is not None and chave(self.cidade) == chave(cidade)

    def _ao_receber(self, cidade, d):
        if not self._acompanhada(cidade):
            return
        self._guardar(cidade, d)
        self.emit("previsao", cidade, d)
        self._avisar_chuva(cidade, d)
        self.buscar_oficiais(cidade, previsoes=self.selecionada(cidade))

    def _avisar_chuva(self, cidade, d):
        k = chave(cidade)
        minutos, avisado = alertas.decidir_chuva(
            d, k in self._avisados, cfg.get("alertas"), cfg.get("antecedencia_min")
        )
        if avisado:
            self._avisados.add(k)
        else:
            self._avisados.discard(k)
        if minutos is None:
            return
        n = Gio.Notification.new(f"Chuva em {cidade['nome']}")
        n.set_body(alertas.texto_chuva(minutos, cfg.texto_janela()) + ".")
        n.set_icon(Gio.ThemedIcon.new("weather-showers-symbolic"))
        self._notificar(f"chuva-{k}", n)

    # ---------- fontes oficiais (Brasil) ----------
    def fontes_ativas(self, cidade):
        return bool(cfg.get("fontes_br")) and fontes.no_brasil(cidade)

    def _avisos_todos(self):
        """Lista de avisos do INMET; baixada no máximo a cada 5 min e compartilhada."""
        with self._lock:
            t, lista = self._avisos_cache
            if time.time() - t < 300:
                return lista
            lista = fontes.baixar_avisos()
            self._avisos_cache = (time.time(), lista)
            return lista

    def buscar_oficiais(self, cidade, previsoes=True, forcar=False):
        if not self.fontes_ativas(cidade):
            return
        k = chave(cidade)
        agora = time.time()
        previsoes = previsoes and (forcar or agora - self._oficiais_t.get(k, 0) > 1800)
        if previsoes:
            self._oficiais_t[k] = agora

        def trabalho():
            main_thread(self._ao_receber_oficiais, cidade, self._baixar_oficiais(cidade, previsoes))

        threading.Thread(target=trabalho, daemon=True).start()

    def _baixar_oficiais(self, cidade, previsoes):
        res = {}
        try:
            res["ibge"] = fontes.achar_ibge(cidade)
        except Exception:
            res["ibge"] = None
        try:
            res["avisos"] = fontes.avisos_da_cidade(self._avisos_todos(), cidade, res["ibge"])
        except Exception:
            res["avisos"] = False
        if previsoes:
            try:
                res["inmet"] = fontes.previsao_inmet(res["ibge"]) if res["ibge"] else []
            except Exception:
                res["inmet"] = False
            try:
                r = fontes.previsao_cptec(cidade)
                res["cptec_id"], res["cptec"] = r if r else (None, [])
            except Exception:
                res["cptec"] = False
        return res

    def _ao_receber_oficiais(self, cidade, res):
        if not self._acompanhada(cidade):
            return
        k = chave(cidade)
        mudou = False
        for campo, valor in (("ibge", res.get("ibge")), ("cptec", res.get("cptec_id"))):
            if valor and cidade.get(campo) != valor:
                cidade[campo] = valor
                mudou = True
        if mudou:
            self.store.salvar()
        of = self.oficiais.setdefault(k, {})
        for campo in ("avisos", "inmet", "cptec"):
            if campo in res:
                of[campo] = res[campo]

        avisos = res.get("avisos")
        if isinstance(avisos, list):
            novos, self._avisos_vistos[k] = alertas.decidir_avisos(
                avisos, self._avisos_vistos.get(k), cfg.get("alertas")
            )
            for a in novos:
                self._notificar_aviso(cidade, a)

        self.emit("oficiais", cidade)

    def _notificar_aviso(self, cidade, aviso):
        n = Gio.Notification.new(f"Aviso do INMET em {cidade['nome']}")
        n.set_body(f"{aviso['titulo']} — {aviso['severidade']} (até {aviso['fim']}).")
        n.set_icon(Gio.ThemedIcon.new("weather-severe-alert-symbolic"))
        self._notificar(f"aviso-{chave(cidade)}-{aviso['id']}", n)
