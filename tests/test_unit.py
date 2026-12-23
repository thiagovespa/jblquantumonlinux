"""Testes sem hardware: python3 -m unittest discover -s tests"""
import builtins
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

AQUI = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
from dongle_virtual import HID_DESC, PROIBIDOS, Firmware  # noqa: E402

sys.dont_write_bytecode = True
_l = importlib.machinery.SourceFileLoader("jblq610", str(AQUI.parent / "jblq610"))
j = importlib.util.module_from_spec(importlib.util.spec_from_loader("jblq610", _l))
_l.exec_module(j)


class Base(unittest.TestCase):
    def setUp(self):
        self.fw = Firmware()
        self.eventos = []
        fw, evs = self.fw, self.eventos

        class Falso(j.Headset):
            def __init__(self, *_):
                self.caminho, self.fd = "/dev/hidraw9", os.open("/dev/null", os.O_RDWR)

            def _get(self, buf):
                r = fw.get(buf[0], len(buf))
                buf[:len(r)] = r
                return len(r)

            def _set(self, buf):
                fw.set(bytes(buf))
                return len(buf)

            def eventos(self, segundos=None):
                yield from ((0.0, e) for e in evs)

        for alvo, novo in ((j, {"Headset": Falso}), (j.time, {"sleep": lambda s: None})):
            for k, v in novo.items():
                p = mock.patch.object(alvo, k, v)
                p.start()
                self.addCleanup(p.stop)

    def cli(self, *args):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = j.main(list(args))
        return rc, o.getvalue(), e.getvalue()


class Protocolo(Base):
    def test_status(self):
        rc, o, _ = self.cli("status")
        self.assertEqual(rc, 0)
        for t in ("90%", "ativo", "30 min", "8/16 (centro)", "1.9.2", "ligada"):
            self.assertIn(t, o)

    def test_status_headset_desligado(self):
        self.fw.r[0x68] = b"\0"
        rc, o, _ = self.cli("status")
        self.assertEqual(rc, 0)
        self.assertIn("fora de alcance", o)
        self.assertNotIn("Bateria", o)

    def test_resposta_de_outro_id_e_descartada(self):
        del self.fw.r[0x5C]
        with j.Headset() as h:
            self.assertIsNone(h.ler(j.SIDETONE_GET))
        self.assertIn("Sidetone:    ?", self.cli("status")[1])

    def test_escritas_simples(self):
        self.assertEqual(self.cli("sidetone", "alto")[0], 0)
        self.assertEqual(self.cli("auto-off", "120")[0], 0)
        self.assertEqual(self.cli("luz", "off")[0], 0)
        self.assertEqual([w.hex() for w in self.fw.escritas], ["5d03", "7518", "4b00"])

    def test_nao_escreve_com_headset_desligado(self):
        self.fw.r[0x68] = b"\0"
        for c in (("sidetone", "alto"), ("luz", "cor", "ff0000"), ("luz", "on")):
            self.assertEqual(self.cli(*c)[0], 1)
        self.assertEqual(self.fw.escritas, [])

    def test_ids_perigosos_fora_da_lista(self):
        self.assertFalse(PROIBIDOS & set(j.ESCRITAS))
        with j.Headset() as h:
            for rid in PROIBIDOS:
                with self.assertRaises(ValueError):
                    h.escrever(rid, 1)

    def test_preset_de_luz(self):
        self.assertEqual(self.cli("luz", "preset", "dystopia")[0], 0)
        self.assertEqual([w.hex() for w in self.fw.escritas], [
            "4b00", "4c006402", "4d0000ff19000000", "4d0001ff7f000005", "4c006402", "4b01"])

    def test_segmentos_iguais_aos_presets_da_jbl(self):
        for _, f in j.PRESETS_LUZ.values():
            cores = [q[:3] for q in f]
            self.assertEqual(j.quadros(cores, f[0][3]), f)

    def test_limites_da_luz(self):
        self.assertEqual(self.cli("luz", "cor", *["ff0000"] * 6)[0], 1)
        self.assertFalse({4, 5, 6} & set(j.EFEITOS.values()))
        self.assertEqual(self.fw.escritas, [])

    def test_eventos(self):
        for h, t in (("0600", "MUDO"), ("0601", "ativo"), ("085a", "90%"), ("0900", "desconectado"),
                     ("1010", "game"), ("1000", "chat"), ("0701", "ligada")):
            self.assertIn(t, j.decodificar(bytes.fromhex(h)))
        self.assertIsNone(j.decodificar(b"\x11\x01"))
        self.assertIsNone(j.decodificar(b"\x06"))

    def test_deteccao_no_sysfs(self):
        with tempfile.TemporaryDirectory() as t:
            for n, hid, desc in (("hidraw0", "0003:0000046D:0000C52B", HID_DESC),
                                 ("hidraw1", "0003:00000ECB:0000205C", b"\x05\x0c"),
                                 ("hidraw2", "0003:00000ECB:0000205C", HID_DESC)):
                d = pathlib.Path(t, "class/hidraw", n, "device")
                d.mkdir(parents=True)
                (d / "uevent").write_text(f"DRIVER=hid-generic\nHID_ID={hid}\n")
                (d / "report_descriptor").write_bytes(desc)
            with mock.patch.object(j, "SYSFS", t):
                self.assertEqual(j.achar_hidraw(), "/dev/hidraw2")

    def test_teste_guiado_restaura_tudo(self):
        self.fw.r[0x5C] = b"\x02"
        antes = dict(self.fw.r)
        self.eventos[:] = [b"\x06\x00", b"\x11\x01"]
        with tempfile.TemporaryDirectory() as t, mock.patch.object(builtins, "input", lambda *_: "s"), \
                mock.patch.object(j, "SYSFS", t), mock.patch.object(j, "rodar", side_effect=j.Erro("x")):
            d = pathlib.Path(t, "class/hidraw/hidraw9/device")
            d.mkdir(parents=True)
            (d / "report_descriptor").write_bytes(HID_DESC)
            arq = pathlib.Path(t, "r.txt")
            rc, _, e = self.cli("teste", "--saida", str(arq))
            txt = arq.read_text()
        self.assertEqual(rc, 0, e)
        self.assertTrue(txt.rstrip().endswith("FIM"))
        self.assertIn("desconhecido", txt)
        self.assertNotIn("FALHOU", txt)
        self.assertNotIn("HO0000", txt)
        self.assertEqual(self.fw.r, antes)


