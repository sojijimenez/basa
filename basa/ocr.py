"""Reading text from a page, or from a box on a page.

A PDF that already carries text gives that text straight back (exact). Pictures and scanned pages go through
Tesseract, which is built into PyMuPDF and runs offline, in English and Spanish. Nothing leaves the computer.
"""
import os
import sys

import numpy as np
import pymupdf

LANGUAGES = "spa+eng"  # Spanish first keeps accents (García, Martínez); English reads just as well
PDF_DPI = 300  # scanned PDF pages are drawn at this resolution before OCR


def resource_dir():
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "resources")


def tessdata_dir():
    return os.path.join(resource_dir(), "tessdata")


def open_source(data, filetype=None):
    """Open PDF or picture bytes. Pictures (including multi-page TIFF faxes) become a PDF with one page per picture.
    Returns (doc, is_picture)."""
    src = pymupdf.open(stream=data, filetype=filetype)
    if src.is_pdf:
        return src, False
    return pymupdf.open("pdf", src.convert_to_pdf()), True


def ocr_dpi(page, is_picture):
    """Resolution to draw the page at for OCR. Tesseract wants letters roughly 20-30 pixels tall: screenshots
    (small, about 96 dpi) are enlarged 2 times; full-page scans need little or no enlarging. Measured 11/11/2026 on
    English and Spanish samples, 8-18 pt at 96 and 120 dpi: 2x and 1.5x missed 0 of 560 words, 3x missed more."""
    images = page.get_images() if is_picture else []
    if not images:
        return PDF_DPI
    width_px = images[0][2]
    native = 72 * width_px / page.rect.width
    enlarge = 2 if width_px < 1500 else 1.5 if width_px < 2500 else 1
    return max(72, round(native * enlarge))


def _long_runs(dark, length):
    """Pixels that belong to a dark run of at least `length` pixels along each row."""
    h, w = dark.shape
    if length >= w:
        return np.zeros_like(dark)
    c = np.zeros((h, w + 1), np.int32)
    np.cumsum(dark, axis=1, out=c[:, 1:])
    full = (c[:, length:] - c[:, :-length]) == length  # a run of `length` starts here
    f = np.zeros((h, full.shape[1] + 1), np.int32)
    np.cumsum(full, axis=1, out=f[:, 1:])
    idx = np.arange(w)
    hi = np.minimum(idx, full.shape[1] - 1) + 1
    lo = np.maximum(idx - length + 1, 0)
    return (f[:, hi] - f[:, lo]) > 0


def _remove_ruled_lines(pix, dpi):
    """Whiten the ruled lines of tables and forms. Tesseract reads cell borders as "|" or "I" and loses table rows."""
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width].copy()
    dark = a < 170
    # A scanned line is slightly tilted: it steps up or down a pixel every so often. Thickening the dark pixels by
    # one pixel across the line keeps it one unbroken run.
    tall = dark.copy()
    tall[1:] |= dark[:-1]
    tall[:-1] |= dark[1:]
    wide = dark.copy()
    wide[:, 1:] |= dark[:, :-1]
    wide[:, :-1] |= dark[:, 1:]
    ruled = _long_runs(tall, max(20, round(dpi * 0.4)))  # horizontal: 0.4 inch, longer than any word's stroke
    ruled |= _long_runs(wide.T.copy(), max(20, round(dpi * 0.3))).T  # vertical: 0.3 inch, taller than any letter
    if not ruled.any():
        return pix
    grow = ruled.copy()  # take the line's grey edges too
    grow[1:] |= ruled[:-1]
    grow[:-1] |= ruled[1:]
    grow[:, 1:] |= ruled[:, :-1]
    grow[:, :-1] |= ruled[:, 1:]
    a[grow & (a < 230)] = 255
    return pymupdf.Pixmap(pymupdf.csGRAY, pix.width, pix.height, a.tobytes(), 0)


def _blocks_text(page, textpage=None, clip=None):
    """Text in reading order. Pieces side by side on the same row stay on one line (spaced apart); a blank line
    only where the original has a real gap between rows."""
    pieces = []  # (x0, y0, x1, y1, text) for every line piece
    for block in page.get_text("dict", textpage=textpage, clip=clip)["blocks"]:
        for line in block.get("lines", []):
            # "|" alone is what is left of a table border, never text
            text = " ".join(w for w in "".join(s["text"] for s in line["spans"]).split() if w != "|")
            if text:
                pieces.append((*line["bbox"], text))
    pieces.sort(key=lambda p: (p[1] + p[3]) / 2)

    rows = []  # [y0, y1, [pieces]]
    for p in pieces:
        mid = (p[1] + p[3]) / 2
        if rows and rows[-1][0] <= mid <= rows[-1][1]:  # its middle is inside the last row: same row
            row = rows[-1]
            row[0], row[1] = min(row[0], p[1]), max(row[1], p[3])
            row[2].append(p)
        else:
            rows.append([p[1], p[3], [p]])

    if not rows:
        return ""
    left = min(p[0] for p in pieces)
    right = max(p[2] for p in pieces)
    out = ""
    for i, (y0, y1, row) in enumerate(rows):
        row.sort(key=lambda p: p[0])
        text = row[0][4]
        for a, b in zip(row, row[1:]):
            wide = b[0] - a[2] > 2 * (a[3] - a[1])  # a wide space between columns keeps a wide space
            text += ("    " if wide else " ") + b[4]
        if i:
            prev_y0, prev_y1, prev_row = rows[i - 1]
            gap = y0 - prev_y1
            if gap > min(y1 - y0, prev_y1 - prev_y0):
                out += "\n\n"
            elif (len(row) == 1 and not out.endswith(":") and len(prev_row) <= 2
                  and prev_row[-1][2] >= right - 0.06 * (right - left)):
                # the line above runs to the right margin: it wrapped, so this line continues the same paragraph
                out += "" if out.endswith("-") else " "
            else:
                out += "\n"
        out += text
    return out


def read(page, clip=None, dpi=PDF_DPI, use_text_layer=True):
    """Return (text, how) for the page, or for the box `clip` (page points). how is "text" when the PDF's own text was
    used, "ocr" when the picture was read."""
    clip = pymupdf.Rect(clip) & page.rect if clip else page.rect
    if use_text_layer:
        text = _blocks_text(page, clip=clip)
        if text.strip():
            return text, "text"
    if not os.path.exists(os.path.join(tessdata_dir(), "spa.traineddata")):
        raise RuntimeError("The English and Spanish reading files are missing. Please reinstall BASA.")
    pix = _remove_ruled_lines(page.get_pixmap(dpi=dpi, clip=clip, colorspace=pymupdf.csGRAY, annots=False), dpi)
    scratch_doc = pymupdf.open()
    scratch = scratch_doc.new_page(width=pix.width, height=pix.height)  # 1 pixel = 1 point
    scratch.insert_image(scratch.rect, pixmap=pix)
    tp = scratch.get_textpage_ocr(dpi=72, full=True, language=LANGUAGES, tessdata=tessdata_dir())
    return _blocks_text(scratch, textpage=tp), "ocr"


def sample_png(lines, dpi=96, fontsize=11):
    """A picture of the given lines, like a screenshot. Used by the self-test and the tests."""
    doc = pymupdf.open()
    page = doc.new_page(width=520, height=40 + 20 * len(lines))
    y = 30
    for line in lines:
        page.insert_text((24, y), line, fontsize=fontsize, fontname="helv")
        y += 20
    return page.get_pixmap(dpi=dpi).tobytes("png")
