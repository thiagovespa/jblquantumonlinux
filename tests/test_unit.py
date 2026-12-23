"""Testes sem hardware: python3 -m unittest discover -s tests"""
import builtins
import contextlib
import io
import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

AQUI = pathlib.Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(AQUI), str(AQUI.parent)]
from dongle_virtual import HID_DESC, PROIBIDOS, Firmware  # noqa: E402
from jblq610 import audio, nucleo as j  # noqa: E402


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
                mock.patch.object(j, "SYSFS", t), mock.patch.object(audio, "rodar", side_effect=j.Erro("x")):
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


P = "PipeWire:Interface:"
DUMP = [
    {"id": 1, "type": P + "Device", "info": {"props": {"device.vendor.id": "0x0ecb", "device.product.id": "0x205c"}}},
    {"id": 2, "type": P + "Device", "info": {"props": {"device.vendor.id": "0x046d", "device.product.id": "0x205c"}}},
    {"id": 3, "type": P + "Node", "info": {"props": {
        "media.class": "Audio/Sink", "device.id": 1, "alsa.device": 1, "node.name": "chat"}}},
    {"id": 4, "type": P + "Node", "info": {"props": {
        "media.class": "Audio/Sink", "device.id": 1, "alsa.device": 0, "node.name": "game"}}},
    {"id": 5, "type": P + "Node", "info": {"props": {"media.class": "Audio/Sink", "device.id": 2, "node.name": "x"}}},
    {"id": 6, "type": P + "Node", "info": None},
    {"id": 7, "type": P + "Node", "info": {"props": {
        "media.class": "Audio/Source", "device.id": 1, "alsa.device": 0, "node.name": "mic"}}}]


