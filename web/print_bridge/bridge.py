"""Connect a local Lab-Journal Print Bridge using the code shown in print settings."""

import argparse
import base64
import json
import re
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

if __package__:
    from .destinations import print_system, raw_address, send_raw, system_printers
else:
    from destinations import print_system, raw_address, send_raw, system_printers


MAX_LABEL_BYTES = 384 * 1024
BAUD_RATES = {9600, 19200, 38400, 57600, 115200}
MAC_SYSTEM_PORTS = {
    f"/dev/{prefix}.{name}"
    for prefix in ("cu", "tty")
    for name in ("debug-console", "bluetooth-incoming-port", "wlan-debug")
}


def printer_ports(list_ports):
    return sorted(
        (port for port in list_ports() if port.device.lower() not in MAC_SYSTEM_PORTS),
        key=lambda port: (getattr(port, "vid", None) is None, port.device),
    )


def print_serial(open_serial, list_ports, port, baud, flow, label):
    if not label or baud not in BAUD_RATES or flow not in {"none", "hardware"}:
        raise ValueError("settings")
    if port not in {device.device for device in printer_ports(list_ports)}:
        raise LookupError("port")
    timeout = 10 + len(label) * 10 / baud  # 8N1 uses ten bits per byte.
    with open_serial(port, baudrate=baud, write_timeout=timeout, rtscts=flow == "hardware") as device:
        if device.write(label) != len(label):
            raise OSError("incomplete serial write")
        deadline = time.monotonic() + timeout
        while device.out_waiting:
            if time.monotonic() >= deadline:
                raise TimeoutError("serial output did not drain")
            time.sleep(0.02)


def execute(job, open_serial, list_ports):
    mode = job["mode"]
    try:
        if mode == "discover":
            ports = [{"id": port.device[:256], "name": (port.description or "")[:256]}
                     for port in printer_ports(list_ports)[:100]]
            try:
                printers = [name[:256] for name in system_printers()[:100]]
            except (OSError, ValueError, subprocess.SubprocessError):
                return {"ok": True, "ports": ports, "queues_unavailable": True}
            return {"ok": True, "ports": ports, "printers": printers}
        label = base64.b64decode(job.get("label", ""), validate=True)
        if len(label) > MAX_LABEL_BYTES:
            raise ValueError("label too large")
        if mode == "serial":
            print_serial(open_serial, list_ports, job["serial_port"], job["baud"], job["flow"], label)
        elif mode == "system":
            width, height = job["width"], job["height"]
            if not (30 <= width <= 100 and 20 <= height <= 100):
                raise ValueError("paper")
            print_system(job["queue"], label, width, height)
        elif mode == "raw":
            if job["action"] not in {"print", "test", "check", "text"}:
                raise ValueError("action")
            send_raw(raw_address(job["host"], job["port"]), job["action"], label)
        else:
            raise ValueError("mode")
    except (KeyError, ValueError):
        return {"ok": False, "error": "settings"}
    except LookupError:
        return {"ok": False, "error": "port"}
    except (OSError, subprocess.SubprocessError):
        return {"ok": False, "error": {"serial": "serial", "system": "queues", "raw": "network",
                                       "discover": "serial"}[mode]}
    return {"ok": True}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class BridgeClient:
    def __init__(self, origin):
        self.base = origin + "/api/print-bridge/agent/"
        self.opener = build_opener(NoRedirect())
        self.token = None

    def send(self, path, body=None):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = json.dumps(body if body is not None else {}).encode()
        with self.opener.open(Request(self.base + path, data=data, headers=headers), timeout=15) as result:
            return json.loads(result.read(600 * 1024))

    def run(self, open_serial, list_ports):
        result = None
        offline = False
        while True:
            try:
                if result is not None:
                    self.send("result", result)
                    result = None
                job = self.send("job")["job"]
                if offline:
                    print("Соединение с Lab-Journal восстановлено.", flush=True)
                    offline = False
            except HTTPError as error:
                if error.code == 401:
                    return
                if error.code == 404 and result is not None:
                    result = None
                time.sleep(2)
                continue
            except (OSError, ValueError):
                if not offline:
                    print("Нет связи с Lab-Journal. Восстанавливаем подключение…", flush=True)
                    offline = True
                time.sleep(2)
                continue
            if job is not None:
                result = {"id": job["id"], **execute(job, open_serial, list_ports)}


def main():
    from serial import Serial
    from serial.tools.list_ports import comports

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-origin", default="https://labjournal.tech")
    args = parser.parse_args()
    origin = urlsplit(args.site_origin)
    if (origin.scheme not in {"https", "http"} or not origin.hostname or origin.username is not None
            or args.site_origin != f"{origin.scheme}://{origin.netloc}"
            or (origin.scheme == "http" and origin.hostname not in {"127.0.0.1", "localhost"})):
        parser.error("Use an HTTPS site origin, or an HTTP loopback origin for development.")

    try:
        print("Lab-Journal Print Bridge", flush=True)
        while True:
            code = input("Введите код из настроек печати Lab-Journal: ").strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{20}", code):
                print("Введите код целиком или получите новый код на сайте.", flush=True)
                continue
            client = BridgeClient(args.site_origin)
            try:
                client.token = client.send("pair", {"code": code})["token"]
            except HTTPError as error:
                print("Код недействителен. Получите новый код на сайте." if error.code == 401
                      else "Сайт недоступен. Повторите подключение.", flush=True)
                continue
            except (OSError, ValueError):
                print("Нет связи с Lab-Journal. Проверьте подключение и повторите.", flush=True)
                continue
            print("Подключено. Оставьте это окно открытым. Ctrl+C завершает работу.", flush=True)
            client.run(Serial, comports)
            print("Подключение завершилось. Получите новый код в настройках печати.", flush=True)
    except (KeyboardInterrupt, EOFError):
        pass


if __name__ == "__main__":
    main()
