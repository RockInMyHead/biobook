"""Bundle a native Lab-Journal Print Bridge for the current runner."""

import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "web" / "print_bridge"
NAME = "Lab-Journal-Print-Bridge"
ASSETS = ("index.html", "bridge.css", "bridge.js", "print-windows.ps1")


def main(platform):
    dist = ROOT / "dist-print-bridge"
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--name", NAME,
               "--distpath", str(dist), "--workpath", str(dist / "build"), "--specpath", str(dist)]
    for asset in ASSETS:
        command.extend(("--add-data", f"{BRIDGE / asset}:."))
    subprocess.run([*command, str(BRIDGE / "bridge.py")], check=True)
    binary = dist / (NAME + (".exe" if os.name == "nt" else ""))
    subprocess.run([str(binary), "--help"], check=True, timeout=45)

    readme = (
        "Lab-Journal Print Bridge\n\n"
        "Распакуйте архив и запустите " + binary.name + ". Оставьте его окно открытым.\n"
        "На Linux для системных очередей нужны команды CUPS lp и lpstat.\n"
        "В карточке Lab-Journal откройте Настройки печати и выберите способ подключения.\n"
        "Приложение принимает печать из Lab-Journal (https://labjournal.tech).\n"
    )
    with ZipFile(dist / f"{platform}.zip", "w", ZIP_DEFLATED) as archive:
        archive.write(binary, binary.name)
        archive.writestr("README.txt", readme)


if __name__ == "__main__":
    main(sys.argv[1])
