"""Efeitos de áudio do jblq610: EQ, surround e microfone, via PipeWire.

No Windows estes efeitos rodam no QuantumENGINE, não no headset. Aqui viram
dispositivos virtuais carregados por filter-chain.service. Os valores de EQ,
gate, ângulos e correção de driver são os do QuantumENGINE 2.8.6; o surround
(HRTF MIT KEMAR) e a redução de ruído (RNNoise) são equivalentes livres, não os
algoritmos da JBL ou da DTS.
"""
import array
import cmath
import ctypes
import ctypes.util
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import wave

from .nucleo import PID_DONGLE, VID, Erro

FS = 48000
SAIDA, MIC = "jblq610_eq", "jblq610_mic"
NOME_SAIDA, NOME_MIC = "JBL Quantum 610 (Efeitos)", "JBL Quantum 610 (Microfone)"
PLUGIN = "jblq610_mic"

BANDAS = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
PRESETS_EQ = {
    "flat": (0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    "bass-boost": (6, 6, 4, 2, 0, 0, 0, 2, 1, 0),
    "cinematic": (4, 3, 2, 0, -1, 1, 2, -1, -2, -2),
    "fps": (-5, -3, -1, 0, -1, 1, 4, 2, -1, 0),
    "moba": (3, 4, 2, 1, -1, -1, 1, 2, -3, -3),
    "rpg": (3, 3, 3, 0, -2, -2, -2, 1, 2, -2),
    "ln3-immersion": (4, 5, 4, 1, -3, -2, 1, 3, 1, -2),
    "ln3-thrill": (1, 0, -1, -5, 2, 1, 3, 4, 2, 1),
    "cs2": (-6, -4, -3, -2, 2, 3, 4, 4, 3, 0),
    "lol": (2, 3, 1, -3, -4, 1, 2, 4, 1, -3),
    "dota2": (4, 3, 1, -4, -1, 3, 4, 1, 3, -4),
    "fortnite": (-4, 3, 2, -3, -4, 3, 3, 4, 2, -4),
    "valorant": (-3, 4, 3, -2, -1, 1, 3, 4, 1, -4),
    "wow": (3, 2, 2, -1, -2, -1, 1, 3, -2, -2),
    "pubg": (-1, -2, -1, -1, 2, 3, 0, 5, 4, -2),
    "gta5": (-1, 1, 2, -3, 3, 4, 3, 3, 2, -2),
    "apex": (-6, 3, 2, -3, 2, 1, 2, 4, 1, -4),
    "overwatch2": (2, 2, -4, 2, -6, 4, 6, 5, 2, -4),
    "tarkov": (-4, 3, -3, 6, 3, 1, 3, 6, 2, 1),
}

BANDAS_MIC, Q_MIC = (200, 500, 2000, 4000, 6000), 0.98
PRESETS_MIC = {
    "natural": (0, 0, 0, 0, 0),
    "bright": (5, 5, 4, 6, -1),
    "powerful": (5, 5, -5, 3, 3),
}
# Percentuais da JBL para o 610 (40/60/80); "maximo" é acréscimo nosso.
REDUCAO = {"off": 0, "baixo": 40, "medio": 60, "alto": 80, "maximo": 100}
GATE = {"off": -80, "baixo": -54, "medio": -48, "alto": -42}

# Surround: posições no layout "Dolby 7.1" do QuantumENGINE (azimute em graus,
# positivo à esquerda) na ordem de canais do PipeWire.
POSICOES = ("FL", "FR", "FC", "LFE", "RL", "RR", "SL", "SR")
AZIMUTES = {"FL": 30, "FR": -30, "FC": 0, "RL": 150, "RR": -150, "SL": 90, "SR": -90}
# Correção de driver do 610 no caminho do surround (EqConfig-Q610.xml).
DRIVER = ((360, 3.5, 2.5), (2000, -2.0, 1.4), (13000, 5.0, 0.8))
SOFA = "/usr/share/libmysofa/default.sofa"
N_FFT, N_HRIR, ESCALA_HRIR = 1024, 512, 8.0
VERSAO_HRIR = 1


# ------------------------------------------------------------------- estado

def _dir(var, padrao):
    return os.environ.get(var) or os.path.expanduser(padrao)


def _conf(nome):
    return os.path.join(_dir("XDG_CONFIG_HOME", "~/.config"), "pipewire", "filter-chain.conf.d", nome)


def conf_saida():
    return _conf("jblq610-eq.conf")


def conf_mic():
    return _conf("jblq610-mic.conf")


def _arq_estado():
    return os.path.join(_dir("XDG_CONFIG_HOME", "~/.config"), "jblq610", "audio.json")


def estado_padrao():
    return {"eq": None, "surround": False, "reducao": "off", "gate": "off", "mic_eq": None}


def _eq_valido(v, n):
    if v is None:
        return None
    g = [float(x) for x in v["ganhos"]]
    if len(g) != n or not all(-12 <= x <= 12 for x in g):
        raise ValueError
    return {"preset": str(v["preset"]), "ganhos": g}


def ler_estado():
    e = estado_padrao()
    try:
        with open(_arq_estado()) as f:
            d = json.load(f)
        e.update(eq=_eq_valido(d.get("eq"), len(BANDAS)), surround=d.get("surround") is True,
                 mic_eq=_eq_valido(d.get("mic_eq"), len(BANDAS_MIC)))
        e["reducao"] = d["reducao"] if d.get("reducao") in REDUCAO else "off"
        e["gate"] = d["gate"] if d.get("gate") in GATE else "off"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return estado_padrao()
    return e


def _gravar(caminho, texto):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(caminho))
    with os.fdopen(fd, "w") as f:
        f.write(texto)
    os.replace(tmp, caminho)


