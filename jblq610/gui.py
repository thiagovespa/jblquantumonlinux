"""Interface gráfica do jblq610 (GTK 4 / libadwaita)."""
import queue
import sys
import threading
import time

try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk
except (ImportError, ValueError):
    sys.exit("A interface precisa de: sudo apt install python3-gi gir1.2-adw-1")

from . import audio, nucleo as n

APP_ID = "io.github.thiagovespa.jblq610"

NIVEIS_SIDETONE = (("Desligado", "off"), ("Baixo", "baixo"), ("Médio", "medio"), ("Alto", "alto"))
TEMPOS = (("Nunca", "off"), ("30 minutos", "30"), ("1 hora", "60"), ("2 horas", "120"))
NIVEIS_RUIDO = (("Desligada", "off"), ("Baixa", "baixo"), ("Média", "medio"), ("Alta", "alto"),
                ("Máxima", "maximo"))
NIVEIS_GATE = (("Desligado", "off"), ("Baixo", "baixo"), ("Médio", "medio"), ("Alto", "alto"))
EFEITOS = (("Sólido", "solido"), ("Respirar", "respirar"), ("Onda", "onda"), ("Glitch", "glitch"))
NOMES_EQ = {"flat": "Flat", "bass-boost": "Bass Boost", "cinematic": "Cinematic", "fps": "FPS",
            "moba": "MOBA", "rpg": "RPG", "ln3-immersion": "LN3 Immersion", "ln3-thrill": "LN3 Thrill",
            "cs2": "CS2", "lol": "LoL", "dota2": "Dota 2", "fortnite": "Fortnite",
            "valorant": "Valorant", "wow": "WoW", "pubg": "PUBG", "gta5": "GTA 5",
            "apex": "Apex Legends", "overwatch2": "Overwatch 2", "tarkov": "Escape from Tarkov"}
NOMES_MIC = {"natural": "Natural", "bright": "Bright", "powerful": "Powerful"}
NOMES_LUZ = {"survival": "Sound Is Survival", "dystopia": "Dystopia", "sniper": "Sniper",
             "spectrum": "Spectrum"}


class Fila:
    """Executa tarefas bloqueantes em ordem, fora da thread da interface."""

    def __init__(self, ao_falhar):
        self.q = queue.Queue()
        self.ao_falhar = ao_falhar
        threading.Thread(target=self._loop, daemon=True).start()

    def __call__(self, tarefa, depois=None):
        self.q.put((tarefa, depois))

    def _loop(self):
        while True:
            tarefa, depois = self.q.get()
            try:
                r = tarefa()
            except (n.Erro, OSError) as e:
                GLib.idle_add(self.ao_falhar, str(e))
            except Exception as e:  # uma falha inesperada não pode matar a fila
                GLib.idle_add(self.ao_falhar, f"{type(e).__name__}: {e}")
            else:
                if depois:
                    GLib.idle_add(depois, r)


def linha_combo(titulo, itens, ao_mudar, subtitulo=""):
    c = Adw.ComboRow(title=titulo, subtitle=subtitulo, model=Gtk.StringList.new([t for t, _ in itens]))
    c.valores = [v for _, v in itens]
    c.connect("notify::selected", lambda c, _: ao_mudar(c.valores[c.get_selected()])
              if c.get_selected() < len(c.valores) else None)
    return c


def botao(texto, ao_clicar, **kw):
    b = Gtk.Button(label=texto, valign=Gtk.Align.CENTER, **kw)
    b.connect("clicked", lambda *_: ao_clicar())
    return b


