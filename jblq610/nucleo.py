"""Núcleo do jblq610: controle do JBL Quantum 610 Wireless no Linux.

Fala com o dongle USB (0ecb:205c) por feature reports HID via /dev/hidraw, o
mesmo canal usado pelo JBL QuantumENGINE. Só usa a biblioteca padrão do Python.
O protocolo está documentado em docs/PROTOCOLO.md.
"""
import argparse
import errno
import fcntl
import glob
import json
import math
import os
import platform
import re
import select
import sys
import time

VERSAO = "0.2.0"
SYSFS = os.environ.get("JBLQ610_SYSFS", "/sys")

VID = 0x0ECB
PID_DONGLE = 0x205C
PID_CABO = 0x205B  # o próprio headset, quando ligado ao PC pelo cabo USB-C
USAGE_PAGE = bytes([0x06, 0x13, 0xFF])  # Usage Page 0xFF13 no descritor HID

# Leitura (GET_REPORT feature): id -> bytes de payload.
BATERIA, LUZ_GET, HW, FW, SIDETONE_GET, BALANCO, MIC, LINK, TIMER = (
    0x49, 0x4A, 0x50, 0x51, 0x5C, 0x62, 0x67, 0x68, 0x75)
LEITURAS = {BATERIA: 1, LUZ_GET: 1, HW: 2, FW: 12, SIDETONE_GET: 1,
            BALANCO: 1, MIC: 1, LINK: 1, TIMER: 1}

# Escrita (SET_REPORT feature). SÓ estes IDs podem ser escritos. Os demais
# incluem reset de fábrica (0x60), reboot (0x59) e gravação de firmware
# (0x53-0x58), que podem inutilizar o headset.
LUZ_SET, ANIMACAO, QUADRO, SIDETONE_SET = 0x4B, 0x4C, 0x4D, 0x5D
ESCRITAS = {LUZ_SET: 1, ANIMACAO: 3, QUADRO: 7, SIDETONE_SET: 1, TIMER: 1}

SIDETONES = {"off": 0, "baixo": 1, "medio": 2, "alto": 3}
TIMERS = {"off": 0, "30": 6, "60": 12, "120": 24}  # unidade: 5 minutos

# Efeitos 4, 5 e 6 (giros e "rise") existem no protocolo, mas são para modelos
# com anel de LED; há relato de travarem o firmware do 610. Não são oferecidos.
EFEITOS = {"respirar": 0, "solido": 1, "onda": 2, "glitch": 3}
MAX_CORES = 5

# Presets de fábrica do 610 extraídos do QuantumENGINE 2.8.6:
# (velocidade, [(r, g, b, efeito, segmento inicial)])
PRESETS_LUZ = {
    "survival": (100, [(51, 255, 204, 2, 0), (51, 255, 204, 2, 2), (255, 0, 204, 2, 4),
                       (51, 255, 204, 2, 6), (51, 255, 204, 2, 8)]),
    "dystopia": (100, [(255, 25, 0, 0, 0), (255, 127, 0, 0, 5)]),
    "sniper": (100, [(77, 128, 0, 0, 0), (0, 0, 0, 0, 4), (0, 128, 73, 0, 7)]),
    "spectrum": (60, [(30, 255, 0, 0, 0), (255, 0, 0, 0, 2), (191, 0, 134, 0, 4),
                      (51, 0, 255, 0, 6), (0, 255, 255, 0, 8)]),
}


class Erro(Exception):
    """Erro esperado, mostrado ao usuário sem traceback."""


# ---------------------------------------------------------------- transporte

def _ioc(nr, tamanho):
    # _IOC(_IOC_WRITE | _IOC_READ, 'H', nr, tamanho)
    return (3 << 30) | (tamanho << 16) | (ord("H") << 8) | nr


def _hid_id(uevent):
    m = re.search(r"^HID_ID=[0-9A-F]+:0*([0-9A-F]{4}):0*([0-9A-F]{4})$", uevent, re.M | re.I)
    return (int(m[1], 16), int(m[2], 16)) if m else None