# ------------------------------------------------------------------ filtros

def resposta_db(filtros, f):
    """Resposta em dB de filtros peaking (f0, ganho, Q) em cascata."""
    z = cmath.exp(-2j * math.pi * f / FS)
    h = 1
    for f0, g, q in filtros:
        a, w = 10 ** (g / 40), 2 * math.pi * f0 / FS
        al, c = math.sin(w) / (2 * q), -2 * math.cos(w)
        h *= ((1 + al * a) + c * z + (1 - al * a) * z * z) / \
             ((1 + al / a) + c * z + (1 - al / a) * z * z)
    return 20 * math.log10(abs(h))


def filtros_eq(ganhos):
    return [(f, float(g), 1.0) for f, g in zip(BANDAS, ganhos)]


def preamp(filtros, extra=lambda f: 0.0):
    """Atenuação que evita saturar (o app da JBL usa um limiter)."""
    pico = max(resposta_db(filtros, f) + extra(f)
               for f in (20 * 1000 ** (i / 400) for i in range(401)))
    return -math.ceil(max(pico, 0) * 10) / 10


# --------------------------------------------------------------------- HRTF

def _fft(x, inv=False):
    n = len(x)
    if n == 1:
        return list(x)
    p, i = _fft(x[::2], inv), _fft(x[1::2], inv)
    s = (2j if inv else -2j) * math.pi / n
    t = [cmath.exp(s * k) * i[k] for k in range(n // 2)]
    return [a + b for a, b in zip(p, t)] + [a - b for a, b in zip(p, t)]


def _ifft(x):
    return [v.real / len(x) for v in _fft(x, True)]


def _fase_minima(mag):
    """Espectro complexo de fase mínima com o módulo dado (via cepstro)."""
    n = len(mag)
    c = _ifft([math.log(max(m, 1e-6)) for m in mag])
    return [cmath.exp(v) for v in _fft([c[0]] + [2 * v for v in c[1:n // 2]] + [c[n // 2]]
                                       + [0.0] * (n // 2 - 1))]


class _Sofa:
    def __init__(self, caminho):
        nome = ctypes.util.find_library("mysofa") or "libmysofa.so.1"
        try:
            self.l = ctypes.CDLL(nome)
        except OSError:
            raise Erro("O surround precisa do pacote libmysofa1: sudo apt install libmysofa1") from None
        self.l.mysofa_open.restype = ctypes.c_void_p
        self.l.mysofa_open.argtypes = [ctypes.c_char_p, ctypes.c_float,
                                       ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
        fp = ctypes.POINTER(ctypes.c_float)
        self.l.mysofa_getfilter_float.argtypes = [ctypes.c_void_p] + [ctypes.c_float] * 3 + [fp] * 4
        self.l.mysofa_getfilter_float.restype = None
        self.l.mysofa_close.argtypes = [ctypes.c_void_p]
        n, err = ctypes.c_int(), ctypes.c_int()
        self.h = self.l.mysofa_open(caminho.encode(), FS, ctypes.byref(n), ctypes.byref(err))
        if not self.h:
            raise Erro(f"Não consegui abrir a HRTF {caminho} (erro {err.value}).")
        self.n = n.value

    def ler(self, az, el=0):
        """(resposta, atraso em amostras) dos ouvidos esquerdo e direito."""
        e, d = (ctypes.c_float * self.n)(), (ctypes.c_float * self.n)()
        te, td = ctypes.c_float(), ctypes.c_float()
        a, b = math.radians(az), math.radians(el)
        self.l.mysofa_getfilter_float(self.h, math.cos(a) * math.cos(b), math.sin(a) * math.cos(b),
                                      math.sin(b), e, d, ctypes.byref(te), ctypes.byref(td))
        return (list(e), te.value * FS), (list(d), td.value * FS)

    def fechar(self):
        self.l.mysofa_close(self.h)


def calcular_hrir(caminho=SOFA):
    """{(canal, 'L'|'R'): resposta} equalizada para campo difuso.

    A HRTF medida inclui a coloração do canal auditivo do manequim. Dividir
    pela média de todas as direções remove essa parte e deixa só as pistas de
    localização, o que evita um som abafado ou metálico no fone.
    """
    s = _Sofa(caminho)
    try:
        def espectro(ir):
            return _fft([complex(v) for v in (ir + [0.0] * N_FFT)[:N_FFT]])

        meio, soma, peso = N_FFT // 2, [0.0] * (N_FFT // 2 + 1), 0.0
        for el in range(-40, 81, 20):
            p = math.cos(math.radians(el))
            for az in range(0, 360, 15):
                for ir, _ in s.ler(az, el):
                    h = espectro(ir)
                    for k in range(meio + 1):
                        soma[k] += p * abs(h[k]) ** 2
                    peso += p
        # Suavização de 1/3 de oitava.
        difuso = []
        for k in range(meio + 1):
            a, b = int(k * 0.89), min(meio, math.ceil(k * 1.12))
            difuso.append(math.sqrt(sum(soma[a:b + 1]) / (b + 1 - a) / peso))
        inv = [min(1 / max(d, 1e-6), 10 ** (18 / 20)) for d in difuso]
        inv = _fase_minima(inv + inv[-2:0:-1])

        brutas = {c: s.ler(az) for c, az in AZIMUTES.items()}
        base = min(t for par in brutas.values() for _, t in par)
        res = {}
        for c, par in brutas.items():
            for lado, (ir, atraso) in zip("LR", par):
                h = [a * b for a, b in zip(espectro(ir), inv)]
                for k in range(meio + 1):
                    # Abaixo de 200 Hz a cabeça é transparente e a medição não é
                    # confiável: o módulo vai a 0 dB, mantendo a fase.
                    f = k * FS / N_FFT
                    w = min(max((f - 80) / 120, 0), 1)
                    m = abs(h[k])
                    h[k] = (h[k] / m if m > 1e-9 and k else 1.0) * (1 - w + w * m)
                    h[k] *= cmath.exp(-2j * math.pi * k / N_FFT * (atraso - base))
                h[meio] = complex(h[meio].real)
                t = _ifft(h[:meio + 1] + [v.conjugate() for v in h[meio - 1:0:-1]])[:N_HRIR]
                for i in range(64):
                    t[-1 - i] *= 0.5 - 0.5 * math.cos(math.pi * i / 64)
                res[c, lado] = t
        return res
    finally:
        s.fechar()


def modulo(ir, f):
    w = -2j * math.pi * f / FS
    return abs(sum(v * cmath.exp(w * i) for i, v in enumerate(ir)))


def preparar_hrir():
    """Gera (ou reaproveita) o WAV usado pelo convolver. Retorna (wav, picos)."""
    pasta = os.path.join(_dir("XDG_DATA_HOME", "~/.local/share"), "jblq610")
    wav = os.path.join(pasta, f"hrir-v{VERSAO_HRIR}.wav")
    meta = os.path.join(pasta, f"hrir-v{VERSAO_HRIR}.json")
    try:
        with open(meta) as f:
            picos = [(float(a), float(b)) for a, b in json.load(f)]
        if picos and os.path.getsize(wav) > N_HRIR * 14 * 4:
            return wav, picos
    except (OSError, ValueError, TypeError):
        pass
    r = calcular_hrir()
    irs = [r[c, lado] for c in AZIMUTES for lado in "LR"]
    if max(abs(v) for ir in irs for v in ir) >= ESCALA_HRIR:
        raise Erro("A HRTF gerou valores fora da faixa.")
    os.makedirs(pasta, exist_ok=True)
    a = array.array("i", (round(ir[i] / ESCALA_HRIR * (2 ** 31 - 1)) for i in range(N_HRIR) for ir in irs))
    if sys.byteorder == "big":
        a.byteswap()
    with wave.open(wav + ".tmp", "wb") as w:
        w.setnchannels(len(irs))
        w.setsampwidth(4)
        w.setframerate(FS)
        w.writeframes(a.tobytes())
    os.replace(wav + ".tmp", wav)
    # Pior caso de um conteúdo estéreo: os dois frontais somados em fase.
    picos = []
    for i in range(61):
        f = 20 * 1000 ** (i / 60)
        picos.append((f, 20 * math.log10(modulo(r["FL", "L"], f) + modulo(r["FR", "L"], f))))
    _gravar(meta, json.dumps(picos))
    return wav, picos


# ------------------------------------------------------ configuração PipeWire

def _no(nome, label, ctl="", cfg="", tipo="builtin"):
    c = f" control = {{ {ctl} }}" if ctl else ""
    g = f" config = {{ {cfg} }}" if cfg else ""
    return f"{{ type = {tipo} name = {nome} label = {label}{c}{g} }}"


def _peaking(nome, f, g, q):
    return _no(nome, "bq_peaking", f'"Freq" = {f} "Q" = {q} "Gain" = {float(g)}')


def _links(pares):
    return [f'{{ output = "{a}" input = "{b}" }}' for a, b in pares]


def _modulo(descricao, nos, links, entradas, saidas, captura, reproducao):
    def lista(v, n):
        return ("\n" + " " * n).join(v)

    def props(d):
        return lista([f"{k} = {v}" for k, v in d.items()], 16)

    return f"""# Gerado por jblq610: não edite, use o aplicativo ou o comando jblq610.
context.modules = [
    {{ name = libpipewire-module-filter-chain
        args = {{
            node.description = {json.dumps(descricao)}
            media.name = {json.dumps(descricao)}
            audio.rate = {FS}
            filter.graph = {{
                nodes = [
                    {lista(nos, 20)}
                ]
                links = [
                    {lista(_links(links), 20)}
                ]
                inputs = [ {" ".join(json.dumps(x) for x in entradas)} ]
                outputs = [ {" ".join(json.dumps(x) for x in saidas)} ]
            }}
            capture.props = {{
                {props(captura)}
            }}
            playback.props = {{
                {props(reproducao)}
            }}
        }}
    }}
]
"""


def _fixar(alvo):
    # Prende o efeito ao headset: se o dongle sair, espera em vez de migrar.
    return {"target.object": json.dumps(alvo), "node.dont-fallback": "true",
            "node.linger": "true", "node.passive": "true"}


def params_saida(estado, picos):
    """Controles ajustáveis em tempo real: {"nó:Gain": dB}."""
    eq = filtros_eq(estado["eq"]["ganhos"] if estado["eq"] else PRESETS_EQ["flat"])
    if estado["surround"]:
        def extra(f):
            return min(picos, key=lambda p: abs(math.log(p[0] / f)))[1]
        pre = preamp([*DRIVER, *eq], extra)
    else:
        pre = preamp(eq)
    p = {}
    for x in "lr":
        p[f"{x}_pre:Gain"] = pre
        p.update({f"{x}_b{i}:Gain": g for i, (_, g, _) in enumerate(eq)})
    return p


def gerar_saida(estado, alvo, hrir=None):
    wav, picos = hrir or (None, None)
    p = params_saida(estado, picos)
    nos, links = [], []
    for x in "lr":
        nos.append(_no(f"{x}_pre", "bq_highshelf", f'"Freq" = 0 "Q" = 1.0 "Gain" = {p[f"{x}_pre:Gain"]}'))
        cadeia = [f"{x}_pre"]
        if estado["surround"]:
            for i, (f, g, q) in enumerate(DRIVER):
                nos.append(_peaking(f"{x}_d{i}", f, g, q))
                cadeia.append(f"{x}_d{i}")
        for i, f in enumerate(BANDAS):
            nos.append(_peaking(f"{x}_b{i}", f, p[f"{x}_b{i}:Gain"], 1.0))
            cadeia.append(f"{x}_b{i}")
        links += [(f"{a}:Out", f"{b}:In") for a, b in zip(cadeia, cadeia[1:])]
    ult = f"b{len(BANDAS) - 1}:Out"
    posicoes = ("FL", "FR")
    entradas = ["l_pre:In", "r_pre:In"]
    if estado["surround"]:
        posicoes = POSICOES
        entradas = [f"in_{c}:In" for c in POSICOES]
        nos += [_no(f"in_{c}", "copy") for c in POSICOES]
        for x in "lr":
            nos.append(_no(f"{x}_mix", "mixer", '"Gain 8" = 0.7'))
            links += [(f"{x}_mix:Out", f"{x}_pre:In"), ("in_LFE:Out", f"{x}_mix:In 8")]
        for i, c in enumerate(AZIMUTES):
            for j, x in enumerate("lr"):
                nos.append(_no(f"{x}_{c}", "convolver", cfg=f"filename = {json.dumps(wav)} "
                               f"channel = {2 * i + j} gain = {ESCALA_HRIR}"))
                links += [(f"in_{c}:Out", f"{x}_{c}:In"), (f"{x}_{c}:Out", f"{x}_mix:In {i + 1}")]
    return _modulo(
        NOME_SAIDA, nos, links, entradas, [f"l_{ult}", f"r_{ult}"],
        {"node.name": json.dumps(SAIDA), "media.class": "Audio/Sink",
         "audio.channels": len(posicoes), "audio.position": f"[ {' '.join(posicoes)} ]"},
        {"node.name": json.dumps(SAIDA + "_saida"), "audio.channels": 2,
         "audio.position": "[ FL FR ]", **_fixar(alvo)})


def params_mic(estado):
    g = estado["mic_eq"]["ganhos"] if estado["mic_eq"] else PRESETS_MIC["natural"]
    return {"ruido:Reducao": float(REDUCAO[estado["reducao"]]), "ruido:Gate": float(GATE[estado["gate"]]),
            **{f"m{i}:Gain": float(v) for i, v in enumerate(g)}}


def gerar_mic(estado, alvo):
    p = params_mic(estado)
    nos = [f"{{ type = ladspa name = ruido plugin = {json.dumps(PLUGIN)} label = jblq610_mic "
           f'control = {{ "Reducao" = {p["ruido:Reducao"]} "Gate" = {p["ruido:Gate"]} }} }}']
    nos += [_peaking(f"m{i}", f, p[f"m{i}:Gain"], Q_MIC) for i, f in enumerate(BANDAS_MIC)]
    nomes = ["ruido"] + [f"m{i}" for i in range(len(BANDAS_MIC))]
    mono = {"audio.channels": 1, "audio.position": "[ MONO ]"}
    return _modulo(
        NOME_MIC, nos, [(f"{a}:Out", f"{b}:In") for a, b in zip(nomes, nomes[1:])],
        ["ruido:In"], [f"{nomes[-1]}:Out"],
        {"node.name": json.dumps(MIC + "_entrada"), **mono, **_fixar(alvo)},
        {"node.name": json.dumps(MIC), "media.class": "Audio/Source", **mono})


# ---------------------------------------------------------- controle do PipeWire

def rodar(*cmd, tempo=15):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=tempo)
    except FileNotFoundError:
        raise Erro(f"Comando não encontrado: {cmd[0]} (os efeitos de áudio precisam do PipeWire).") from None
    except subprocess.TimeoutExpired:
        raise Erro(f"Tempo esgotado: {' '.join(cmd[:3])}") from None


def pw_dump():
    r = rodar("pw-dump")
    try:
        return json.loads(r.stdout)
    except ValueError:
        raise Erro("pw-dump falhou; o PipeWire está rodando? " + r.stderr.strip()) from None


def _num(v):
    try:
        return int(str(v), 0)
    except ValueError:
        return None


def _props(objs, tipo):
    for o in objs:
        if o.get("type", "").endswith(tipo):
            yield o.get("id"), (o.get("info") or {}).get("props") or {}


def achar_no(objs, classe):
    """node.name do 610 físico ("Audio/Sink" ou "Audio/Source").

    O dongle tem duas saídas, Game (estéreo, a primeira) e Chat.
    """
    devs = {i for i, p in _props(objs, ":Device") if _num(p.get("device.vendor.id")) == VID
            and _num(p.get("device.product.id")) == PID_DONGLE}
    nos = [p for _, p in _props(objs, ":Node")
           if p.get("media.class") == classe and _num(p.get("device.id")) in devs]
    nos.sort(key=lambda p: _num(p.get("alsa.device", p.get("api.alsa.pcm.device", 0))) or 0)
    return nos[0]["node.name"] if nos else None


def id_do_no(objs, nome):
    return next((i for i, p in _props(objs, ":Node") if p.get("node.name") == nome), None)


_AJUSTAVEL = re.compile(r'("(?:Gain|Reducao|Gate)" = )-?[\d.]+')


def _estrutura(conf):
    return _AJUSTAVEL.sub(r"\1#", conf)


def _ler(caminho):
    try:
        with open(caminho) as f:
            return f.read()
    except FileNotFoundError:
        return None


def ajustar(ident, params):
    lista = " ".join(f'"{k}" {v}' for k, v in params.items())
    r = rodar("pw-cli", "set-param", str(ident), "Props", f"{{ params = [ {lista} ] }}")
    return r.returncode == 0 and "Error" not in r.stderr


def _alvo(objs, conf, classe, nome):
    alvo = achar_no(objs, classe)
    if alvo:
        return alvo
    m = re.search(r'target\.object = "([^"]+)"', conf or "")
    if m:  # dongle fora: mantém o alvo já conhecido
        return m[1]
    raise Erro(f"Não achei {nome} do Quantum 610 no PipeWire. O dongle está conectado?")


def aplicar(estado, tornar_padrao=True):
    """Faz o PipeWire refletir o estado e o salva. Devolve o estado."""
    objs = pw_dump()
    reiniciar, ao_vivo, novos = False, [], []
    planos = (
        (conf_saida(), estado["eq"] is not None or estado["surround"], "Audio/Sink", "a saída de áudio", SAIDA),
        (conf_mic(), estado["mic_eq"] is not None or estado["reducao"] != "off" or estado["gate"] != "off",
         "Audio/Source", "o microfone", MIC))
    escritas = []
    for caminho, ligado, classe, nome, no in planos:
        atual = _ler(caminho)
        if not ligado:
            reiniciar |= atual is not None
            escritas.append((caminho, None))
            continue
        alvo = _alvo(objs, atual, classe, nome)
        if no == SAIDA:
            hrir = preparar_hrir() if estado["surround"] else None
            conf, params = gerar_saida(estado, alvo, hrir), params_saida(estado, hrir and hrir[1])
        else:
            conf, params = gerar_mic(estado, alvo), params_mic(estado)
        escritas.append((caminho, conf))
        ident = id_do_no(objs, no)
        if atual is None:
            novos.append(no)
        if atual is None or ident is None or _estrutura(atual) != _estrutura(conf):
            reiniciar = True
        elif atual != conf:
            ao_vivo.append((ident, params))
    for caminho, conf in escritas:
        if conf is not None:
            _gravar(caminho, conf)
        elif os.path.exists(caminho):
            os.remove(caminho)
    _gravar(_arq_estado(), json.dumps(estado, indent=1))

    if not reiniciar and not all([ajustar(i, p) for i, p in ao_vivo]):
        reiniciar = True
    if reiniciar:
        r = rodar("systemctl", "--user", "restart", "filter-chain.service")
        if r.returncode:
            raise Erro("Não consegui reiniciar filter-chain.service: " + r.stderr.strip())
        esperados = [no for _, ligado, _, _, no in planos if ligado]
        ids = _esperar_nos(esperados)
        if tornar_padrao:
            for no in novos:
                rodar("wpctl", "set-default", str(ids[no]))
    return estado


def _esperar_nos(nomes, tempo=6):
    fim = time.monotonic() + tempo
    while True:
        objs = pw_dump() if nomes else []
        ids = {n: id_do_no(objs, n) for n in nomes}
        if None not in ids.values():
            return ids
        if time.monotonic() > fim:
            raise Erro("O PipeWire não carregou o efeito. Detalhes: "
                       "journalctl --user -u filter-chain -n 20")
        time.sleep(0.2)


def mudar(**campos):
    return aplicar({**ler_estado(), **campos})


# -------------------------------------------------------------------- testes

def testar_surround():
    """Toca um ruído curto em cada caixa virtual, em volta da cabeça."""
    import random
    if id_do_no(pw_dump(), SAIDA) is None or not ler_estado()["surround"]:
        raise Erro("Ligue o surround antes de testar.")
    rnd, n, a = random.Random(610), FS // 2, array.array("h")
    for c in ("FL", "FC", "FR", "SR", "RR", "RL", "SL"):
        k = POSICOES.index(c)
        for i in range(n):
            q = [0] * 8
            if i < n * 0.7:
                q[k] = int(rnd.gauss(0, 2500) * min(1, i / 480, (n * 0.7 - i) / 480))
            a.extend(max(-32767, min(32767, v)) for v in q)
    with tempfile.NamedTemporaryFile(suffix=".raw") as f:
        f.write(a.tobytes())
        f.flush()
        r = rodar("pw-cat", "-p", "--raw", "--rate", str(FS), "--channels", "8", "--format", "s16",
                  "--channel-map", ",".join(POSICOES), "--target", SAIDA, f.name)
        if r.returncode:
            raise Erro("Não consegui tocar o teste: " + r.stderr.strip())


def testar_mic(segundos=5, ao_tocar=lambda: None):
    """Grava do microfone processado e toca de volta."""
    if id_do_no(pw_dump(), MIC) is None:
        raise Erro("Ligue a redução de ruído, o gate ou o EQ do microfone antes de testar.")
    with tempfile.TemporaryDirectory() as t:
        arq = os.path.join(t, "mic.wav")
        p = subprocess.Popen(["pw-record", "--rate", str(FS), "--channels", "1", "--target", MIC, arq],
                             stderr=subprocess.DEVNULL)
        time.sleep(segundos)
        p.terminate()
        p.wait(5)
        ao_tocar()
        if rodar("pw-play", arq, tempo=segundos + 10).returncode:
            raise Erro("Não consegui tocar a gravação.")