class Equalizador(Adw.PreferencesGroup):
    """Interruptor, preset e controles deslizantes de um EQ."""

    def __init__(self, titulo, descricao, bandas, presets, nomes, ao_mudar):
        super().__init__(title=titulo, description=descricao)
        self.presets, self.ao_mudar, self.trava, self.espera = presets, ao_mudar, False, 0
        self.liga = Adw.SwitchRow(title="Ativar equalizador")
        self.liga.connect("notify::active", self._mudou)
        self.add(self.liga)
        self.combo = linha_combo("Preset", [(nomes[p], p) for p in presets] + [("Personalizado", "custom")],
                                 self._preset)
        self.add(self.combo)
        caixa = Gtk.Box(homogeneous=True, margin_top=12, margin_bottom=12, margin_start=6, margin_end=6)
        self.escalas, self.rotulos = [], []
        for f in bandas:
            nome = f"{f} Hz" if f < 1000 else f"{f // 1000} kHz"
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            valor = Gtk.Label(css_classes=["caption", "numeric"])
            e = Gtk.Scale(orientation=Gtk.Orientation.VERTICAL, inverted=True, height_request=170,
                          halign=Gtk.Align.CENTER,
                          adjustment=Gtk.Adjustment(lower=-12, upper=12, step_increment=1, page_increment=3))
            e.set_round_digits(0)
            e.add_mark(0, Gtk.PositionType.LEFT, None)
            e.update_property([Gtk.AccessibleProperty.LABEL], [f"Ganho em {nome}, dB"])
            e.connect("value-changed", self._deslizou)
            for w in (valor, e, Gtk.Label(label=nome.replace(" Hz", "").replace(" kHz", "k"),
                                          css_classes=["caption", "dim-label"])):
                col.append(w)
            self.escalas.append(e)
            self.rotulos.append(valor)
            caixa.append(col)
        self.add(Adw.PreferencesRow(child=caixa, activatable=False, focusable=False))
        self.mostrar(None)

    def mostrar(self, eq):
        self.trava = True
        self.liga.set_active(eq is not None)
        if eq:
            v = self.combo.valores
            self.combo.set_selected(v.index(eq["preset"]) if eq["preset"] in v else len(v) - 1)
            self._por_ganhos(eq["ganhos"])
        self._rotular()
        self.trava = False

    def _por_ganhos(self, ganhos):
        for e, g in zip(self.escalas, ganhos):
            e.set_value(g)

    def _rotular(self):
        for e, r in zip(self.escalas, self.rotulos):
            r.set_label(f"{round(e.get_value()):+d}" if round(e.get_value()) else "0")
        for w in [self.combo, *self.escalas]:
            w.set_sensitive(self.liga.get_active())

    def _preset(self, nome):
        if not self.trava and nome != "custom":
            self.trava = True
            self._por_ganhos(self.presets[nome])
            self.trava = False
            self._mudou()

    def _deslizou(self, *_):
        if not self.trava:
            self.trava = True
            self.combo.set_selected(len(self.combo.valores) - 1)
            self.trava = False
            self._mudou()

    def _mudou(self, *_):
        self._rotular()
        if self.trava:
            return
        if self.espera:
            GLib.source_remove(self.espera)
        self.espera = GLib.timeout_add(150, self._enviar)

    def _enviar(self):
        self.espera = 0
        self.ao_mudar({"preset": self.combo.valores[self.combo.get_selected()],
                       "ganhos": [round(e.get_value()) for e in self.escalas]}
                      if self.liga.get_active() else None)
        return GLib.SOURCE_REMOVE


