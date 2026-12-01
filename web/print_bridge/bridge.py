"""Loopback-only bridge for Lab-Journal labels."""

import argparse
import hmac
import json
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

if __package__:
    from .destinations import print_system, raw_address, send_raw, system_printers
else:
    from destinations import print_system, raw_address, send_raw, system_printers


LOCAL_HOST = "127.0.0.1"
LOCAL_PORT = 37941
MAX_LABEL_BYTES = 384 * 1024
BAUD_RATES = {9600, 19200, 38400, 57600, 115200}
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/bridge.js": ("bridge.js", "text/javascript; charset=utf-8"),
    "/bridge.css": ("bridge.css", "text/css; charset=utf-8"),
}


class BridgeServer(ThreadingHTTPServer):
    def __init__(self, address, site_origin, open_serial, list_ports):
        super().__init__(address, BridgeHandler)
        self.site_origin = site_origin
        self.local_host = f"{LOCAL_HOST}:{self.server_port}"
        self.local_origin = f"http://{self.local_host}"
        self.token = secrets.token_urlsafe(32)
        self.open_serial = open_serial
        self.list_ports = list_ports
        self.print_lock = threading.Lock()


class BridgeHandler(BaseHTTPRequestHandler):
    timeout = 8
    server: BridgeServer

    def log_message(self, *_):
        pass

    def reply(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def reply_json(self, status, value):
        self.reply(status, "application/json", json.dumps(value).encode())

    def is_local_host(self):
        return self.headers.get_all("Host") == [self.server.local_host]

    def do_GET(self):
        if not self.is_local_host():
            return self.reply_json(403, {"error": "forbidden"})
        path = urlsplit(self.path).path
        if path == "/ports":
            try:
                ports = [{"id": port.device, "name": port.description} for port in self.server.list_ports()]
            except OSError:
                return self.reply_json(503, {"error": "ports"})
            return self.reply_json(200, ports)
        if path == "/printers":
            try:
                return self.reply_json(200, system_printers())
            except (OSError, ValueError, subprocess.SubprocessError):
                return self.reply_json(503, {"error": "queues"})
        if path not in FILES:
            return self.reply_json(404, {"error": "not-found"})
        filename, content_type = FILES[path]
        body = Path(__file__).with_name(filename).read_bytes()
        if path == "/":
            body = body.replace(b"{{TOKEN}}", self.server.token.encode())
            body = body.replace(b"{{SITE_ORIGIN}}", self.server.site_origin.encode())
        self.reply(200, content_type, body)

    def do_POST(self):
        token = self.headers.get("X-BioLab-Bridge", "")
        if (not self.is_local_host() or self.headers.get_all("Origin") != [self.server.local_origin]
                or not token.isascii() or not hmac.compare_digest(token, self.server.token)):
            return self.reply_json(403, {"error": "forbidden"})
        request = urlsplit(self.path)
        if request.path not in {"/print", "/raw", "/system"}:
            return self.reply_json(404, {"error": "not-found"})
        if self.headers.get("Content-Type") != "application/octet-stream" or self.headers.get("Transfer-Encoding"):
            return self.reply_json(415, {"error": "format"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            settings = parse_qs(request.query, strict_parsing=True, max_num_fields=3)
        except ValueError:
            return self.reply_json(400, {"error": "settings"})
        if not 0 <= length <= MAX_LABEL_BYTES:
            return self.reply_json(400, {"error": "settings"})
        try:
            label = self.rfile.read(length)
        except TimeoutError:
            return self.reply_json(408, {"error": "incomplete"})
        if len(label) != length:
            return self.reply_json(400, {"error": "incomplete"})
        if not self.server.print_lock.acquire(blocking=False):
            return self.reply_json(409, {"error": "busy"})
        try:
            if request.path == "/print":
                self.print_serial(settings, label)
            elif request.path == "/raw":
                self.print_raw(settings, label)
            else:
                self.print_queue(settings, label)
        except (KeyError, ValueError):
            return self.reply_json(400, {"error": "settings"})
        except LookupError:
            return self.reply_json(404, {"error": "port"})
        except (OSError, subprocess.SubprocessError):
            error = {"/print": "serial", "/raw": "network", "/system": "queues"}[request.path]
            return self.reply_json(503, {"error": error})
        finally:
            self.server.print_lock.release()
        self.reply_json(200, {"ok": True})

    def print_serial(self, settings, label):
        (port,) = settings["port"]
        (baud,) = settings["baud"]
        (flow,) = settings["flow"]
        baud = int(baud)
        if not label or baud not in BAUD_RATES or flow not in {"none", "hardware"}:
            raise ValueError("settings")
        if not any(port == available.device for available in self.server.list_ports()):
            raise LookupError("port")
        transfer_timeout = 10 + len(label) * 10 / baud  # 8N1 uses ten bits per byte.
        with self.server.open_serial(port, baudrate=baud, write_timeout=transfer_timeout,
                                     rtscts=flow == "hardware") as device:
            if device.write(label) != len(label):
                raise OSError("incomplete serial write")
            deadline = time.monotonic() + transfer_timeout
            while device.out_waiting:
                if time.monotonic() >= deadline:
                    raise TimeoutError("serial output did not drain")
                time.sleep(0.02)

    def print_raw(self, settings, label):
        (host,) = settings["host"]
        (port,) = settings["port"]
        (action,) = settings["action"]
        if action not in {"print", "test", "check", "text"}:
            raise ValueError("action")
        send_raw(raw_address(host, int(port)), action, label)

    def print_queue(self, settings, label):
        (name,) = settings["name"]
        (width,) = settings["width"]
        (height,) = settings["height"]
        width, height = int(width), int(height)
        if not (30 <= width <= 100 and 20 <= height <= 100):
            raise ValueError("paper")
        print_system(name, label, width, height)


def main():
    from serial import Serial
    from serial.tools.list_ports import comports

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-origin", default="https://labjournal.tech")
    args = parser.parse_args()
    origin = urlsplit(args.site_origin)
    if (origin.scheme not in {"https", "http"} or not origin.hostname or origin.username is not None
            or args.site_origin != f"{origin.scheme}://{origin.netloc}"
            or not all(char.isascii() and (char.isalnum() or char in ".:-") for char in origin.netloc)
            or (origin.scheme == "http" and origin.hostname not in {"127.0.0.1", "localhost"})):
        parser.error("Use an HTTPS site origin, or an HTTP loopback origin for development.")

    try:
        with BridgeServer((LOCAL_HOST, LOCAL_PORT), args.site_origin, Serial, comports) as bridge:
            print(f"BioLab Print Bridge: {bridge.local_origin}", flush=True)
            print("Keep this window open while printing. Press Ctrl+C to stop.", flush=True)
            bridge.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as error:
        parser.exit(1, f"Could not start BioLab Print Bridge: {error}\n")


if __name__ == "__main__":
    main()
