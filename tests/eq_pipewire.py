"""Mede a resposta real do EQ no PipeWire (rodar dentro de dbus-run-session).

Cria um sink nulo no lugar do headset, toca senos pelo EQ gerado pelo jblq610
e compara o ganho gravado com o teórico.
"""
import array
import importlib.machinery
import importlib.util
import math
import os
import pathlib
import subprocess
import sys
import time

sys.dont_write_bytecode = True
raiz = pathlib.Path(__file__).resolve().parent.parent
_l = importlib.machinery.SourceFileLoader("jblq610", str(raiz / "jblq610"))
j = importlib.util.module_from_spec(importlib.util.spec_from_loader("jblq610", _l))
_l.exec_module(j)

os.environ["XDG_RUNTIME_DIR"] = "/tmp/run"
os.makedirs("/tmp/run", mode=0o700, exist_ok=True)
os.environ["XDG_CONFIG_HOME"] = "/tmp/cfg"
GANHOS = j.PRESETS_EQ["overwatch2"]
FREQS = (62, 500, 1000, 2000, 8000)
conf = pathlib.Path(j.eq_conf_path())
conf.parent.mkdir(parents=True, exist_ok=True)
conf.write_text(j.eq_conf(GANHOS, "falso610"))

procs = [subprocess.Popen(["pipewire"])]
time.sleep(1)
procs.append(subprocess.Popen(["wireplumber"], stderr=subprocess.DEVNULL))
time.sleep(1)
procs.append(subprocess.Popen(["pw-cli", "-m", "create-node", "adapter", "{ factory.name=support.null-audio-sink "
             "node.name=falso610 media.class=Audio/Sink audio.position=[FL FR] object.linger=true }"],
             stdout=subprocess.DEVNULL))
time.sleep(1)
procs.append(subprocess.Popen(["pipewire", "-c", "filter-chain.conf"]))
time.sleep(2)


def rms(alvo, f):
    n = 48000 * 2
    a = array.array("h")
    for i in range(n):
        v = int(8000 * math.sin(2 * math.pi * f * i / 48000))
        a.extend((v, v))
    ent, sai = f"/tmp/{alvo}{f}.raw", f"/tmp/{alvo}{f}.out"
    pathlib.Path(ent).write_bytes(a.tobytes())
    fmt = ["--raw", "--rate", "48000", "--channels", "2", "--format", "s16"]
    rec = subprocess.Popen(["pw-cat", "-r", *fmt, "--target", "falso610", "-P",
                            "{ stream.capture.sink=true }", sai])
    time.sleep(0.4)
    subprocess.run(["pw-cat", "-p", *fmt, "--target", alvo, ent], check=True, timeout=10)
    rec.terminate()
    rec.wait()
    g = array.array("h")
    d = pathlib.Path(sai).read_bytes()
    g.frombytes(d[:len(d) // 4 * 4])
    ativo = [i for i, v in enumerate(g) if abs(v) > 50]
    if not ativo:
        return 0.0
    meio = (ativo[0] + ativo[-1]) // 2
    jan = g[meio - 24000:meio + 24000]
    return math.sqrt(sum(v * v for v in jan) / len(jan))


falhas = 0
try:
    for f in FREQS:
        direto, eq = rms("falso610", f), rms(j.EQ_SINK, f)
        medido = 20 * math.log10(eq / direto) if eq and direto else float("nan")
        esperado = j.ganho_db(GANHOS, f) + j.preamp(GANHOS)
        ok = abs(medido - esperado) < 0.3
        falhas += not ok
        print(f"{f:6d} Hz esperado {esperado:+6.2f} dB medido {medido:+6.2f} dB {'OK' if ok else 'FALHA'}", flush=True)
finally:
    for p in reversed(procs):
        p.terminate()
sys.exit(1 if falhas else 0)