def achar_hidraw():
    """Caminho /dev/hidrawN da interface de controle do dongle, ou None."""
    for d in sorted(glob.glob(f"{SYSFS}/class/hidraw/hidraw*")):
        try:
            with open(f"{d}/device/uevent") as f:
                if _hid_id(f.read()) != (VID, PID_DONGLE):
                    continue
            with open(f"{d}/device/report_descriptor", "rb") as f:
                if USAGE_PAGE not in f.read():
                    continue
        except OSError:
            continue
        return "/dev/" + os.path.basename(d)
    return None


def usb_presente(pid):
    for d in glob.glob(f"{SYSFS}/bus/usb/devices/*/idVendor"):
        try:
            with open(d) as f, open(d.replace("idVendor", "idProduct")) as g:
                if int(f.read(), 16) == VID and int(g.read(), 16) == pid:
                    return True
        except (OSError, ValueError):
            pass
    return False


class Headset:
    def __init__(self, caminho=None):
        self.caminho = caminho or achar_hidraw()
        if not self.caminho:
            if usb_presente(PID_CABO):
                raise Erro("O headset está no cabo USB, mas o controle é feito pelo dongle "
                           "sem fio. Conecte o dongle.")
            raise Erro("Dongle do JBL Quantum 610 (0ecb:205c) não encontrado. "
                       "Confira com: lsusb | grep 0ecb")
        try:
            self.fd = os.open(self.caminho, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError:
            raise Erro(f"Sem permissão em {self.caminho}. Reconecte o dongle; se "
                       "continuar, reinstale o jblq610 (regra udev).") from None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        os.close(self.fd)

    def _get(self, buf):
        return fcntl.ioctl(self.fd, _ioc(0x07, len(buf)), buf, True)

    def _set(self, buf):
        return fcntl.ioctl(self.fd, _ioc(0x06, len(buf)), buf, True)

    def ler(self, rid):
        """Payload do report, ou None se o firmware não o implementa."""
        n = LEITURAS[rid]
        buf = bytearray(n + 1)
        buf[0] = rid
        lidos = self._get(buf)
        # Para um ID que não implementa, o firmware devolve o report de outro
        # ID em vez de falhar. Por isso o eco do ID precisa ser conferido.
        if lidos < n + 1 or buf[0] != rid:
            return None
        return bytes(buf[1:])

    def ler1(self, rid):
        p = self.ler(rid)
        return None if p is None else p[0]

    def escrever(self, rid, *payload):
        if len(payload) != ESCRITAS.get(rid, -1):
            raise ValueError(f"escrita não permitida: 0x{rid:02x} {payload}")
        self._set(bytearray([rid, *payload]))

    def exigir_link(self):
        if self.ler1(LINK) == 0:
            raise Erro("O dongle está conectado, mas o headset está desligado ou fora de alcance.")

    def escrever_e_conferir(self, rid_set, rid_get, valor, nome):
        self.exigir_link()
        self.escrever(rid_set, valor)
        lido = None
        for _ in range(10):
            time.sleep(0.05)
            lido = self.ler1(rid_get)
            if lido == valor:
                return
        raise Erro(f"O headset não aceitou o valor de {nome} (pedi {valor}, leio {lido}).")

    def eventos(self, segundos=None):
        """Gera (instante, bytes) dos input reports até o tempo acabar."""
        fim = None if segundos is None else time.monotonic() + segundos
        while True:
            espera = None if fim is None else fim - time.monotonic()
            if espera is not None and espera <= 0:
                return
            if select.select([self.fd], [], [], espera)[0]:
                try:
                    dados = os.read(self.fd, 64)
                except BlockingIOError:
                    continue
                yield time.time(), dados


# -------------------------------------------------------------- decodificação

def nome_de(tabela, valor):
    return next((k for k, v in tabela.items() if v == valor), None)


def fmt_balanco(v):
    # O widget do QuantumENGINE desenha 16 do lado Game e 0 do lado Chat.
    if v == 8:
        return "8/16 (centro)"
    return f"{v}/16 (mais {'game' if v > 8 else 'chat'})"


def fmt_timer(v):
    return "desligado" if v == 0 else f"{v * 5} min"


def ler_estado(h):
    e = {"conectado": h.ler1(LINK) == 1, "bateria": None, "microfone_ativo": None,
         "sidetone": None, "luz": None, "auto_off_min": None, "balanco": None}
    fw = h.ler(FW)
    e["firmware_dongle"] = f"{fw[2]}.{fw[1]}.{fw[0]}" if fw else None
    e["cabo_usb_neste_pc"] = usb_presente(PID_CABO)
    if e["conectado"]:
        b = h.ler1(BATERIA)
        e["bateria"] = b if b is not None and b <= 100 else None
        m = h.ler1(MIC)
        e["microfone_ativo"] = None if m is None else m == 1
        s = h.ler1(SIDETONE_GET)
        e["sidetone"] = nome_de(SIDETONES, s)
        luz = h.ler1(LUZ_GET)
        e["luz"] = None if luz is None else luz == 1
        t = h.ler1(TIMER)
        e["auto_off_min"] = None if t is None else t * 5
        e["balanco"] = h.ler1(BALANCO)
    return e


def decodificar(d):
    """Texto legível de um input report, ou None se desconhecido."""
    if len(d) < 2:
        return None
    rid, v = d[0], d[1]
    if rid == 0x06:
        return "microfone: " + ("ativo" if v else "MUDO")
    if rid == 0x07:
        return "luz: " + ("ligada" if v else "desligada")
    if rid == 0x08 and v <= 100:
        return f"bateria: {v}%"
    if rid == 0x09:
        return "headset: " + ("conectado" if v else "desconectado")
    if rid == 0x10:
        return "game/chat: " + fmt_balanco(v)
    return None


# --------------------------------------------------------------------- luzes

def cor(texto):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", texto)
    if not m:
        raise argparse.ArgumentTypeError(f"cor inválida: {texto} (use RRGGBB, ex.: ff0080)")
    return tuple(bytes.fromhex(m[1]))


def quadros(cores, efeito):
    """Distribui as cores nos 10 segmentos como fazem os presets da JBL."""
    n = len(cores)
    return [(*c, efeito, math.ceil(10 * i / n)) for i, c in enumerate(cores)]


def aplicar_luz(h, velocidade, frames):
    # O 610 só guarda animações de vários quadros se forem enviadas com a luz
    # apagada, com a contagem antes e depois dos quadros.
    h.exigir_link()
    h.escrever(LUZ_SET, 0)
    try:
        time.sleep(0.6)
        h.escrever(ANIMACAO, 0, velocidade, len(frames))
        time.sleep(0.2)
        for i, f in enumerate(frames):
            h.escrever(QUADRO, 0, i, *f)
            time.sleep(0.1)
        h.escrever(ANIMACAO, 0, velocidade, len(frames))
        time.sleep(0.3)
    finally:
        h.escrever(LUZ_SET, 1)


# ------------------------------------------------------------------ comandos

def sim_nao(v, sim, nao):
    return "?" if v is None else sim if v else nao


def cmd_status(a):
    with Headset() as h:
        e = ler_estado(h)
    if a.json:
        print(json.dumps(e, ensure_ascii=False))
        return
    print("Headset:     " + ("conectado" if e["conectado"] else "desligado ou fora de alcance"))
    if e["conectado"]:
        bat = "?" if e["bateria"] is None else f"{e['bateria']}%"
        print("Bateria:     " + bat + (" (no cabo USB deste PC)" if e["cabo_usb_neste_pc"] else ""))
        print("Microfone:   " + sim_nao(e["microfone_ativo"], "ativo", "mudo"))
        print("Sidetone:    " + (e["sidetone"] or "?"))
        print("Luz:         " + sim_nao(e["luz"], "ligada", "desligada"))
        t = e["auto_off_min"]
        print("Auto-off:    " + ("?" if t is None else fmt_timer(t // 5)))
        print("Game/chat:   " + ("?" if e["balanco"] is None else fmt_balanco(e["balanco"])))
    print("Firmware:    " + (e["firmware_dongle"] or "?"))


def cmd_monitor(_):
    with Headset() as h:
        print("Escutando eventos do headset. Ctrl+C encerra.", flush=True)
        for t, d in h.eventos():
            print(time.strftime("%H:%M:%S", time.localtime(t)),
                  decodificar(d) or "desconhecido", f"[{d.hex(' ')}]", flush=True)


def cmd_sidetone(a):
    with Headset() as h:
        h.escrever_e_conferir(SIDETONE_SET, SIDETONE_GET, SIDETONES[a.nivel], "sidetone")
    print(f"Sidetone: {a.nivel}")


def cmd_auto_off(a):
    with Headset() as h:
        h.escrever_e_conferir(TIMER, TIMER, TIMERS[a.minutos], "auto-off")
    print("Desligamento automático: " + fmt_timer(TIMERS[a.minutos]))


def cmd_luz(a):
    with Headset() as h:
        if a.acao in ("on", "off"):
            h.escrever_e_conferir(LUZ_SET, LUZ_GET, int(a.acao == "on"), "luz")
        elif a.acao == "preset":
            aplicar_luz(h, *PRESETS_LUZ[a.nome])
        else:
            if len(a.cores) > MAX_CORES:
                raise Erro(f"No máximo {MAX_CORES} cores.")
            aplicar_luz(h, a.velocidade, quadros(a.cores, EFEITOS[a.efeito]))
    print("Pronto.")


def _escolher_eq(nome, ganhos, presets, bandas):
    """Valor de estado para um EQ a partir dos argumentos da linha de comando."""
    if nome == "off":
        return None
    if nome != "custom":
        if ganhos:
            raise Erro("Ganhos só são aceitos com 'custom'.")
        return {"preset": nome, "ganhos": list(presets[nome])}
    if len(ganhos) != len(bandas) or not all(-12 <= g <= 12 for g in ganhos):
        raise Erro(f"'custom' precisa de {len(bandas)} ganhos em dB, de -12 a 12, para as bandas: "
                   + " ".join(map(str, bandas)))
    return {"preset": "custom", "ganhos": ganhos}


def cmd_eq(a):
    from . import audio
    if a.preset == "lista":
        for n, g in audio.PRESETS_EQ.items():
            print(f"{n:15}" + " ".join(f"{x:+3d}" for x in g))
        return
    audio.mudar(eq=_escolher_eq(a.preset, a.ganhos, audio.PRESETS_EQ, audio.BANDAS))
    print(f"EQ: {a.preset}")


def cmd_surround(a):
    from . import audio
    if a.acao == "teste":
        print("Ouça: frente esquerda, centro, frente direita, lado direito, trás direita, "
              "trás esquerda, lado esquerdo.")
        audio.testar_surround()
        return
    audio.mudar(surround=a.acao == "on")
    print("Surround: " + ("ligado" if a.acao == "on" else "desligado"))


def cmd_mic(a):
    from . import audio
    if a.acao == "teste":
        print("Fale por 5 segundos...", flush=True)
        audio.testar_mic(ao_tocar=lambda: print("Tocando a gravação.", flush=True))
    elif a.acao == "eq":
        audio.mudar(mic_eq=_escolher_eq(a.preset, a.ganhos, audio.PRESETS_MIC, audio.BANDAS_MIC))
        print(f"EQ do microfone: {a.preset}")
    else:
        audio.mudar(**{"reducao" if a.acao == "ruido" else "gate": a.nivel})
        print(f"{'Redução de ruído' if a.acao == 'ruido' else 'Noise gate'}: {a.nivel}")


# ------------------------------------------------------------- teste guiado

def cmd_teste(a):
    """Roteiro para quem tem o headset; grava um relatório para análise."""
    nome = a.saida or time.strftime("relatorio-jblq610-%Y%m%d-%H%M%S.txt")
    with open(nome, "w", encoding="utf-8") as arq, Headset() as h:
        def log(txt="", tela=True):
            arq.write(txt + "\n")
            arq.flush()
            if tela:
                print(txt)

        def pergunta(txt):
            r = input(f"  >> {txt} [s/n/obs]: ").strip()
            log(f"  PERGUNTA {txt} -> {r}", tela=False)

        def etapa(titulo, instrucao, segundos, rids=()):
            log(f"\n== {titulo}")
            input(f"  {instrucao}\n  ENTER para começar ({segundos}s)... ")
            n = 0
            t0 = time.time()
            for t, d in h.eventos(segundos):
                n += 1
                log(f"  +{t - t0:5.1f}s {d.hex(' ')}  {decodificar(d) or 'desconhecido'}")
            log(f"  {n} evento(s)")
            despejo(rids)

        def despejo(rids):
            for rid in rids:
                try:
                    p = h.ler(rid)
                    log(f"  GET {rid:02x}: " + (p.hex(" ") if p else "não implementado"))
                except OSError as e:
                    log(f"  GET {rid:02x}: ERRO {e}")

        def alterar(rid_set, rid_get, valores, nome_campo, q):
            antes = h.ler1(rid_get)
            log(f"\n== {nome_campo} (valor atual: {antes})")
            if antes is None:
                log("  sem leitura; etapa pulada")
                return
            try:
                for v in valores:
                    try:
                        h.escrever_e_conferir(rid_set, rid_get, v, nome_campo)
                        log(f"  SET {rid_set:02x}={v}: OK")
                    except (Erro, OSError) as e:
                        log(f"  SET {rid_set:02x}={v}: FALHOU {e}")
                    if q:
                        pergunta(q.format(v=v))
            finally:
                h.escrever(rid_set, antes)
                time.sleep(0.3)
                log(f"  restaurado para {antes}: leio {h.ler1(rid_get)}")

        log(f"jblq610 {VERSAO} | {platform.platform()} | Python {platform.python_version()}")
        try:
            log(platform.freedesktop_os_release().get("PRETTY_NAME", "?"))
        except OSError:
            pass
        log(f"dispositivo: {h.caminho}")
        base = f"{SYSFS}/class/hidraw/{os.path.basename(h.caminho)}/device"
        with open(f"{base}/report_descriptor", "rb") as f:
            log("descritor: " + f.read().hex(), tela=False)
        log("\n== Leitura inicial")
        despejo(LEITURAS)
        h.exigir_link()
        # O número de série (report 0x61) não é lido de propósito.

        etapa("Microfone", "Aperte o botão de mudo 4 vezes, com 1s entre elas.", 10, [MIC])
        etapa("Dial Game/Chat", "Gire o dial TODO para GAME e deixe lá.", 8, [BALANCO])
        etapa("Dial Game/Chat", "Agora gire TODO para CHAT e deixe lá.", 8, [BALANCO])
        etapa("Dial Game/Chat", "Volte o dial para o centro.", 8, [BALANCO])
        alterar(SIDETONE_SET, SIDETONE_GET, (1, 2, 3, 0), "sidetone",
                "Nível {v}: fale no microfone. O retorno da sua voz combina com o nível?")
        alterar(TIMER, TIMER, (6, 12, 24, 0), "auto-off", None)
        alterar(LUZ_SET, LUZ_GET, (0, 1), "luz", "Luz {v} (0=apagada, 1=acesa). Ficou assim?")

        log("\n== Cores e efeitos")
        print("  Isto troca a animação atual. No fim volta para a de fábrica.")
        if input("  Continuar? [s/N]: ").strip().lower() == "s":
            try:
                for efeito, cores in (("solido", ["ff0000"]), ("solido", ["0000ff"]),
                                      ("respirar", ["ff0000", "00ff00"]),
                                      ("onda", ["ff0000", "0000ff"]), ("glitch", ["00ff00"])):
                    aplicar_luz(h, 100, quadros([cor(c) for c in cores], EFEITOS[efeito]))
                    log(f"  {efeito} {' '.join(cores)}")
                    pergunta(f"Os logos mostram '{efeito}' nas cores {' '.join(cores)}?")
            finally:
                aplicar_luz(h, *PRESETS_LUZ["survival"])
                log("  animação de fábrica restaurada")
        else:
            log("  pulado")
        despejo([LINK, LUZ_GET])

        etapa("Liga/desliga", "Desligue o headset, espere 5s e ligue de novo.", 30, LEITURAS)

        log("\n== PipeWire")
        try:
            from . import audio
            dump = audio.pw_dump()
            log(f"  saída: {audio.achar_no(dump, 'Audio/Sink')}")
            log(f"  microfone: {audio.achar_no(dump, 'Audio/Source')}")
            for o in dump:
                p = (o.get("info") or {}).get("props") or {}
                if "610" in str(p.get("node.description", "")) + str(p.get("node.name", "")):
                    log(f"  {p.get('media.class')} {p.get('node.name')} "
                        f"alsa.device={p.get('alsa.device')}")
        except Erro as e:
            log(f"  indisponível: {e}")
        log("\nFIM")
    print(f"\nRelatório salvo em {nome}. Envie esse arquivo.")


def montar_parser():
    p = argparse.ArgumentParser(prog="jblq610", description="Controle do JBL Quantum 610 Wireless")
    p.add_argument("--version", action="version", version=VERSAO)
    s = p.add_subparsers(dest="cmd", required=True)

    c = s.add_parser("status", help="bateria, microfone, sidetone, luz, etc.")
    c.add_argument("--json", action="store_true")
    c.set_defaults(f=cmd_status)

    s.add_parser("monitor", help="mostra eventos em tempo real").set_defaults(f=cmd_monitor)

    c = s.add_parser("sidetone", help="retorno da própria voz")
    c.add_argument("nivel", choices=SIDETONES)
    c.set_defaults(f=cmd_sidetone)

    c = s.add_parser("auto-off", help="desligamento automático, em minutos")
    c.add_argument("minutos", choices=TIMERS)
    c.set_defaults(f=cmd_auto_off)

    c = s.add_parser("luz", help="iluminação dos logos")
    c.set_defaults(f=cmd_luz)
    t = c.add_subparsers(dest="acao", required=True)
    t.add_parser("on")
    t.add_parser("off")
    x = t.add_parser("preset", help="animações de fábrica")
    x.add_argument("nome", choices=PRESETS_LUZ)
    x = t.add_parser("cor", help="de 1 a 5 cores RRGGBB")
    x.add_argument("cores", nargs="+", type=cor, metavar="RRGGBB")
    x.add_argument("--efeito", choices=EFEITOS, default="solido")
    x.add_argument("--velocidade", type=int, choices=(25, 50, 75, 100), default=100)

    from . import audio
    c = s.add_parser("eq", help="equalizador da saída")
    c.add_argument("preset", choices=["lista", "off", "custom", *audio.PRESETS_EQ])
    c.add_argument("ganhos", nargs="*", type=float)
    c.set_defaults(f=cmd_eq)

    c = s.add_parser("surround", help="surround 7.1 virtual para fone")
    c.add_argument("acao", choices=("on", "off", "teste"))
    c.set_defaults(f=cmd_surround)

    c = s.add_parser("mic", help="redução de ruído, gate e EQ do microfone")
    c.set_defaults(f=cmd_mic)
    t = c.add_subparsers(dest="acao", required=True)
    t.add_parser("ruido", help="redução de ruído").add_argument("nivel", choices=audio.REDUCAO)
    t.add_parser("gate", help="silencia abaixo de um volume").add_argument("nivel", choices=audio.GATE)
    x = t.add_parser("eq")
    x.add_argument("preset", choices=["off", "custom", *audio.PRESETS_MIC])
    x.add_argument("ganhos", nargs="*", type=float)
    t.add_parser("teste", help="grava 5 s e toca de volta")

    c = s.add_parser("teste", help="teste guiado que gera um relatório")
    c.add_argument("--saida", metavar="ARQUIVO")
    c.set_defaults(f=cmd_teste)
    return p


def main(argv=None):
    a = montar_parser().parse_args(argv)
    try:
        a.f(a)
    except Erro as e:
        print(f"Erro: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        if e.errno in (errno.ENODEV, errno.EIO, errno.EPIPE, errno.ETIMEDOUT):
            print(f"Erro: falha de comunicação com o dongle ({e.strerror}). Reconecte-o.",
                  file=sys.stderr)
            return 1
        raise
    except (KeyboardInterrupt, EOFError):
        print()
        return 130
    return 0