class Audio(Base):
    """aplicar() contra um PipeWire falso, que cria os nós ao reiniciar."""

    def setUp(self):
        super().setUp()
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dump, self.cmds = list(DUMP), []
        for p in (mock.patch.dict(os.environ, XDG_CONFIG_HOME=t.name, XDG_DATA_HOME=t.name),
                  mock.patch.object(audio, "pw_dump", lambda: self.dump),
                  mock.patch.object(audio, "preparar_hrir", lambda: ("/h.wav", [(20.0, 3.0), (20000.0, 3.0)])),
                  mock.patch.object(audio, "rodar", self.rodar)):
            p.start()
            self.addCleanup(p.stop)

    def rodar(self, *cmd, **_):
        self.cmds.append(cmd)
        if cmd[0] == "systemctl":
            self.dump = self.dump[:len(DUMP)] + [
                {"id": i, "type": P + "Node", "info": {"props": {"node.name": n}}}
                for i, n, c in ((90, audio.SAIDA, audio.conf_saida()), (91, audio.MIC, audio.conf_mic()))
                if os.path.exists(c)]
        return mock.Mock(returncode=0, stdout="", stderr="")

    def nomes(self):
        r = [" ".join(c[:2]) for c in self.cmds]
        self.cmds.clear()
        return r

    def test_resposta_e_preamp(self):
        self.assertAlmostEqual(audio.resposta_db(audio.filtros_eq((0,) * 9 + (6,)), 16000), 6, places=6)
        self.assertEqual(audio.preamp(audio.filtros_eq((0,) * 10)), 0)
        for g in audio.PRESETS_EQ.values():
            f = audio.filtros_eq(g)
            pico = max(audio.resposta_db(f, 20 * 1.02 ** i) for i in range(340))
            self.assertLessEqual(pico + audio.preamp(f), 0.05)

    def test_escolha_dos_dispositivos(self):
        self.assertEqual(audio.achar_no(DUMP, "Audio/Sink"), "game")
        self.assertEqual(audio.achar_no(DUMP, "Audio/Source"), "mic")
        self.assertIsNone(audio.achar_no(DUMP[1:2], "Audio/Sink"))

    def test_ciclo_da_saida(self):
        self.assertEqual(self.cli("eq", "fps")[0], 0)
        self.assertEqual(self.nomes(), ["systemctl --user", "wpctl set-default"])
        conf = pathlib.Path(audio.conf_saida()).read_text()
        self.assertIn('target.object = "game"', conf)
        self.assertNotIn("convolver", conf)
        # Mudar só ganhos não derruba o som.
        self.cli("eq", "cs2")
        self.assertEqual(self.nomes(), ["pw-cli set-param"])
        # Mesmo estado: nada a fazer.
        self.cli("eq", "cs2")
        self.assertEqual(self.nomes(), [])
        # O surround muda a estrutura, mas não rouba a saída escolhida pelo usuário.
        self.cli("surround", "on")
        self.assertEqual(self.nomes(), ["systemctl --user"])
        conf = pathlib.Path(audio.conf_saida()).read_text()
        self.assertEqual(conf.count("label = convolver"), 14)
        self.assertIn("audio.channels = 8", conf)
        self.cli("eq", "off")
        self.assertTrue(os.path.exists(audio.conf_saida()))
        self.cli("surround", "off")
        self.assertFalse(os.path.exists(audio.conf_saida()))
        self.assertEqual(audio.ler_estado(), audio.estado_padrao())

    def test_ciclo_do_microfone(self):
        self.assertEqual(self.cli("mic", "ruido", "alto")[0], 0)
        self.assertEqual(self.nomes(), ["systemctl --user", "wpctl set-default"])
        self.assertIn('target.object = "mic"', pathlib.Path(audio.conf_mic()).read_text())
        self.assertFalse(os.path.exists(audio.conf_saida()))
        self.cli("mic", "gate", "medio")
        self.assertIn('"ruido:Gate" -48.0', self.cmds[-1][-1])
        self.cli("mic", "eq", "bright")
        self.assertIn('"m3:Gain" 6.0', self.cmds[-1][-1])
        self.assertEqual(self.nomes(), ["pw-cli set-param"] * 2)
        for c in (("ruido", "off"), ("gate", "off"), ("eq", "off")):
            self.assertEqual(self.cli("mic", *c)[0], 0)
        self.assertFalse(os.path.exists(audio.conf_mic()))

    def test_dongle_ausente(self):
        self.dump = []
        rc, _, e = self.cli("eq", "fps")
        self.assertEqual(rc, 1)
        self.assertIn("dongle", e)
        self.assertFalse(os.path.exists(audio.conf_saida()))
        # Já configurado, continua editável sem o dongle.
        self.dump = list(DUMP)
        self.cli("eq", "fps")
        self.dump = []
        self.assertEqual(self.cli("eq", "cs2")[0], 0)
        self.assertIn('target.object = "game"', pathlib.Path(audio.conf_saida()).read_text())

    def test_estado_corrompido_vira_padrao(self):
        arq = pathlib.Path(os.environ["XDG_CONFIG_HOME"], "jblq610/audio.json")
        arq.parent.mkdir()
        for t in ("", "[]", '{"eq": 3}', '{"eq": {"preset": "x", "ganhos": [99]}}'):
            arq.write_text(t)
            self.assertEqual(audio.ler_estado(), audio.estado_padrao(), t)
        arq.write_text(json.dumps({"reducao": "inexistente", "gate": "alto"}))
        self.assertEqual(audio.ler_estado(), {**audio.estado_padrao(), "gate": "alto"})

    def test_custom(self):
        self.assertEqual(self.cli("eq", "custom", "1", "2")[0], 1)
        self.assertEqual(self.cli("eq", "custom", *["20"] * 10)[0], 1)
        self.assertEqual(self.cli("eq", "custom", *["nan"] * 10)[0], 1)
        self.assertEqual(self.cli("eq", "fps", "3")[0], 1)
        self.assertEqual(self.cmds, [])
        self.assertEqual(self.cli("eq", "custom", "--", *["-3"] * 10)[0], 0)
        self.assertEqual(audio.ler_estado()["eq"], {"preset": "custom", "ganhos": [-3.0] * 10})
        self.assertEqual(self.cli("mic", "eq", "custom", "--", *["-2"] * 5)[0], 0)
        self.assertEqual(audio.ler_estado()["mic_eq"]["ganhos"], [-2.0] * 5)

    def test_testes_exigem_efeito_ligado(self):
        for c in (("surround", "teste"), ("mic", "teste")):
            self.assertEqual(self.cli(*c)[0], 1)


if __name__ == "__main__":
    unittest.main()
