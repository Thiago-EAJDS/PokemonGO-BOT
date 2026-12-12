import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from src.captura_mumu import localizar_adb_mumu, localizar_dll, rgba_invertido_para_bgr
from src.config import Config
from src.dispositivo import DispositivoADB, criar_dispositivo


class TestConversao(unittest.TestCase):
    def test_rgba_de_baixo_para_cima(self):
        # 2x2: linha de baixo vermelha, linha de cima azul (como a DLL entrega: de baixo para cima)
        rgba = np.array([[255, 0, 0, 255], [255, 0, 0, 255],      # 1ª linha do buffer = base da tela
                         [0, 0, 255, 255], [0, 0, 255, 255]], np.uint8).reshape(-1)
        bgr = rgba_invertido_para_bgr(rgba, 2, 2)
        self.assertEqual(bgr.shape, (2, 2, 3))
        self.assertEqual(bgr[0, 0].tolist(), [255, 0, 0])   # topo: azul em BGR
        self.assertEqual(bgr[1, 0].tolist(), [0, 0, 255])   # base: vermelho em BGR


class TestFallback(unittest.TestCase):
    def test_usa_captura_rapida(self):
        cap = mock.Mock()
        cap.capturar.return_value = np.zeros((4, 4, 3), np.uint8)
        d = DispositivoADB("127.0.0.1", 16384, "x", captura=cap)
        with mock.patch.object(d, "print_adb") as adb:
            self.assertEqual(d.print().shape, (4, 4, 3))
            adb.assert_not_called()

    def test_cai_para_adb_se_dll_falhar(self):
        cap = mock.Mock()
        cap.capturar.side_effect = RuntimeError("rpc")
        d = DispositivoADB("127.0.0.1", 16384, "x", captura=cap)
        with mock.patch.object(d, "print_adb", return_value=np.ones((2, 2, 3), np.uint8)) as adb, \
                self.assertLogs("pogo.dispositivo", "WARNING"):
            d.print()
            d.print()
        self.assertEqual(adb.call_count, 2)


class TestLocalizar(unittest.TestCase):
    def test_estrutura_do_mumu(self):
        raiz = Path(tempfile.mkdtemp())
        for rel in ("nx_device/15.0/shell/sdk/external_renderer_ipc.dll", "nx_main/sdk/external_renderer_ipc.dll",
                    "nx_main/adb.exe"):
            (raiz / rel).parent.mkdir(parents=True, exist_ok=True)
            (raiz / rel).write_bytes(b"")
        self.assertEqual(localizar_dll(raiz), raiz / "nx_device/15.0/shell/sdk/external_renderer_ipc.dll")
        self.assertEqual(localizar_adb_mumu(raiz), raiz / "nx_main/adb.exe")
        self.assertIsNone(localizar_adb_mumu(None))

    def test_criar_dispositivo_prefere_adb_do_mumu(self):
        raiz = Path(tempfile.mkdtemp())
        (raiz / "nx_main").mkdir()
        (raiz / "nx_main/adb.exe").write_bytes(b"")
        cfg = Config.de_dict({"adb": {"porta": 16384}, "mumu": {"captura_rapida": False}})
        with mock.patch("src.captura_mumu.localizar_pasta_mumu", return_value=raiz):
            d = criar_dispositivo(cfg)
        self.assertEqual(d.adb_exe, str(raiz / "nx_main/adb.exe"))
        self.assertIsNone(d.captura)
        self.assertEqual(d.serial, "127.0.0.1:16384")


if __name__ == "__main__":
    unittest.main()