class Equalizador(Base):
    def test_resposta_e_preamp(self):
        self.assertAlmostEqual(j.ganho_db((0,) * 9 + (6,), 16000), 6, places=6)
        self.assertEqual(j.preamp((0,) * 10), 0)
        for g in j.PRESETS_EQ.values():
            pico = max(j.ganho_db(g, 20 * 1.02 ** i) for i in range(340))
            self.assertLessEqual(pico + j.preamp(g), 0.05)

    def test_escolha_do_sink(self):
        P = "PipeWire:Interface:"
        dump = [
            {"id": 1, "type": P + "Device", "info": {"props": {"device.vendor.id": "0x0ecb", "device.product.id": "0x205c"}}},
            {"id": 2, "type": P + "Device", "info": {"props": {"device.vendor.id": "0x046d", "device.product.id": "0x205c"}}},
            {"id": 3, "type": P + "Node", "info": {"props": {"media.class": "Audio/Sink", "device.id": 1, "alsa.device": 1, "node.name": "chat"}}},
            {"id": 4, "type": P + "Node", "info": {"props": {"media.class": "Audio/Sink", "device.id": 1, "alsa.device": 0, "node.name": "game"}}},
            {"id": 5, "type": P + "Node", "info": {"props": {"media.class": "Audio/Sink", "device.id": 2, "node.name": "x"}}},
            {"id": 6, "type": P + "Node", "info": None}]
        self.assertEqual(j.achar_sink(dump), "game")
        self.assertIsNone(j.achar_sink(dump[1:2]))

    def test_custom(self):
        self.assertEqual(self.cli("eq", "custom", "1", "2")[0], 1)
        self.assertEqual(self.cli("eq", "custom", *["20"] * 10)[0], 1)
        with mock.patch.object(j, "eq_ligar") as m:
            self.assertEqual(self.cli("eq", "custom", "--", *["-3"] * 10)[0], 0)
            m.assert_called_once_with([-3.0] * 10)


if __name__ == "__main__":
    unittest.main()