class Janela(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="JBL Quantum 610", default_width=700, default_height=760,
                         width_request=360, height_request=480)
        self.trava = True
        self.fechada = threading.Event()
        self.connect("close-request", lambda *_: self.fechada.set())
        self.hid, self.som = Fila(self.falhou_hid), Fila(self.falhou_som)

        self.pilha = Adw.ViewStack()
        for nome, titulo, icone, pagina in (
                ("headset", "Headset", "audio-headphones-symbolic", self._pagina_headset()),
                ("som", "Som", "audio-speakers-symbolic", self._pagina_som()),
                ("mic", "Microfone", "audio-input-microphone-symbolic", self._pagina_mic()),
                ("luzes", "Luzes", "display-brightness-symbolic", self._pagina_luzes())):
            self.pilha.add_titled_with_icon(pagina, nome, titulo, icone)

        topo = Adw.ViewSwitcher(stack=self.pilha, policy=Adw.ViewSwitcherPolicy.WIDE)
        barra = Adw.HeaderBar(title_widget=topo)
        rodape = Adw.ViewSwitcherBar(stack=self.pilha)
        self.faixa = Adw.Banner(title="Procurando o dongle…", revealed=True)
        self.avisos = Adw.ToastOverlay(child=self.pilha)
        visao = Adw.ToolbarView(content=self.avisos)
        visao.add_top_bar(barra)
        visao.add_top_bar(self.faixa)
        visao.add_bottom_bar(rodape)
        self.set_content(visao)
        estreito = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 620sp"))
        estreito.add_setter(barra, "title-widget", GObject.Value(Gtk.Widget, None))
        estreito.add_setter(rodape, "reveal", True)
        self.add_breakpoint(estreito)

        self.mostrar_headset(None, None)
        self.mostrar_audio(audio.ler_estado())
        self.trava = False
        threading.Thread(target=self._vigiar, daemon=True).start()

    # ------------------------------------------------------------- páginas

    def _pagina_headset(self):
        p = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(title="Estado")
        self.info = {}
        for chave, titulo in (("bateria", "Bateria"), ("mic", "Microfone"), ("dial", "Dial Game/Chat"),
                              ("fw", "Firmware")):
            self.info[chave] = Adw.ActionRow(title=titulo)
            self.info[chave].valor = Gtk.Label(css_classes=["dim-label", "numeric"])
            self.info[chave].add_suffix(self.info[chave].valor)
            g.add(self.info[chave])
        self.nivel = Gtk.LevelBar(max_value=100, width_request=110, valign=Gtk.Align.CENTER)
        self.nivel.update_property([Gtk.AccessibleProperty.LABEL], ["Bateria"])
        self.info["bateria"].add_suffix(self.nivel)
        p.add(g)
        g = Adw.PreferencesGroup(title="Ajustes")
        self.sidetone = linha_combo("Sidetone", NIVEIS_SIDETONE, lambda v: self.mudar_hid(
            n.SIDETONE_SET, n.SIDETONE_GET, n.SIDETONES[v], "sidetone"), "Ouvir a própria voz no fone")
        self.auto_off = linha_combo("Desligar sozinho após", TEMPOS, lambda v: self.mudar_hid(
            n.TIMER, n.TIMER, n.TIMERS[v], "auto-off"))
        g.add(self.sidetone)
        g.add(self.auto_off)
        p.add(g)
        self.so_ligado = [g]
        return p

    def _pagina_som(self):
        p = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(title="Surround", description=(
            "Simula caixas 7.1 em volta da cabeça. Equivalente livre ao QuantumSURROUND, não o "
            "algoritmo da JBL ou da DTS. No jogo, escolha áudio 7.1."))
        self.surround = Adw.SwitchRow(title="Surround 7.1 virtual")
        self.surround.connect("notify::active",
                              lambda s, _: self.mudar_audio(surround=s.get_active()))
        g.add(self.surround)
        linha = Adw.ActionRow(title="Testar as caixas", subtitle="Um ruído dá a volta na sua cabeça")
        self.b_surround = botao("Testar", lambda: self._testar(self.b_surround, audio.testar_surround))
        linha.add_suffix(self.b_surround)
        g.add(linha)
        p.add(g)
        self.eq = Equalizador("Equalizador", "Presets do QuantumENGINE.", audio.BANDAS, audio.PRESETS_EQ,
                              NOMES_EQ, lambda v: self.mudar_audio(eq=v))
        p.add(self.eq)
        return p

    def _pagina_mic(self):
        p = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(title="Ruído", description=(
            "Os aplicativos precisam usar o microfone “JBL Quantum 610 (Microfone)”. Ele vira o padrão "
            "ao ligar um efeito."))
        self.ruido = linha_combo("Redução de ruído", NIVEIS_RUIDO, lambda v: self.mudar_audio(reducao=v),
                                 "Atenua teclado, ventilador e chiado")
        self.gate = linha_combo("Noise gate", NIVEIS_GATE, lambda v: self.mudar_audio(gate=v),
                                "Corta o som quando você não fala")
        g.add(self.ruido)
        g.add(self.gate)
        self.l_mic = Adw.ActionRow(title="Testar o microfone", subtitle="Grava 5 segundos e toca de volta")
        self.b_mic = botao("Gravar", self._testar_mic)
        self.l_mic.add_suffix(self.b_mic)
        g.add(self.l_mic)
        p.add(g)
        self.mic_eq = Equalizador("Equalizador do microfone", "Presets do QuantumENGINE.", audio.BANDAS_MIC,
                                  audio.PRESETS_MIC, NOMES_MIC, lambda v: self.mudar_audio(mic_eq=v))
        p.add(self.mic_eq)
        return p

    def _pagina_luzes(self):
        p = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(title="Logos")
        self.luz = Adw.SwitchRow(title="Luzes acesas")
        self.luz.connect("notify::active", lambda s, _: self.mudar_hid(
            n.LUZ_SET, n.LUZ_GET, int(s.get_active()), "luz"))
        g.add(self.luz)
        p.add(g)
        self.so_ligado.append(g)

        g = Adw.PreferencesGroup(title="Animações de fábrica")
        for chave, nome in NOMES_LUZ.items():
            linha = Adw.ActionRow(title=nome)
            linha.add_suffix(botao("Aplicar", lambda c=chave: self.pintar(*n.PRESETS_LUZ[c])))
            g.add(linha)
        p.add(g)
        self.so_ligado.append(g)

        g = Adw.PreferencesGroup(title="Personalizar", description="O headset não informa as cores atuais.")
        linha = Adw.ActionRow(title="Cores", subtitle=f"De 1 a {n.MAX_CORES}")
        self.cores = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        linha.add_suffix(self.cores)
        self.b_menos = botao("", lambda: self._n_cores(-1), css_classes=["flat"])
        self.b_mais = botao("", lambda: self._n_cores(1), css_classes=["flat"])
        for b, icone, dica in ((self.b_menos, "list-remove-symbolic", "Remover cor"),
                               (self.b_mais, "list-add-symbolic", "Adicionar cor")):
            b.set_icon_name(icone)
            b.set_tooltip_text(dica)
            linha.add_suffix(b)
        g.add(linha)
        self.efeito = linha_combo("Efeito", EFEITOS, lambda v: None)
        g.add(self.efeito)
        linha = Adw.ActionRow(title="Enviar ao headset")
        linha.add_suffix(botao("Aplicar", self._pintar_cores, css_classes=["suggested-action"]))
        g.add(linha)
        p.add(g)
        self.so_ligado.append(g)
        self._n_cores(1)
        return p

    # --------------------------------------------------------------- ações

    def avisar(self, texto):
        self.avisos.add_toast(Adw.Toast(title=GLib.markup_escape_text(texto), timeout=6))

    def falhou_hid(self, texto):
        self.avisar(texto)
        self.hid(self._ler_headset, lambda r: self.mostrar_headset(*r))

    def falhou_som(self, texto):
        self.avisar(texto)
        self.mostrar_audio(audio.ler_estado())
        self.b_mic.set_sensitive(True)

    def mudar_hid(self, rid_set, rid_get, valor, nome):
        def tarefa():
            with n.Headset() as h:
                h.escrever_e_conferir(rid_set, rid_get, valor, nome)
        if not self.trava:
            self.hid(tarefa)

    def mudar_audio(self, **campos):
        if not self.trava:
            self.som(lambda: audio.mudar(**campos), self.mostrar_testes)

    def pintar(self, velocidade, frames):
        def tarefa():
            with n.Headset() as h:
                n.aplicar_luz(h, velocidade, frames)
        self.hid(tarefa, lambda _: self.avisar("Luzes atualizadas."))

    def _n_cores(self, delta):
        lista = list(self.cores)
        if delta < 0 and len(lista) > 1:
            self.cores.remove(lista[-1])
        elif delta > 0 and len(lista) < n.MAX_CORES:
            c = Gdk.RGBA()
            c.parse(("#ff5a00", "#0066ff", "#00d060", "#d000ff", "#ffd000")[len(lista)])
            b = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False, title="Cor do logo"), rgba=c)
            b.update_property([Gtk.AccessibleProperty.LABEL], [f"Cor {len(lista) + 1}"])
            self.cores.append(b)
        total = len(list(self.cores))
        self.b_menos.set_sensitive(total > 1)
        self.b_mais.set_sensitive(total < n.MAX_CORES)

    def _pintar_cores(self):
        cores = [tuple(round(v * 255) for v in (c.red, c.green, c.blue))
                 for c in (b.get_rgba() for b in self.cores)]
        self.pintar(100, n.quadros(cores, n.EFEITOS[self.efeito.valores[self.efeito.get_selected()]]))

    def _testar(self, b, tarefa):
        b.set_sensitive(False)
        self.som(tarefa, lambda _: self.mostrar_testes(audio.ler_estado()))

    def _testar_mic(self):
        sub = self.l_mic.get_subtitle()
        self.l_mic.set_subtitle("Fale agora…")

        def tarefa():
            try:
                audio.testar_mic(ao_tocar=lambda: GLib.idle_add(self.l_mic.set_subtitle, "Tocando…"))
            finally:
                GLib.idle_add(self.l_mic.set_subtitle, sub)
        self._testar(self.b_mic, tarefa)

    # -------------------------------------------------------------- estado

    @staticmethod
    def _ler_headset():
        try:
            with n.Headset() as h:
                return n.ler_estado(h), None
        except (n.Erro, OSError) as e:
            return None, str(e)

    def _vigiar(self):
        """Thread que relê o estado a cada evento do headset ou a cada 30 s."""
        while not self.fechada.is_set():
            e, erro = self._ler_headset()
            GLib.idle_add(self.mostrar_headset, e, erro)
            if e is None:
                self.fechada.wait(2)
                continue
            try:
                with n.Headset() as h:
                    fim = time.monotonic() + 30
                    while time.monotonic() < fim and not self.fechada.is_set():
                        if next(h.eventos(1), None):
                            for _ in h.eventos(0.15):  # agrupa rajadas, como girar o dial
                                pass
                            break
            except (n.Erro, OSError):
                self.fechada.wait(1)

    def mostrar_headset(self, e, erro):
        antes, self.trava = self.trava, True
        ligado = bool(e and e["conectado"])
        self.faixa.set_title(erro or "O headset está desligado ou fora de alcance." if not ligado else "")
        self.faixa.set_revealed(not ligado and (e is not None or erro is not None))
        for g in self.so_ligado:
            g.set_sensitive(ligado)
        e = e or {}

        def por(chave, texto):
            self.info[chave].valor.set_label(texto if texto is not None else "—")
        bat = e.get("bateria")
        por("bateria", None if bat is None else f"{bat}%")
        self.info["bateria"].set_subtitle("No cabo USB deste computador" if e.get("cabo_usb_neste_pc") else "")
        self.nivel.set_visible(bat is not None)
        self.nivel.set_value(bat or 0)
        por("mic", {True: "Ativo", False: "Mudo"}.get(e.get("microfone_ativo")))
        d = e.get("balanco")
        por("dial", None if d is None else "Centro" if d == 8 else
            f"{abs(d - 8)} de 8 para {'Game' if d > 8 else 'Chat'}")
        por("fw", e.get("firmware_dongle"))
        if ligado:
            if e["sidetone"] in self.sidetone.valores:
                self.sidetone.set_selected(self.sidetone.valores.index(e["sidetone"]))
            t = {0: "off", 30: "30", 60: "60", 120: "120"}.get(e["auto_off_min"])
            self.auto_off.set_selected(self.auto_off.valores.index(t) if t else Gtk.INVALID_LIST_POSITION)
            self.luz.set_active(bool(e["luz"]))
        self.trava = antes

    def mostrar_audio(self, e):
        antes, self.trava = self.trava, True
        self.surround.set_active(e["surround"])
        self.eq.mostrar(e["eq"])
        self.ruido.set_selected(self.ruido.valores.index(e["reducao"]))
        self.gate.set_selected(self.gate.valores.index(e["gate"]))
        self.mic_eq.mostrar(e["mic_eq"])
        self.mostrar_testes(e)
        self.trava = antes

    def mostrar_testes(self, e):
        self.b_surround.set_sensitive(e["surround"])
        self.b_mic.set_sensitive(e["reducao"] != "off" or e["gate"] != "off" or e["mic_eq"] is not None)


class Aplicativo(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self):
        (self.get_active_window() or Janela(self)).present()


def main():
    GLib.set_application_name("JBL Quantum 610")
    return Aplicativo().run(sys.argv[:1])
