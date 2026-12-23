"""Mede o plugin do microfone fora do PipeWire: alinhamento, ruído e gate."""
import ctypes
import math
import pathlib
import random
import sys

SO = pathlib.Path(__file__).resolve().parent.parent / "build" / "jblq610_mic.so"
F = ctypes.POINTER(ctypes.c_float)


class Descritor(ctypes.Structure):
    _fields_ = [("id", ctypes.c_ulong), ("label", ctypes.c_char_p), ("props", ctypes.c_int),
                ("nome", ctypes.c_char_p), ("autor", ctypes.c_char_p), ("copy", ctypes.c_char_p),
                ("n", ctypes.c_ulong), ("portas", ctypes.c_void_p), ("nomes", ctypes.c_void_p),
                ("faixas", ctypes.c_void_p), ("dados", ctypes.c_void_p),
                ("criar", ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)),
                ("conectar", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_ulong, F)),
                ("ativar", ctypes.CFUNCTYPE(None, ctypes.c_void_p)),
                ("rodar", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_ulong)),
                ("add", ctypes.c_void_p), ("addg", ctypes.c_void_p), ("desat", ctypes.c_void_p),
                ("destruir", ctypes.CFUNCTYPE(None, ctypes.c_void_p))]


lib = ctypes.CDLL(str(SO))
lib.ladspa_descriptor.restype = ctypes.POINTER(Descritor)
D = lib.ladspa_descriptor(0).contents


def processar(x, reducao, gate, bloco=337):
    h = D.criar(ctypes.addressof(D), 48000)
    buf = (ctypes.c_float * len(x))(*x)  # entrada e saída no mesmo buffer
    r, g = ctypes.c_float(reducao), ctypes.c_float(gate)
    D.conectar(h, 2, ctypes.byref(r))
    D.conectar(h, 3, ctypes.byref(g))
    D.ativar(h)
    for i in range(0, len(x), bloco):
        p = ctypes.cast(ctypes.byref(buf, i * 4), F)
        D.conectar(h, 0, p)
        D.conectar(h, 1, p)
        D.rodar(h, min(bloco, len(x) - i))
    D.destruir(h)
    return list(buf)


def db(v):
    return 10 * math.log10(sum(a * a for a in v) / len(v) + 1e-20)


def voz(n):
    """Vogal sintética: harmônicos de uma nota variável, formantes e sílabas."""
    s, fase = [], 0.0
    for i in range(n):
        t = i / 48000
        f0 = 130 + 15 * math.sin(2 * math.pi * 2.1 * t)
        fase += 2 * math.pi * f0 / 48000
        v = sum(math.sin(k * fase) * sum(a * math.exp(-((k * f0 - c) / b) ** 2) for c, b, a in
                ((600, 150, 1), (1200, 200, .5), (2500, 300, .25))) for k in range(1, 24))
        s.append(0.08 * v * max(0, math.sin(2 * math.pi * 3 * t)) ** 0.5)
    return s


falhas = 0


def conferir(nome, ok, detalhe):
    global falhas
    falhas += not ok
    print(f"{'OK   ' if ok else 'FALHA'} {nome}: {detalhe}")


rnd = random.Random(1)
N = 48000 * 3
fala, ruido = voz(N), [rnd.gauss(0, 0.01) for _ in range(N)]

y = processar(fala, 0, -80)
conferir("sem efeito = só atraso de 30 ms", max(abs(a - b) for a, b in zip(y[1440:], fala)) < 1e-4, "diferença < 1e-4")

y = processar(fala, 100, -80)
melhor = max(range(400, 2401, 8), key=lambda d: sum(y[i + d] * fala[i] for i in range(48000, 96000, 5)))
conferir("RNNoise alinhado ao sinal seco", abs(melhor - 1440) <= 8, f"atraso {melhor}, esperado 1440")
perda = db(y[49440:]) - db(fala[48000:])
conferir("voz preservada", perda > -3, f"{perda:+.1f} dB")

for nome, red in (("baixo", 40), ("medio", 60), ("alto", 80), ("maximo", 100)):
    y = processar(ruido, red, -80)
    a, teto = db(y[96000:]) - db(ruido[96000:]), 20 * math.log10(max(1 - red / 100, 0.03))
    conferir(f"ruído constante, {nome}", a < teto + 1.5, f"{a:+.1f} dB (referência {teto:+.1f})")

for nivel, passa in ((-60, False), (-36, True)):
    x = [math.sqrt(2) * 10 ** (nivel / 20) * math.sin(2 * math.pi * 300 * i / 48000) for i in range(96000)]
    y = processar(x, 0, -48)
    a = db(y[72000:]) - db(x[72000:])
    conferir(f"gate -48 dB com sinal de {nivel} dB", a > -0.5 if passa else a < -40, f"{a:+.1f} dB")

y = processar([float("nan"), float("inf"), -float("inf")] * 5000 + fala[:48000], 80, -54)
conferir("entrada inválida não contamina", all(math.isfinite(v) for v in y) and db(y[-20000:]) > -60, "saída finita")
conferir("recusa taxa diferente de 48 kHz", not D.criar(ctypes.addressof(D), 44100), "instantiate = NULL")
sys.exit(1 if falhas else 0)
