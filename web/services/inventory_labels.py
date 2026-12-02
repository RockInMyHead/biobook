import io
from itertools import islice
import os
from pathlib import Path
import struct
from typing import Literal

from PIL import Image, ImageDraw, ImageFont
import qrcode


LabelFormat = Literal["png", "pdf", "zpl", "tspl", "escpos"]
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


def _wrap_label_text(value, font, width):
    line = ""
    for word in value.split():
        candidate = f"{line} {word}" if line else word
        if font.getlength(candidate) <= width:
            line = candidate
            continue
        if line:
            yield line
        while font.getlength(word) > width:
            end = 1
            while end < len(word) and font.getlength(word[:end + 1]) <= width:
                end += 1
            yield word[:end]
            word = word[end:]
        line = word
    if line:
        yield line


def _fit_label_text(value, font, minimum_size, width, height, max_lines=None):
    for size in range(font.size, minimum_size - 1, -1):
        candidate = font if size == font.size else font.font_variant(size=size)
        line_height = sum(candidate.getmetrics())
        limit = height // line_height
        if max_lines is not None:
            limit = min(limit, max_lines)
        lines = list(islice(_wrap_label_text(value, candidate, width), limit + 1))
        if len(lines) <= limit:
            return candidate, lines
    lines = lines[:limit]
    if lines:
        last_line = lines[-1]
        while last_line and candidate.getlength(last_line.rstrip() + "…") > width:
            last_line = last_line[:-1]
        lines[-1] = last_line.rstrip() + "…"
    return candidate, lines


def _label_bitmap(url: str, name: str, caption: str, dpi: int, *, width_mm: int, height_mm: int):
    def dots(mm):
        return round(mm * dpi / 25.4)

    width = dots(width_mm) // 8 * 8
    height = dots(height_mm)
    image = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(image)
    code = qrcode.QRCode(box_size=1, border=4)
    code.add_data(url)
    code.make(fit=True)
    base = code.make_image(fill_color="black", back_color="white").get_image().convert("L")
    landscape = width >= height * 1.4
    padding = dots(2)
    available = min(height - 2 * padding, width // 2) if landscape else min(width - 2 * padding, height - dots(13))
    side = min(dots(36), available) // base.width * base.width
    if not side:
        raise ValueError("Ссылка слишком длинная для QR-этикетки.")
    qr_x = padding if landscape else (width - side) // 2
    qr_y = (height - side) // 2 if landscape else padding
    image.paste(base.resize((side, side), Image.Resampling.NEAREST), (qr_x, qr_y))
    text_x = qr_x + side + padding if landscape else padding
    text_width = width - text_x - padding
    y = padding if landscape else qr_y + side + dots(1)
    space = height - padding - y
    caption_font, caption_lines = _fit_label_text(caption, _font(dots(2.5)), dots(1.7), text_width, space, 1)
    gap = dots(1) if caption_lines and name.strip() else 0
    reserved = sum(caption_font.getmetrics()) if caption_lines else 0
    name_font, name_lines = _fit_label_text(name, _font(dots(3.4), True), dots(1.7),
                                           text_width, max(0, space - reserved - gap))
    for font, lines in ((name_font, name_lines), (caption_font, caption_lines)):
        ascent, descent = font.getmetrics()
        for line in lines:
            anchor_x = text_x if landscape else width // 2
            draw.text((anchor_x, y + ascent), line, font=font, fill=0, anchor="ls" if landscape else "ms")
            y += ascent + descent
        y += gap if lines else 0
    return image.point(lambda pixel: 255 if pixel >= 160 else 0, "1")


def inventory_label(url: str, name: str, caption: str, output: LabelFormat, dpi: int,
                    width_mm: int = 50, height_mm: int = 60) -> bytes:
    # A nominal 58 mm receipt roll commonly provides 48 mm of printable width.
    print_width = min(width_mm, 48) if output == "escpos" else width_mm
    image = _label_bitmap(url, name, caption, dpi, width_mm=print_width, height_mm=height_mm)
    if output == "png":
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", dpi=(dpi, dpi))
        return buffer.getvalue()
    if output == "pdf":
        from reportlab.lib.units import mm
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen.canvas import Canvas

        buffer = io.BytesIO()
        width, height = width_mm * mm, height_mm * mm
        pdf = Canvas(buffer, pagesize=(width, height))
        pdf.drawImage(ImageReader(image.convert("RGB")), 0, 0, width, height)
        pdf.showPage()
        pdf.save()
        return buffer.getvalue()
    width_bytes = image.width // 8
    white_bits = image.tobytes()
    if output == "tspl":
        command = f"SIZE {width_mm} mm,{height_mm} mm\r\nCLS\r\nBITMAP 0,0,{width_bytes},{image.height},0,"
        return command.encode("ascii") + white_bits + b"\r\nPRINT 1,1\r\n"
    black_bits = white_bits.translate(_INVERT_BITS)
    if output == "zpl":
        size = len(black_bits)
        command = f"^XA^PW{image.width}^LL{image.height}^LH0,0^FO0,0^GFA,{size},{size},{width_bytes},"
        return command.encode("ascii") + black_bits.hex().upper().encode("ascii") + b"^FS^PQ1^XZ\n"
    return b"\x1b@\x1dv0\x00" + struct.pack("<HH", width_bytes, image.height) + black_bits + b"\n"
