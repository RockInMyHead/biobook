import io
import os
from pathlib import Path
import struct
from typing import Literal

from PIL import Image, ImageDraw, ImageFont
import qrcode


LabelFormat = Literal["png", "zpl", "tspl", "escpos"]
_INVERT_BITS = bytes.maketrans(bytes(range(256)), bytes(range(255, -1, -1)))


def _font(size: int, bold: bool = False):
    windows_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    candidates = (
        os.environ.get("PDF_EXPORT_BOLD_FONT" if bold else "PDF_EXPORT_FONT", ""),
        Path("/usr/share/fonts/truetype/dejavu") / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
        windows_fonts / ("arialbd.ttf" if bold else "arial.ttf"),
        Path("/System/Library/Fonts/Supplemental") / ("Arial Bold.ttf" if bold else "Arial.ttf"),
    )
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return ImageFont.truetype(str(candidate), size)
    raise RuntimeError("Не найден шрифт для QR-этикетки.")


def _label_bitmap(url: str, name: str, caption: str, dpi: int, *, width_mm: int):
    def dots(mm):
        return round(mm * dpi / 25.4)

    width = dots(width_mm) // 8 * 8
    image = Image.new("L", (width, dots(60)), 255)
    draw = ImageDraw.Draw(image)
    code = qrcode.QRCode(box_size=1, border=4)
    code.add_data(url)
    code.make(fit=True)
    base = code.make_image(fill_color="black", back_color="white").get_image().convert("L")
    side = (dots(36) // base.width) * base.width
    if not side:
        raise ValueError("Ссылка слишком длинная для QR-этикетки.")
    image.paste(base.resize((side, side), Image.Resampling.NEAREST), ((width - side) // 2, dots(2)))
    y = dots(41)
    max_width = width - 2 * dots(2)
    for value, font, lines in ((name, _font(dots(3.7), True), 2), (caption, _font(dots(2.8)), 1)):
        ascent, descent = font.getmetrics()
        remaining = " ".join(value.split())
        for index in range(lines):
            if not remaining:
                break
            if draw.textlength(remaining, font=font) > max_width:
                count = 0
                suffix = "…" if index == lines - 1 else ""
                while count < len(remaining) and draw.textlength(remaining[:count + 1] + suffix, font=font) <= max_width:
                    count += 1
                if not suffix and " " in remaining[:count]:
                    count = remaining.rfind(" ", 0, count)
                line = remaining[:count].rstrip() + suffix
                remaining = remaining[count:].lstrip()
            else:
                line, remaining = remaining, ""
            draw.text((width // 2, y + ascent), line, font=font, fill=0, anchor="ms")
            y += ascent + descent
        y += dots(1)
    return image.point(lambda pixel: 255 if pixel >= 160 else 0, "1")


def inventory_label(url: str, name: str, caption: str, output: LabelFormat, dpi: int) -> bytes:
    # A nominal 58 mm receipt roll commonly provides 48 mm of printable width.
    image = _label_bitmap(url, name, caption, dpi, width_mm=48 if output == "escpos" else 50)
    if output == "png":
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", dpi=(dpi, dpi))
        return buffer.getvalue()
    width_bytes = image.width // 8
    white_bits = image.tobytes()
    if output == "tspl":
        command = f"SIZE 50 mm,60 mm\r\nCLS\r\nBITMAP 0,0,{width_bytes},{image.height},0,"
        return command.encode("ascii") + white_bits + b"\r\nPRINT 1,1\r\n"
    black_bits = white_bits.translate(_INVERT_BITS)
    if output == "zpl":
        size = len(black_bits)
        command = f"^XA^PW{image.width}^LL{image.height}^LH0,0^FO0,0^GFA,{size},{size},{width_bytes},"
        return command.encode("ascii") + black_bits.hex().upper().encode("ascii") + b"^FS^PQ1^XZ\n"
    return b"\x1b@\x1dv0\x00" + struct.pack("<HH", width_bytes, image.height) + black_bits + b"\n"
