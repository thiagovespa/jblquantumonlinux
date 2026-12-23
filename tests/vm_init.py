"""PID 1 da VM de teste: pluga o dongle virtual e exercita o jblq610 real."""
import glob
import json
import os
import subprocess
import sys
import time
import traceback

for t, d in (("proc", "/proc"), ("sysfs", "/sys"), ("devtmpfs", "/dev"), ("tmpfs", "/run"), ("tmpfs", "/tmp")):
    os.makedirs(d, exist_ok=True)
    subprocess.run(["mount", "-t", t, t, d])
sys.path.insert(0, "/src/tests")
sys.dont_write_bytecode = True


def subir_lo():
    import fcntl
    import socket
    import struct
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    fcntl.ioctl(s, 0x8914, struct.pack("16sH14x", b"lo", 0x1 | 0x40))


def cli(*a, rc=0):
    r = subprocess.run(["jblq610", *a], capture_output=True, text=True, timeout=20)
    print("$ jblq610", *a, f"-> {r.returncode}\n{r.stdout}{r.stderr}", end="", flush=True)
    assert r.returncode == rc, f"rc {r.returncode}, esperado {rc}"
    return r.stdout + r.stderr


def esperar(f, seg=10):
    fim = time.time() + seg
    while time.time() < fim:
        v = f()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError("tempo esgotado")


def testar():
    from dongle_virtual import DispositivoUSBIP, Firmware
    print("kernel", os.uname().release)
    subir_lo()
    for m in ("usbhid", "hid-generic", "vhci-hcd"):
        subprocess.run(["modprobe", m], check=True)
    subprocess.Popen(["/usr/lib/systemd/systemd-udevd"], stderr=subprocess.DEVNULL)
    time.sleep(1)
    debs = glob.glob("/src/dist/*.deb")
    subprocess.run(["dpkg", "-i", *debs] if debs else ["sh", "/src/instalar.sh"], check=True)
    assert "não encontrado" in cli("status", rc=1)

    fw = Firmware()
    usb = DispositivoUSBIP(fw)
    usb.conectar()
    esperar(lambda: os.path.exists("/dev/hidraw0"))
    subprocess.run(["udevadm", "settle", "-t", "5"])
    info = subprocess.run(["udevadm", "info", "/dev/hidraw0"], capture_output=True, text=True).stdout
    assert "uaccess" in info, info
    print("regra udev: tag uaccess aplicada")

    e = json.loads(cli("status", "--json"))
    assert e["conectado"] and e["bateria"] == 90 and e["firmware_dongle"] == "1.9.2" \
        and e["auto_off_min"] == 30 and e["sidetone"] == "off", e
    for n in ("baixo", "medio", "alto", "off"):
        cli("sidetone", n)
    cli("auto-off", "60")
    cli("luz", "off")
    cli("luz", "on")
    fw.escritas.clear()
    cli("luz", "cor", "ff0000", "0000ff", "--efeito", "onda", "--velocidade", "50")
    assert [w.hex() for w in fw.escritas] == ["4b00", "4c003202", "4d0000ff00000200", "4d00010000ff0205",
                                              "4c003202", "4b01"], fw.escritas

    m = subprocess.Popen(["jblq610", "monitor"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    m.stdout.readline()
    time.sleep(0.5)
    for d in (b"\x06\x00", b"\x10\x10", b"\x08\x55"):
        usb.emitir(d)
        linha = m.stdout.readline()
        print("evento", linha, end="")
        assert d.hex(" ") in linha
    fw.r[0x68] = b"\0"
    assert "desligado" in cli("sidetone", "alto", rc=1)
    usb.desconectar()
    assert m.wait(10) == 1
    print("monitor ao remover o dongle:", m.stdout.read().strip())
    esperar(lambda: not os.path.exists("/dev/hidraw0"))
    cli("status", rc=1)
    print("RESULTADO: OK")


try:
    testar()
except BaseException:
    traceback.print_exc()
    subprocess.run("dmesg | tail -25", shell=True)
    print("RESULTADO: FALHA")
sys.stdout.flush()
sys.stderr.flush()
os.sync()
with open("/proc/sysrq-trigger", "w") as f:
    f.write("o")
time.sleep(10)
