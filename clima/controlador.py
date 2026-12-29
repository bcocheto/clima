"""Atualização dos dados: cache (memória e disco), timer, buscas em thread e notificações.

Não conhece a interface (só GLib, GObject e Gio): pertence ao `App`, e a janela assina os sinais.
"""
import threading
import time

from gi.repository import Gio, GLib, GObject

from . import alertas, atualidade, fontes, modelo, observacao
from .cache import Cache
from .config import cfg
from .store import Store, chave
from .tarefas import main_thread

RECENTE_S = 60  # não repete a busca de uma cidade que acabou de ser atualizada
RECUO_S = (60, 120, 300, 600, 1800)  # esperas entre tentativas depois de uma falha (login sem rede)
FOLGA_CHUVA_S = 30 * 60  # chuva que começa até isto depois do fim previsto é a mesma
EPISODIO_S = 3 * 3600  # o alcance do minutely_15: um fim previsto além disso não é confiável
AVISO_ESQUECER_S = 30 * 86400  # avisos do INMET duram dias; depois disso o id sai do disco


class Controlador(GObject.Object):
    __gsignals__ = {
        # (cidade, dados): chegou uma previsão nova
        "previsao": (GObject.SignalFlags.RUN_FIRST, None, (object, object)),
        # (cidade): a busca da previsão falhou; o erro fica em `falhas`
        "falha": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # (cidade): mudaram os avisos ou as previsões oficiais dela
        "oficiais": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, notificar, store=None, cache=None):
        """`notificar(id, Gio.Notification)`: normalmente `Gio.Application.send_notification`."""
        super().__init__()
        self._notificar = notificar
        self.store = store or Store()
        self._cache = cache or Cache()
        self.cidade = None  # a que está na tela; None = nenhuma (ou sem janela)
        self.dados = {}  # chave da cidade -> última previsão, como veio
        self.coletas = {}  # chave -> quando ela foi coletada
        self.falhas = {}  # chave -> erro da última busca (some quando uma busca dá certo)
        self.oficiais = {}  # chave da cidade -> {"avisos", "inmet", "cptec"} (None/ausente = carregando, False = falhou)
        self._do_disco = set()  # chaves cuja previsão ainda é a que estava gravada
        # chave -> fim previsto da chuva já avisada; chave -> {id do aviso: quando surgiu}
        self._avisados, self._avisos_vistos = self._cache.ler_alertas()
        self._lock_buscas = threading.Lock()  # separado: `_lock` fica preso durante um download
        self._em_curso = {}  # chave -> se a busca em andamento usa as fontes oficiais
        self._oficiais_t = {}  # quando as previsões oficiais foram pedidas
        self._avisos_cache = (0, [])
        self._lock = threading.Lock()
        self._timer = None
        self._retentativa = None  # timer da nova tentativa, um só para todas as cidades
        self._rodada = 0  # quantas tentativas já foram feitas desde que tudo deu certo
        self._fontes_br = cfg.get("fontes_br")  # para notar quando a preferência muda
        self._carregar_do_disco()

    def _carregar_do_disco(self):
        chaves = [chave(c) for c in self.store.cidades]
        self._cache.manter_so(chaves)
        for k in chaves:
            guardada = self._cache.ler_previsao(k)
            if guardada:
                self.dados[k], self.coletas[k] = guardada
                self._do_disco.add(k)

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
        self._cancelar_retentativa()  # esta rodada já tenta todas
        self.buscar_todas()
        return True

    def _agendar_retentativa(self):
        """Depois de uma falha, tenta antes do intervalo normal, com recuo crescente."""
        if self._retentativa is not None or self._rodada >= len(RECUO_S):
            return
        espera = RECUO_S[self._rodada]
        if espera < cfg.get("intervalo_min") * 60:
            self._retentativa = GLib.timeout_add_seconds(espera, self._tentar_de_novo)

    def _tentar_de_novo(self):
        self._retentativa = None
        self._rodada += 1
        # sem passar por `buscar`: a falha continua na tela até uma busca dar certo
        # `forcar`: a que falhou logo depois de ter sido atualizada ficaria sem outra tentativa
        self._buscar([c for c in self.store.cidades if chave(c) in self.falhas], forcar=True)
        return False

    def _cancelar_retentativa(self):
        if self._retentativa is not None:
            GLib.source_remove(self._retentativa)
            self._retentativa = None

    def _sem_falhas(self):
        if not self.falhas:
            self._cancelar_retentativa()
            self._rodada = 0

    def ao_mudar_config(self):
        self._armar_timer()
        if self.cidade is not None:
            self.buscar_oficiais(self.cidade)
        if cfg.get("fontes_br") != self._fontes_br:  # a estação do INMET entra ou sai do "agora"
            self._fontes_br = cfg.get("fontes_br")
            self.buscar_todas(forcar=True)

    # ---------- cidades ----------
    def remover(self, cidade):
        """Tira a cidade da lista e apaga o que foi guardado dela, na memória e no disco."""
        self.store.remover(cidade)
        k = chave(cidade)
        self._esquecer_previsao(k)
        for d in (self.falhas, self.oficiais, self._oficiais_t):
            d.pop(k, None)
        if [d.pop(k, None) for d in (self._avisados, self._avisos_vistos)] != [None, None]:
            self._gravar_alertas()
        self._sem_falhas()

    # ---------- previsão ----------
    def _guardar(self, cidade, d):
        """Único ponto em que uma previsão da rede entra no cache."""
        k = chave(cidade)
        ar = self.dados.get(k, {}).get("ar")
        if d.get("ar") is None and ar:  # falha passageira não apaga a série que já se tinha
            d["ar"] = ar
        self.dados[k], self.coletas[k] = d, time.time()
        self._do_disco.discard(k)
        self._cache.gravar_previsao(k, d, self.coletas[k])

    def _esquecer_previsao(self, k):
        self.dados.pop(k, None)
        self.coletas.pop(k, None)
        self._do_disco.discard(k)
        self._cache.apagar_previsao(k)

    def previsao_de(self, cidade):
        """`atualidade.Previsao` da cidade vista de agora, ou None se não há nada que sirva."""
        k = chave(cidade)
        if k not in self.dados:
            return None
        try:
            return atualidade.ler(self.dados[k], self.coletas[k], time.time())
        except Exception:
            if self.descartar_do_disco(cidade):
                return None
            raise

    def descartar_do_disco(self, cidade):
        """Joga fora uma previsão gravada que a tela não soube mostrar (outra versão do app, por
        exemplo) e busca outra. Devolve False se ela veio da rede: aí o erro é do app."""
        k = chave(cidade)
        if k not in self._do_disco:
            return False
        self._esquecer_previsao(k)
        self.buscar(cidade)
        return True

    def _idade(self, k):
        """Segundos desde a coleta; infinito sem coleta ou com o relógio atrasado depois dela."""
        idade = time.time() - self.coletas.get(k, float("-inf"))
        return idade if idade >= 0 else float("inf")

    def vencida(self, cidade):
        """True se já passou o intervalo de atualização (ou se não há previsão)."""
        return self._idade(chave(cidade)) >= cfg.get("intervalo_min") * 60

    def prazo_do_agora(self):
        """Segundos até a próxima previsão deixar de valer como "agora"; None se nenhuma vale."""
        prazos = [atualidade.IDADE_MAX_AGORA_S - self._idade(k) for k in self.coletas]
        return min((p for p in prazos if p >= 0), default=None)

    def _baixar(self, cidade, oficiais):
        return observacao.previsao_refinada(
            cidade["lat"], cidade["lon"], cidade if oficiais else None
        )

    def _reservar(self, cidade, forcar):
        """False se a cidade já está sendo buscada ou, sem `forcar`, acabou de ser."""
        k = chave(cidade)
        with self._lock_buscas:
            if k in self._em_curso or (not forcar and self._idade(k) < RECENTE_S):
                return False
            self._em_curso[k] = self.fontes_ativas(cidade)
            return True

    def _liberar(self, cidade):
        with self._lock_buscas:
            return self._em_curso.pop(chave(cidade), None)

    def _buscar(self, cidades, forcar):
        """Uma thread para a lista; o resultado de cada cidade sai em `previsao` ou `falha`."""
        def trabalho():
            for c in cidades:
                if not self._reservar(c, forcar):
                    continue
                try:
                    d = self._baixar(c, self._em_curso[chave(c)])
                except Exception as e:
                    main_thread(self._ao_falhar, c, e)
                else:
                    main_thread(self._ao_receber, c, d)

        threading.Thread(target=trabalho, daemon=True).start()

    def buscar(self, cidade, forcar=False):
        """Busca pedida pela tela: some com a falha anterior enquanto tenta de novo."""
        self.falhas.pop(chave(cidade), None)
        self._buscar([cidade], forcar)

    def buscar_todas(self, forcar=False):
        self._buscar(list(self.store.cidades), forcar)

    def _acompanhada(self, cidade):
        """False se a cidade foi removida enquanto a busca corria."""
        k = chave(cidade)
        return any(chave(c) == k for c in self.store.cidades)

    def selecionada(self, cidade):
        return self.cidade is not None and chave(self.cidade) == chave(cidade)

    def _ao_falhar(self, cidade, erro):
        self._liberar(cidade)
        if self._acompanhada(cidade):
            self.falhas[chave(cidade)] = erro
            self._agendar_retentativa()
            self.emit("falha", cidade)

    def _ao_receber(self, cidade, d):
        usou_oficiais = self._liberar(cidade)
        if not self._acompanhada(cidade):
            return
        self._guardar(cidade, d)
        self.falhas.pop(chave(cidade), None)
        self._sem_falhas()
        self.emit("previsao", cidade, d)
        self._avisar_chuva(cidade, d)
        self.buscar_oficiais(cidade, previsoes=self.selecionada(cidade))
        if usou_oficiais is not None and usou_oficiais != self.fontes_ativas(cidade):
            self._buscar([cidade], forcar=True)  # a preferência mudou durante a busca

    def _avisar_chuva(self, cidade, d):
        if not cfg.get("alertas"):
            return
        k, agora = chave(cidade), time.time()
        antecedencia = cfg.get("antecedencia_min")
        inicio = modelo.chuva_em_minutos(d, janela_min=antecedencia)
        ja_avisado = inicio is not None and self._mesma_chuva(k, agora, agora + inicio * 60)
        minutos, avisado = alertas.decidir_chuva(d, ja_avisado, True, antecedencia)
        if avisado:
            fim = modelo.fim_da_chuva(d, inicio, FOLGA_CHUVA_S / 60)
            anterior = self._avisados[k] if ja_avisado else 0  # previsão que encurta e volta
            self._avisados[k] = max(anterior, agora + fim * 60)
            self._gravar_alertas()
        elif self._avisados.pop(k, None) is not None:
            self._gravar_alertas()
        if minutos is None:
            return
        n = Gio.Notification.new(f"Chuva em {cidade['nome']}")
        n.set_body(alertas.texto_chuva(minutos, cfg.texto_janela()) + ".")
        n.set_icon(Gio.ThemedIcon.new("weather-showers-symbolic"))
        self._notificar(f"chuva-{k}", n)

    def _mesma_chuva(self, k, agora, inicio):
        """A chuva que começa em `inicio` é a que já foi avisada?"""
        fim = self._avisados.get(k)
        if fim is None or fim - agora > EPISODIO_S:  # nada avisado, ou relógio alterado
            return False
        return inicio <= fim + FOLGA_CHUVA_S

    def _gravar_alertas(self):
        self._cache.gravar_alertas(self._avisados, self._avisos_vistos)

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
        if res.get("inmet") is False or res.get("cptec") is False:
            self._oficiais_t.pop(k, None)  # tenta de novo na próxima atualização, não em 30 min

        avisos = res.get("avisos")
        if isinstance(avisos, list):
            novos = self._registrar_avisos(k, avisos)
            for a in novos:
                self._notificar_aviso(cidade, a)

        self.emit("oficiais", cidade)

    def _registrar_avisos(self, k, avisos):
        """Anota os avisos conhecidos da cidade e devolve os que devem gerar notificação."""
        vistos, agora = self._avisos_vistos.get(k), time.time()
        novos, ids = alertas.decidir_avisos(
            avisos, None if vistos is None else set(vistos), cfg.get("alertas")
        )
        ativos = {a["id"] for a in avisos}
        atual = {i: (vistos or {}).get(i, agora) for i in ids}
        atual = {i: t for i, t in atual.items() if i in ativos or agora - t < AVISO_ESQUECER_S}
        if atual != vistos:
            self._avisos_vistos[k] = atual
            self._gravar_alertas()
        return novos

    def _notificar_aviso(self, cidade, aviso):
        n = Gio.Notification.new(f"Aviso do INMET em {cidade['nome']}")
        n.set_body(f"{aviso['titulo']} — {aviso['severidade']} (até {aviso['fim']}).")
        n.set_icon(Gio.ThemedIcon.new("weather-severe-alert-symbolic"))
        self._notificar(f"aviso-{chave(cidade)}-{aviso['id']}", n)
