"""Offline checks for the GUI data path. No browser or HTTP service required."""
import base64
import io
import json
import unittest
import wave
from concurrent.futures import ThreadPoolExecutor
import socket
from unittest.mock import patch

import gui


class InterfaceTest(unittest.TestCase):
    def test_inputs(self):
        original = gui.source({})
        encoded = gui.preview(*original)
        uploaded = gui.source(dict(image=encoded["image"],
                                   pcm=base64.b64encode(base64.b64decode(encoded["audio"])[44:])))
        self.assertEqual(original, uploaded)
        with self.assertRaises(ValueError):
            gui.address("8.8.8.8")

    def test_simulation(self):
        gui.state.clear()
        gui.work(dict(role="simulate", snr="8", offset="5000"))
        self.assertNotIn("error", gui.state)
        results = gui.state["result"]
        example = json.loads((gui.WEB/"example.json").read_text())
        for actual, saved in zip(results, example, strict=True):
            for key in ("tiles", "missing", "packets_delivered", "audio"):
                self.assertEqual(actual[key], saved[key])
        self.assertEqual(gui.state["percent"], 100)
        for result in results:
            with wave.open(io.BytesIO(base64.b64decode(result["audio"]))) as clip:
                self.assertEqual(clip.getnframes(), 40000)
        self.assertGreater(results[1]["tiles"], results[0]["tiles"])

    def test_peer_link(self):
        original = gui.source({})
        with socket.socket() as server, ThreadPoolExecutor(1) as pool:
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            def accept():
                peer, _ = server.accept()
                with peer:
                    return gui.transfer.receive(gui.transfer.SampleLink(peer))
            future = pool.submit(accept)
            with patch.object(gui, "address", return_value=server.getsockname()):
                gui.work(dict(role="send", ip="127.0.0.1", coding="1"))
            self.assertEqual(future.result(), original)


if __name__ == "__main__":
    unittest.main()
