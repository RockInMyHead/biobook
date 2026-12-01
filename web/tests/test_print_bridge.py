import base64
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from print_bridge.bridge import execute
from services.print_bridge_relay import BridgeError, CLAIM_TTL, ONLINE_TTL, PAIR_TTL, PrintBridgeRelay


def port(device, description, vid=None):
    return SimpleNamespace(device=device, description=description, vid=vid)


class PrintBridgeTests(unittest.TestCase):
    def setUp(self):
        self.open_port = MagicMock()
        self.device = self.open_port.return_value.__enter__.return_value
        self.device.out_waiting = 0
        self.device.write.side_effect = len
        self.list_ports = lambda: [
            port("/dev/cu.debug-console", "n/a"),
            port("/dev/cu.Bluetooth-Incoming-Port", "n/a"),
            port("/dev/cu.usbserial-A01", "USB Serial", 0x0403),
        ]

    def test_lists_printer_ports_and_excludes_mac_system_ports(self):
        with patch("print_bridge.bridge.system_printers", return_value=["Zebra"]):
            result = execute({"mode": "discover"}, self.open_port, self.list_ports)
        self.assertEqual(result["ports"], [{"id": "/dev/cu.usbserial-A01", "name": "USB Serial"}])
        self.assertEqual(result["printers"], ["Zebra"])

    def test_only_writes_to_a_detected_printer_port(self):
        label = b"\x1d\x76\x30\x00\x80\xff"
        job = {"mode": "serial", "serial_port": "/dev/cu.debug-console", "baud": 9600,
               "flow": "hardware", "label": base64.b64encode(label).decode()}
        self.assertEqual(execute(job, self.open_port, self.list_ports), {"ok": False, "error": "port"})
        self.open_port.assert_not_called()
        job["serial_port"] = "/dev/cu.usbserial-A01"
        self.assertEqual(execute(job, self.open_port, self.list_ports), {"ok": True})
        self.assertEqual(self.open_port.call_args.args, ("/dev/cu.usbserial-A01",))
        self.assertEqual(self.open_port.call_args.kwargs["baudrate"], 9600)
        self.assertTrue(self.open_port.call_args.kwargs["rtscts"])
        self.device.write.assert_called_once_with(label)

    def test_raw_only_uses_the_selected_local_address(self):
        with patch("print_bridge.bridge.send_raw") as send_raw:
            job = {"mode": "raw", "host": "192.168.10.8", "port": 9100, "action": "check"}
            self.assertEqual(execute(job, self.open_port, self.list_ports), {"ok": True})
            send_raw.assert_called_once_with(("192.168.10.8", 9100), "check", b"")
            for host in ("127.0.0.1", "8.8.8.8", "printer.example.org"):
                self.assertEqual(execute({**job, "host": host}, self.open_port, self.list_ports)["error"], "settings")
            self.assertEqual(send_raw.call_count, 1)

    def test_system_queue_gets_the_selected_dimensions(self):
        label = b"\x89PNG\r\n\x1a\n"
        job = {"mode": "system", "queue": "Зебра", "width": 60, "height": 30,
               "label": base64.b64encode(label).decode()}
        with patch("print_bridge.bridge.print_system") as print_system:
            self.assertEqual(execute(job, self.open_port, self.list_ports), {"ok": True})
            print_system.assert_called_once_with("Зебра", label, 60, 30)


class PrintBridgeRelayTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.relay = PrintBridgeRelay(now=lambda: self.now)

    def test_one_time_pairing_and_expiration(self):
        code = self.relay.start("session")
        self.assertEqual(self.relay.status("session"), "waiting")
        self.now = PAIR_TTL
        with self.assertRaises(BridgeError):
            self.relay.pair(code)
        code = self.relay.start("session")
        token = self.relay.pair(code)
        with self.assertRaises(BridgeError):
            self.relay.pair(code)
        self.now += ONLINE_TTL
        self.assertEqual(self.relay.status("session"), "offline")
        self.assertIsNone(self.relay.poll(token))
        self.assertEqual(self.relay.status("session"), "online")

    def test_claim_once_and_scope_results_to_the_owner(self):
        token = self.relay.pair(self.relay.start("session"))
        job = self.relay.submit("session", {"mode": "serial", "label": "exact payload"})
        self.assertEqual(self.relay.status("session"), "busy")
        self.assertEqual(self.relay.poll(token), {"id": job, "mode": "serial", "label": "exact payload"})
        self.assertIsNone(self.relay.poll(token))
        self.relay.complete(token, job, {"ok": True})
        self.relay.complete(token, job, {"ok": False})
        self.assertEqual(self.relay.result("session", job), {"ok": True})
        with self.assertRaises(BridgeError):
            self.relay.result("other login session", job)

    def test_expired_job_is_never_delivered_and_disconnect_revokes_access(self):
        token = self.relay.pair(self.relay.start("session"))
        job = self.relay.submit("session", {"mode": "serial"})
        self.now = CLAIM_TTL
        self.assertIsNone(self.relay.poll(token))
        self.assertEqual(self.relay.result("session", job), {"ok": False, "error": "job-timeout"})
        self.relay.disconnect("session")
        with self.assertRaises(BridgeError):
            self.relay.poll(token)


if __name__ == "__main__":
    unittest.main()
