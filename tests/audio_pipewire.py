"""Liga os efeitos num PipeWire real e mede o som que chega ao "headset".

Rodar no contêiner, dentro de dbus-run-session, com o plugin em /usr/lib/ladspa.
O headset é um par de dispositivos nulos; systemctl é um substituto que
reinicia o filter-chain.
"""
import array
import math
import os
import pathlib
import random
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
T = pathlib.Path("/tmp/t")
for d in ("run", "cfg", "data", "bin"):
    (T / d).mkdir(parents=True, exist_ok=True)
(T / "run").chmod(0o700)
os.environ.update(XDG_RUNTIME_DIR=str(T / "run"), XDG_CONFIG_HOME=str(T / "cfg"),
                  XDG_DATA_HOME=str(T / "data"), PATH=f"{T}/bin:{os.environ['PATH']}")
(T / "bin/systemctl").write_text(f"""#!/bin/sh
echo x >> {T}/reinicios
[ -f {T}/pid ] && kill $(cat {T}/pid) && sleep 0.3
pipewire -c filter-chain.conf >>{T}/fc.log 2>&1 </dev/null &
echo $! > {T}/pid
""")
(T / "bin/systemctl").chmod(0o755)

from jblq610 import audio as a  # noqa: E402

a.achar_no = lambda objs, classe: {"Audio/Sink": "falso_fone", "Audio/Source": "falso_mic"}[classe]
FS, falhas = 48000, 0
procs = []


