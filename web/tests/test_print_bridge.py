import http.client
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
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
        return self.job("/print", {"port": port, "baud": 9600, "flow": "hardware"}, body, **header_overrides)

    def job(self, path, settings, body, **header_overrides):
        return self.request("POST", path + "?" + urlencode(settings), body=body, headers={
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

    def test_raw_only_uses_the_selected_local_address(self):
        with patch("print_bridge.bridge.send_raw") as send_raw:
            target = {"host": "192.168.10.8", "port": 9100, "action": "check"}
            self.assertEqual(self.job("/raw", target, b"")[0], 200)
            send_raw.assert_called_once_with(("192.168.10.8", 9100), "check", b"")
            for host in ("127.0.0.1", "8.8.8.8", "printer.example.org"):
                self.assertEqual(self.job("/raw", {**target, "host": host}, b"")[0], 400)
            self.assertEqual(send_raw.call_count, 1)

    def test_system_queue_gets_the_selected_dimensions(self):
        label = b"\x89PNG\r\n\x1a\n"
        with patch("print_bridge.bridge.system_printers", return_value=["Зебра"]), \
                patch("print_bridge.bridge.print_system") as print_system:
            self.assertEqual(self.request("GET", "/printers")[0], 200)
            self.assertEqual(self.job("/system", {"name": "Зебра", "width": 60, "height": 30}, label)[0], 200)
            print_system.assert_called_once_with("Зебра", label, 60, 30)


if __name__ == "__main__":
    unittest.main()
