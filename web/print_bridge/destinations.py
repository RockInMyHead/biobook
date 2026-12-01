"""System queues and explicitly selected LAN label printers."""

import ipaddress
import json
import os
import socket
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


LAN_RANGES = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16")))
SYSTEM_TIMEOUT = 15
TEST_TEXT = b"Lab-Journal RAW print test\r\n\r\n"


def _powershell(*arguments, env=None):
    return subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", *arguments],
        env=env, encoding="utf-8", timeout=SYSTEM_TIMEOUT, creationflags=subprocess.CREATE_NO_WINDOW,
    )


def system_printers():
    if os.name == "nt":
        output = _powershell(
            "-Command",
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
            "ConvertTo-Json -Compress -InputObject @(Get-CimInstance Win32_Printer -ErrorAction Stop | "
            "Select-Object -ExpandProperty Name)",
        )
        return json.loads(output)
    output = subprocess.check_output(["lpstat", "-e"], encoding="utf-8", timeout=SYSTEM_TIMEOUT)
    return [queue for queue in output.splitlines() if queue.strip()]


def print_system(name, label, width, height):
    if name not in system_printers():
        raise ValueError("printer")
    if not label.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("format")
    with TemporaryDirectory(prefix="lab-journal-label-") as workdir:
        image = Path(workdir) / "label.png"
        image.write_bytes(label)
        if os.name == "nt":
            script = Path(__file__).with_name("print-windows.ps1").read_text(encoding="utf-8")
            _powershell("-Command", script, env={
                **os.environ, "LAB_JOURNAL_QUEUE": name, "LAB_JOURNAL_LABEL": str(image),
                "LAB_JOURNAL_WIDTH": str(width), "LAB_JOURNAL_HEIGHT": str(height),
            })
        else:
            subprocess.check_output(
                ["lp", "-d", name, "-t", "Lab-Journal QR", "-o", f"media=Custom.{width}x{height}mm",
                 "-o", "fit-to-page", str(image)],
                timeout=SYSTEM_TIMEOUT,
            )


def raw_address(host, port):
    ip = ipaddress.IPv4Address(host)
    if not any(ip in prefix for prefix in LAN_RANGES) or not 1 <= port <= 65535:
        raise ValueError("address")
    return str(ip), port


def send_raw(address, action, label):
    if action in {"print", "test"} and not (label.startswith(b"SIZE ") and label.endswith(b"PRINT 1,1\r\n")):
        raise ValueError("format")
    with socket.create_connection(address, timeout=5) as printer:
        if action != "check":
            printer.sendall(TEST_TEXT if action == "text" else label)