def iniciar(*cmd):
    procs.append(subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    time.sleep(0.8)


def criar(nome, classe, canais):
    iniciar("pw-cli", "-m", "create-node", "adapter", "{ factory.name=support.null-audio-sink "
            f"node.name={nome} media.class={classe} audio.position=[{canais}] }}")
    return procs[-1]


def conferir(nome, ok, detalhe=""):
    global falhas
    falhas += not ok
    print(f"{'OK   ' if ok else 'FALHA'} {nome} {detalhe}", flush=True)


def tocar_gravar(canais, destino, origem, sink=True, n_out=2, mapa=None):
    """Toca listas de amostras em `destino`, grava `origem`; devolve canais."""
    n = len(canais[0])
    ent = array.array("f", (c[i] for i in range(n) for c in canais))
    (T / "e.raw").write_bytes(ent.tobytes())
    base = ["pw-cat", "--raw", "--rate", str(FS), "--format", "f32"]
    rec = subprocess.Popen([*base, "-r", "--channels", str(n_out), "--target", origem, "-P",
                            "{ stream.capture.sink=%s }" % str(sink).lower(), str(T / "s.raw")])
    time.sleep(0.35)
    # O WirePlumber não liga reprodução numa fonte: no microfone falso, a ligação é manual.
    alvo = ["--target", destino] if sink else ["--target", "0", "-P", "{ node.name=falante }"]
    tocar = subprocess.Popen([*base, "-p", "--channels", str(len(canais)),
                              *(["--channel-map", mapa] if mapa else []), *alvo, str(T / "e.raw")])
    if not sink:
        for _ in range(50):
            if not subprocess.run(["pw-link", "falante:output_MONO", f"{destino}:input_MONO"],
                                  stderr=subprocess.DEVNULL).returncode:
                break
            time.sleep(0.02)
        else:
            raise RuntimeError("não liguei o microfone falso")
    if tocar.wait(15):
        raise RuntimeError("pw-cat falhou")
    time.sleep(0.1)
    rec.terminate()
    rec.wait()
    g = array.array("f")
    d = (T / "s.raw").read_bytes()
    g.frombytes(d[:len(d) // (4 * n_out) * 4 * n_out])
    return [g[c::n_out] for c in range(n_out)]


def rms_meio(x):
    ativo = [i for i, v in enumerate(x) if abs(v) > 1e-4]
    if len(ativo) < 12000:
        return 1e-9
    m = (ativo[0] + ativo[-1]) // 2
    j = x[m - 9600:m + 9600]
    return math.sqrt(sum(v * v for v in j) / len(j))


def tom(f, amp=0.1, s=0.9):
    return [amp * math.sin(2 * math.pi * f * i / FS) for i in range(int(FS * s))]


def db(x, ref=0.1 / math.sqrt(2)):
    return 20 * math.log10(x / ref)


def medir_eq(titulo, preset, freqs):
    g = a.PRESETS_EQ[preset]
    pre = a.preamp(a.filtros_eq(g))
    for f in freqs:
        x = tom(f)
        m = db(rms_meio(tocar_gravar([x, x], a.SAIDA, "falso_fone")[0]))
        e = a.resposta_db(a.filtros_eq(g), f) + pre
        conferir(f"{titulo} {f} Hz", abs(m - e) < 0.3, f"esperado {e:+.2f} dB, medido {m:+.2f} dB")


def reinicios():
    return len((T / "reinicios").read_text().split())


def padrao(alvo):
    r = subprocess.run(["wpctl", "inspect", alvo], capture_output=True, text=True).stdout
    return r


def etapa_saida():
    a.mudar(eq={"preset": "overwatch2", "ganhos": list(a.PRESETS_EQ["overwatch2"])})
    time.sleep(0.5)
    conferir("EQ vira a saída padrão", f'"{a.SAIDA}"' in padrao("@DEFAULT_AUDIO_SINK@"))
    medir_eq("EQ", "overwatch2", (500, 2000))
    r = reinicios()
    a.mudar(eq={"preset": "bass-boost", "ganhos": list(a.PRESETS_EQ["bass-boost"])})
    conferir("troca de preset sem reiniciar o serviço", reinicios() == r)
    medir_eq("EQ ao vivo", "bass-boost", (62, 1000))

    a.mudar(eq=None, surround=True)
    time.sleep(0.5)
    hrir, pre = a.calcular_hrir(), a.params_saida(a.ler_estado(), a.preparar_hrir()[1])["l_pre:Gain"]
    for c in ("FL", "SR", "RL", "FC"):
        for f in ((1000, 6000) if c in ("FL", "SR") else (1000,)):
            ent = [[0.0] * int(FS * 0.9) for _ in a.POSICOES]
            ent[a.POSICOES.index(c)] = tom(f, 0.2)
            s = tocar_gravar(ent, a.SAIDA, "falso_fone", mapa=",".join(a.POSICOES))
            m = [db(rms_meio(x), 0.2 / math.sqrt(2)) for x in s]
            e = [20 * math.log10(a.modulo(hrir[c, k], f)) + a.resposta_db(a.DRIVER, f) + pre for k in "LR"]
            conferir(f"surround {c} {f} Hz", all(abs(x - y) < 0.4 for x, y in zip(m, e)),
                     f"E/D esperado {e[0]:+.1f}/{e[1]:+.1f}, medido {m[0]:+.1f}/{m[1]:+.1f} dB")
    t = time.time()
    a.testar_surround()
    conferir("teste das caixas toca", 2.5 < time.time() - t < 8)

    # Dongle retirado e recolocado: o efeito espera e volta sozinho.
    a.mudar(surround=False, eq={"preset": "bass-boost", "ganhos": list(a.PRESETS_EQ["bass-boost"])})
    fone.terminate()
    fone.wait()
    time.sleep(1)
    conferir("efeito continua sem o dongle", a.id_do_no(a.pw_dump(), a.SAIDA) is not None)
    r = reinicios()
    criar("falso_fone", "Audio/Sink", "FL FR")
    time.sleep(1)
    medir_eq("EQ após recolocar o dongle", "bass-boost", (62,))
    conferir("voltou sem reiniciar o serviço", reinicios() == r)


def etapa_mic():
    rnd = random.Random(3)
    ruido = [rnd.gauss(0, 0.01) for _ in range(FS * 2)]

    def nivel(x):
        s = tocar_gravar([x], "falso_mic", a.MIC, sink=False, n_out=1)[0]
        # janela no fim do trecho tocado, quando o RNNoise já convergiu
        ativos = [i for i, v in enumerate(s) if abs(v) > 1e-7]
        if not ativos:
            return -140.0
        fim = ativos[-1] - 9600
        j = s[max(0, fim - 24000):fim]
        return 10 * math.log10(sum(v * v for v in j) / max(1, len(j)) + 1e-14)

    a.mudar(mic_eq={"preset": "natural", "ganhos": [0] * 5})
    time.sleep(0.5)
    conferir("microfone vira a entrada padrão", f'"{a.MIC}"' in padrao("@DEFAULT_AUDIO_SOURCE@"))
    base = nivel(ruido)
    conferir("microfone passa sem efeito", abs(base + 40) < 1, f"{base:.1f} dB")
    r = reinicios()
    a.mudar(reducao="alto")
    conferir("redução ligada sem reiniciar o serviço", reinicios() == r)
    q = nivel(ruido) - base
    conferir("redução de ruído alta", -17 < q < -12, f"{q:+.1f} dB")
    a.mudar(reducao="off", mic_eq={"preset": "powerful", "ganhos": list(a.PRESETS_MIC["powerful"])})
    fs = [(f, g, a.Q_MIC) for f, g in zip(a.BANDAS_MIC, a.PRESETS_MIC["powerful"])]
    for f in (300, 2000):
        m, e = nivel(tom(f, 0.1, 1.5)) + 23.01, a.resposta_db(fs, f)
        conferir(f"EQ do microfone {f} Hz", abs(m - e) < 0.4, f"esperado {e:+.2f} dB, medido {m:+.2f} dB")


try:
    iniciar("pipewire")
    iniciar("wireplumber")
    fone = criar("falso_fone", "Audio/Sink", "FL FR")
    criar("falso_mic", "Audio/Source/Virtual", "MONO")
    (etapa_saida if sys.argv[1] == "saida" else etapa_mic)()
    a.aplicar(a.estado_padrao())
    time.sleep(1)
    ids = [a.id_do_no(a.pw_dump(), x) for x in (a.SAIDA, a.MIC)]
    conferir("desligar remove os dispositivos", ids == [None, None]
             and not os.path.exists(a.conf_saida()) and not os.path.exists(a.conf_mic()))
finally:
    if falhas or sys.exc_info()[0]:
        print((T / "fc.log").read_text()[-1500:] if (T / "fc.log").exists() else "")
    subprocess.run(f"kill $(cat {T}/pid)", shell=True, stderr=subprocess.DEVNULL)
    for p in reversed(procs):
        p.terminate()
sys.exit(1 if falhas else 0)
