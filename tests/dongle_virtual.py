"""Dongle virtual do JBL Quantum 610 para testes.

Firmware: modelo do comportamento documentado em docs/PROTOCOLO.md.
DispositivoUSBIP: expõe o modelo como dispositivo USB real via vhci_hcd.
"""
import socket
import struct
import threading

PROIBIDOS = {0x52, 0x53, 0x54, 0x55, 0x57, 0x58, 0x59, 0x5A, 0x60, 0x61}


class Firmware:
    def __init__(self):
        self.r = {0x49: b"\x5a", 0x4A: b"\x01", 0x50: b"\x01\x10",
                  0x51: bytes([2, 9, 1, 2, 9, 1, 0, 0, 0, 0, 0, 0]), 0x5C: b"\x00",
                  0x61: b"HO0000-XX0000000", 0x62: b"\x08", 0x67: b"\x01", 0x68: b"\x01",
                  0x75: b"\x06", 0x7C: b"\x00" * 6}
        self.escritas = []
        self.ao_emitir = lambda dados: None

    def get(self, rid, tamanho):
        # ID não implementado: devolve o report implementado anterior.
        rid = max((k for k in self.r if k <= rid), default=0x75)
        return (bytes([rid]) + self.r[rid])[:tamanho]

    def set(self, dados):
        rid, p = dados[0], bytes(dados[1:])
        self.escritas.append(bytes(dados))
        assert rid not in PROIBIDOS, f"escrita perigosa: {dados.hex()}"
        if rid == 0x4B:
            self.r[0x4A] = p
            self.ao_emitir(b"\x07" + p)
        elif rid == 0x5D:
            self.r[0x5C] = p
        elif rid == 0x75:
            self.r[0x75] = p


def _descritor_hid():
    d = bytes.fromhex("0613ff0901a101" "150026ff007508")
    for rid in (0x06, 0x07, 0x08, 0x09, 0x10):
        d += bytes([0x85, rid, 0x09, rid, 0x95, 1, 0x81, 0x02])
    for rid, n in ((0x49, 1), (0x4A, 1), (0x4B, 1), (0x4C, 3), (0x4D, 7), (0x50, 2), (0x51, 12),
                   (0x5C, 1), (0x5D, 1), (0x61, 16), (0x62, 1), (0x67, 1), (0x68, 1),
                   (0x69, 1), (0x75, 1), (0x7C, 6)):
        d += bytes([0x85, rid, 0x09, rid, 0x95, n, 0xB1, 0x02])
    return d + b"\xc0"


HID_DESC = _descritor_hid()
DEV_DESC = struct.pack("<BBHBBBBHHHBBBB", 18, 1, 0x200, 0, 0, 0, 64, 0x0ECB, 0x205C, 0x100, 1, 2, 0, 1)
_HID = struct.pack("<BBHBBBH", 9, 0x21, 0x111, 0, 1, 0x22, len(HID_DESC))
_CORPO = bytes([9, 4, 5, 0, 1, 3, 0, 0, 0]) + _HID + bytes([7, 5, 0x83, 3, 16, 0, 3])
CFG_DESC = struct.pack("<BBHBBBBB", 9, 2, 9 + len(_CORPO), 1, 1, 0, 0x80, 50) + _CORPO
TEXTOS = {1: "Harman", 2: "JBL Quantum610 Wireless"}


class DispositivoUSBIP:
    def __init__(self, fw):
        self.fw = fw
        fw.ao_emitir = self.emitir
        self.trava = threading.Lock()
        self.pendentes = []
        self.fila = []

    def conectar(self, porta=0):
        srv = socket.create_server(("127.0.0.1", 0))
        cli = socket.create_connection(srv.getsockname())
        self.s, _ = srv.accept()
        srv.close()
        threading.Thread(target=self._loop, daemon=True).start()
        with open("/sys/devices/platform/vhci_hcd.0/attach", "w") as f:
            f.write(f"{porta} {cli.fileno()} 1 2")  # velocidade 2 = full speed
        cli.close()

    def desconectar(self):
        self.s.shutdown(socket.SHUT_RDWR)

    def emitir(self, dados):
        with self.trava:
            self.fila.append(dados)
            self._escoar()

    def _escoar(self):
        while self.fila and self.pendentes:
            self._ret(self.pendentes.pop(0), 0, self.fila.pop(0))

    def _ret(self, seq, status, dados=b"", n=None):
        self.s.sendall(struct.pack(">5I5i8x", 3, seq, 0, 0, 0, status,
                                   len(dados) if n is None else n, 0, 0, 0) + dados)

    def _ler(self, n):
        b = b""
        while len(b) < n:
            c = self.s.recv(n - len(b))
            if not c:
                raise EOFError
            b += c
        return b

    def _loop(self):
        try:
            while True:
                h = self._ler(48)
                cmd, seq, _, direcao, ep = struct.unpack(">5I", h[:20])
                if cmd == 2:
                    alvo = struct.unpack(">I", h[20:24])[0]
                    with self.trava:
                        achou = alvo in self.pendentes
                        if achou:
                            self.pendentes.remove(alvo)
                        self.s.sendall(struct.pack(">5Ii24x", 4, seq, 0, 0, 0, -104 if achou else 0))
                    continue
                tam = struct.unpack(">i", h[24:28])[0]
                saida = self._ler(tam) if direcao == 0 and tam else b""
                with self.trava:
                    if ep:
                        self.pendentes.append(seq)
                        self._escoar()
                        continue
                r = self._controle(h[40:48], saida)
                with self.trava:
                    if r is None:
                        self._ret(seq, -32)
                    elif direcao:
                        self._ret(seq, 0, r[:tam])
                    else:
                        self._ret(seq, 0, n=tam)
        except (EOFError, OSError):
            pass

    def _controle(self, setup, saida):
        tipo, req, valor, indice, n = struct.unpack("<BBHHH", setup)
        alto, baixo = valor >> 8, valor & 0xFF
        if (tipo, req) in ((0x80, 6), (0x81, 6)):
            if alto == 1:
                return DEV_DESC
            if alto == 2:
                return CFG_DESC
            if alto == 0x22:
                return HID_DESC
            if alto == 3:
                t = "\u0409" if baixo == 0 else TEXTOS.get(baixo)
                if t:
                    b = t.encode("utf-16-le")
                    return bytes([len(b) + 2, 3]) + b
            return None
        if (tipo, req) == (0xA1, 1):
            assert indice == 5
            return self.fw.get(baixo, n)
        if (tipo, req) == (0x21, 9):
            assert indice == 5 and alto == 3 and baixo == saida[0], setup.hex()
            self.fw.set(saida)
            return b""
        if tipo == 0x80 and req == 0:
            return b"\0\0"
        return b"" if tipo & 0x80 == 0 else None
