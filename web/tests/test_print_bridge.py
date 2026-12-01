import http.client
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from print_bridge.bridge import BridgeServer, LOCAL_HOST


class PrintBridgeTests(unittest.TestCase):
    def setUp(self):
        self.open_port = MagicMock()
        self.device = self.open_port.return_value.__enter__.return_value
        self.device.out_waiting = 0
        self.device.write.side_effect = len
        self.bridge = BridgeServer(
            (LOCAL_HOST, 0), "https://labjournal.tech", self.open_port,
            lambda: [SimpleNamespace(device="/dev/cu.test", description="Test printer")],
        )
        self.worker = threading.Thread(target=self.bridge.serve_forever, kwargs={"poll_interval": 0.02})
        self.worker.start()
        self.addCleanup(self.bridge.server_close)
        self.addCleanup(self.worker.join)
        self.addCleanup(self.bridge.shutdown)

    def request(self, method, path, *, body=None, headers=None):
        connection = http.client.HTTPConnection(LOCAL_HOST, self.bridge.server_port, timeout=3)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            reply = connection.getresponse()
            return reply.status, reply.read()
        finally:
            connection.close()

    def send(self, body=b"SIZE 50 mm,60 mm\r\nPRINT 1,1\r\n", port="/dev/cu.test", **header_overrides):
        query = urlencode({"port": port, "baud": 9600, "flow": "hardware"})
        return self.request("POST", "/print?" + query, body=body, headers={
            "Origin": self.bridge.local_origin,
            "X-BioLab-Bridge": self.bridge.token,
            "Content-Type": "application/octet-stream",
            **header_overrides,
        })

    def test_lists_ports_and_sends_exact_bytes_with_selected_settings(self):
        status, body = self.request("GET", "/ports")
        self.assertEqual(status, 200)
        self.assertIn(b"/dev/cu.test", body)
        label = b"\x1d\x76\x30\x00\x80\xff"
        self.assertEqual(self.send(label)[0], 200)
        self.assertEqual(self.open_port.call_args.args, ("/dev/cu.test",))
        self.assertEqual(self.open_port.call_args.kwargs["baudrate"], 9600)
        self.assertTrue(self.open_port.call_args.kwargs["rtscts"])
        self.device.write.assert_called_once_with(label)

    def test_rejects_rebinding_cross_origin_and_missing_token(self):
        self.assertEqual(self.request("GET", "/", headers={"Host": "external.invalid"})[0], 403)
        self.assertEqual(self.send(body=b"", Origin="https://labjournal.tech")[0], 403)
        self.assertEqual(self.send(body=b"", **{"X-BioLab-Bridge": ""})[0], 403)
        self.open_port.assert_not_called()

    def test_disconnected_and_failed_port_remain_retryable(self):
        self.assertEqual(self.send(port="/dev/cu.missing")[0], 404)
        self.open_port.side_effect = OSError("serial device unavailable")
        self.assertEqual(self.send()[0], 503)
        self.open_port.side_effect = None
        self.assertEqual(self.send()[0], 200)


if __name__ == "__main__":
    unittest.main()
