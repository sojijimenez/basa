"""Reading text from a page, or from a box on a page.

A true text PDF gives its own text straight back. Pictures, scans and pages that are mostly a picture go through
Tesseract, which is built into PyMuPDF and runs offline, in English and Spanish. Nothing leaves the computer.
"""
import os
import re
import sys

import numpy as np
import pymupdf

LANGUAGES = "spa+eng"  # Spanish first keeps accents (García, Martínez); English reads just as well
PDF_DPI = 300  # scanned PDF pages are drawn at this resolution before OCR
PICTURE_PAGE = 0.5  # pictures covering this much of a page: read what is seen, not the text behind or on it
UNREAD_PICTURE = 0.05  # a picture this big on a page of real text is worth telling her about
SMALL_SNIP = 250_000  # pixels; a picture smaller than this is enlarged 3 times instead of 2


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


def is_picture_page(page):
    """True when pictures fill most of the page (a scan or a fax), whatever text the PDF also carries."""
    whole = page.rect * page.derotation_matrix  # picture boxes are measured on the unturned page
    covered = sum((pymupdf.Rect(i["bbox"]) & whole).get_area() for i in page.get_image_info())
    return covered >= PICTURE_PAGE * whole.get_area()


def has_unread_picture(page, clip=None):
    """True when pictures fill 5% or more of what was read, so copying the PDF's own text left something out.
    A corner logo is smaller than that."""
    clip = pymupdf.Rect(clip) & page.rect if clip else page.rect
    area = clip * page.derotation_matrix
    covered = sum((pymupdf.Rect(i["bbox"]) & area).get_area() for i in page.get_image_info())
    return covered >= UNREAD_PICTURE * area.get_area()


def enlarge(a, factor):
    """Smooth (Lanczos 3) enlarging of a grey picture. It keeps decimal points that plain enlarging loses."""
    for axis in (0, 1):
        n = a.shape[axis]
        x = (np.arange(round(n * factor)) + 0.5) / factor - 0.5  # where each new pixel falls in the old picture
        near = np.floor(x).astype(int)[:, None] + np.arange(-2, 4)
        d = x[:, None] - near
        w = (np.sinc(d) * np.sinc(d / 3)).astype(np.float32)
        w /= w.sum(axis=1, keepdims=True)
        near = near.clip(0, n - 1)
        src = a.astype(np.float32)
        out = 0
        for k in range(6):
            weight = w[:, k][:, None] if axis == 0 else w[:, k][None, :]
            out = out + src.take(near[:, k], axis=axis) * weight
        a = out
    return np.clip(a + 0.5, 0, 255).astype(np.uint8)


def _spread(a, size, how):
    """Each value replaced by how(its size x size neighbourhood)."""
    for axis in (0, 1):
        pad = [(size // 2, size // 2) if i == axis else (0, 0) for i in range(2)]
        a = how(np.lib.stride_tricks.sliding_window_view(np.pad(a, pad, mode="edge"), size, axis=axis), axis=-1)
    return a


def clean(a):
    """A grey picture made ready to read: dark screens turned light, and uneven light (a phone photo) evened out."""
    if np.median(a) < 110:
        a = 255 - a
    k = 8
    h, w = a.shape
    if h < k or w < k:
        return a
    paper = a[:h - h % k, :w - w % k].reshape(h // k, k, w // k, k).max(axis=(1, 3)).astype(np.float32)
    paper = _spread(_spread(paper, 9, np.max), 13, np.mean)
    low, high = np.percentile(paper, (5, 95))
    if high - low <= 40:  # evenly lit: leave it exactly as it is
        return a
    paper = paper.repeat(k, axis=0).repeat(k, axis=1)
    paper = np.pad(paper, ((0, h - paper.shape[0]), (0, w - paper.shape[1])), mode="edge")
    return np.clip(a / np.maximum(paper, 1) * 255, 0, 255).astype(np.uint8)


def _grey(page, **how):
    pix = page.get_pixmap(colorspace=pymupdf.csGRAY, annots=False, **how)
    return clean(np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width])


def _pixmap(a):
    return pymupdf.Pixmap(pymupdf.csGRAY, a.shape[1], a.shape[0], np.ascontiguousarray(a).tobytes(), 0)


def ocr_dpi(page, is_picture):
    """Resolution to draw the page at for OCR. Tesseract wants letters roughly 20-30 pixels tall: screenshots
    (small, about 96 dpi) are enlarged, smaller ones more; full-page scans need little or no enlarging. Measured
    12/29/2026 on nine made-up screen snips, smooth (Lanczos): 3x missed 31 words and 2x 35 (plain 2x about 49), but
    3x takes over a second on a snip as big as a letter, so only small ones get it."""
    images = page.get_images() if is_picture else []
    if not images:
        return PDF_DPI
    width_px, height_px = images[0][2:4]
    native = 72 * width_px / page.cropbox.width  # the size before any turning
    small = width_px * height_px < SMALL_SNIP
    factor = (3 if small else 2) if width_px < 1500 else 1.5 if width_px < 2500 else 1
    return max(72, round(native * factor))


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
    if not ruled.any() or ruled.mean() > 0.15:  # that much "line" is shadow or background; whitening it loses text
        return pix
    grow = ruled.copy()  # take the line's grey edges too
    grow[1:] |= ruled[:-1]
    grow[:-1] |= ruled[1:]
    grow[:, 1:] |= ruled[:, :-1]
    grow[:, :-1] |= ruled[:, 1:]
    a[grow & (a < 230)] = 255
    return pymupdf.Pixmap(pymupdf.csGRAY, pix.width, pix.height, a.tobytes(), 0)


def _pieces(page, textpage=None, clip=None):
    """(x0, y0, x1, y1, text) for every run of words with only ordinary spaces between them."""
    lines = {}
    for x0, y0, x1, y1, word, block, line, _ in page.get_text("words", textpage=textpage, clip=clip):
        if word != "|":  # "|" alone is what is left of a table border, never text
            lines.setdefault((block, line), []).append((x0, y0, x1, y1, word))
    pieces = []
    for words in lines.values():
        words.sort()
        piece = None
        for x0, y0, x1, y1, word in words:
            if piece and x0 - piece[2] <= y1 - y0:
                piece = [piece[0], min(piece[1], y0), x1, max(piece[3], y1), f"{piece[4]} {word}"]
            else:
                if piece:
                    pieces.append(tuple(piece))
                piece = [x0, y0, x1, y1, word]
        pieces.append(tuple(piece))
    return pieces


def _rows(pieces):
    """Pieces grouped into rows, top to bottom, each row left to right."""
    rows = []  # [y0, y1, [pieces]]
    for p in sorted(pieces, key=lambda p: (p[1] + p[3]) / 2):
        mid = (p[1] + p[3]) / 2
        if rows and rows[-1][0] <= mid <= rows[-1][1]:  # its middle is inside the last row: same row
            row = rows[-1]
            row[0], row[1] = min(row[0], p[1]), max(row[1], p[3])
            row[2].append(p)
        else:
            rows.append([p[1], p[3], [p]])
    for row in rows:
        row[2].sort()
    return rows


def _prose(rows):
    """Ordinary writing. A blank line only where the original has a real gap between rows."""
    left = min(p[0] for r in rows for p in r[2])
    right = max(p[2] for r in rows for p in r[2])
    out = ""
    for i, (y0, y1, row) in enumerate(rows):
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


def _columns(spans):
    """The x ranges that stay apart when all these pieces are laid over one another."""
    out = []
    for x0, x1 in sorted(spans):
        if out and x0 <= out[-1][1]:
            out[-1][1] = max(out[-1][1], x1)
        else:
            out.append([x0, x1])
    return out


def _over(piece, columns):
    return [i for i, (x0, x1) in enumerate(columns) if piece[0] <= x1 and piece[2] >= x0]


def _blocks(rows):
    """Split the rows into stretches: (rows, columns) where they sit in columns, (rows, None) elsewhere."""
    out, plain, i = [], [], 0
    while i < len(rows):
        j, columns = i + 1, _columns([(p[0], p[2]) for p in rows[i][2]])
        if len(columns) > 1:
            while j < len(rows):
                y0, y1, row = rows[j]
                if y0 - rows[j - 1][1] > 2.5 * (y1 - y0) or any(len(_over(p, columns)) > 1 for p in row):
                    break
                columns = _columns(columns + [[p[0], p[2]] for p in row])
                j += 1
        if len(columns) > 1 and sum(len(r[2]) > 1 for r in rows[i:j]) > 1:
            if plain:
                out.append((plain, None))
                plain = []
            out.append((rows[i:j], columns))
            i = j
        else:
            plain.append(rows[i])
            i += 1
    if plain:
        out.append((plain, None))
    return out


def _kind(rows, columns):
    """("table" or "columns", whether it could just as well be the other). Two or three columns of long cells whose
    lines carry on mid-sentence are columns of writing. Otherwise it is a table or a list, kept row by row."""
    if len(columns) > 3:
        return "table", False
    cells = [p[4] for r in rows if len(r[2]) > 1 for p in r[2]]
    sizes = sorted(len(c.split()) for c in cells)
    carried_on = sum(c[:1].islower() for c in cells)
    return ("columns" if sizes[len(sizes) // 2] >= 4 and carried_on >= 0.25 * len(cells) else "table"), True


def _table(rows, columns):
    """One line per row, a tab between columns, empty cells kept, so it pastes into the right spreadsheet cells."""
    lines = []
    for _, _, row in rows:
        cells = [[] for _ in columns]
        for p in row:
            cells[_over(p, columns)[0]].append(p[4])
        lines.append("\t".join(" ".join(c) for c in cells))
    return "\n".join(lines)


def _side_by_side(rows, columns):
    """Columns of writing: each read through on its own, left one first."""
    cells = [[p for r in rows for p in r[2] if _over(p, columns)[0] == i] for i in range(len(columns))]
    return "\n\n".join(_prose(_rows(c)) for c in cells if c)


def _blocks_text(page, textpage=None, clip=None, info=None):
    """Text in reading order: writing, tables, and columns read one after the other. When a stretch could be either a
    table or columns, `info` gets the chosen "layout" and the "other" way of writing it out."""
    stretches = []  # (first row, last row, text, the same written the other way)
    layout = None
    for block, columns in _blocks(_rows(_pieces(page, textpage, clip))):
        if not columns:
            text = _prose(block)
            stretches.append((block[0], block[-1], text, text))
            continue
        kind, either = _kind(block, columns)
        below = []
        if kind == "table":  # ordinary lines under a table are not part of it
            while len(block[-1][2]) == 1:
                block, below = block[:-1], block[-1:] + below
        text = _table(block, columns) if kind == "table" else _side_by_side(block, columns)
        other = text
        if either:
            layout = layout or kind
            other = _side_by_side(block, columns) if kind == "table" else _table(block, columns)
        stretches.append((block[0], block[-1], text, other))
        if below:
            stretches.append((below[0], below[-1], _prose(below), _prose(below)))
    texts, others, before = "", "", None
    for first, last, text, other in stretches:
        gap = ""
        if before is not None:
            gap = "\n\n" if first[0] - before[1] > min(first[1] - first[0], before[1] - before[0]) else "\n"
        texts, others, before = texts + gap + text, others + gap + other, last
    if info is not None and layout:
        info["layout"], info["other"] = layout, others
    return texts


_VOWEL = re.compile("[aeiouáéíóúAEIOUÁÉÍÓÚ]")
_COMMON = set("a an the of to on in is it at or for and no my we de y en la el los las un una su se mg ml".split())


def _words_found(text):
    """(how many words look like real words, how many words without digits there are)"""
    words = [w.strip("()[]{}.,;:!?\"'¿¡-") for w in text.split() if not any(c.isdigit() for c in w)]
    # upside-down writing comes out in odd capitals ("UNeNEM"), so those do not count as words
    real = [w for w in words if w.lower() in _COMMON
            or (len(w) >= 3 and w.isalpha() and (w[1:].islower() or w.isupper()) and _VOWEL.search(w))]
    return len(real), len(words)


def looks_turned(text):
    """A page lying on its side or upside down reads as nonsense: hardly any of it looks like words."""
    real, words = _words_found(text)
    return words < 4 or real < 0.46 * words


def find_turn(page, dpi, text):
    """How far (90, 180 or 270 degrees) to turn a page whose reading looks like nonsense, or 0 to leave it."""
    start = page.rotation
    before, of = _words_found(text)
    # upside down still gives word-like shapes, lying on its side hardly any: try the likelier turn first
    order = (180, 90, 270) if before > 0.25 * of else (90, 270, 180)
    scores = {}
    for turn in order:
        page.set_rotation((start + turn) % 360)
        real, words = _words_found(second_read(page, None, max(dpi * 3 // 4, 225)))  # 150 dpi is enough to tell
        # only plainly real writing counts: a page of numbers gives a few word-like scraps however it is turned
        scores[turn] = real if real >= 0.7 * words else 0
        if scores[turn] >= max(10, 1.5 * before):  # plainly the right way up: no need to try the rest
            break
    page.set_rotation(start)
    best = max(scores, key=scores.get)
    return best if scores[best] >= max(5, 2 * before) else 0


def read(page, clip=None, dpi=PDF_DPI, use_text_layer=True, smooth=False, info=None, words=None):
    """Return (text, how) for the page, or for the box `clip` (page points, as the page is shown). how is "text" when
    the PDF's own text was used, "ocr" when the picture was read. smooth: the page is one picture, enlarge it with
    enlarge(). info: see _blocks_text. words: a list that gets (word, x0, y0, x1, y1) as the page is shown."""
    clip = pymupdf.Rect(clip) & page.rect if clip else page.rect
    if use_text_layer and not is_picture_page(page):
        text = _blocks_text(page, clip=clip * page.derotation_matrix, info=info)
        if text.strip():
            if words is not None:
                for w in page.get_text("words", clip=clip * page.derotation_matrix):
                    r = pymupdf.Rect(w[:4]) * page.rotation_matrix
                    words.append((w[4], r.x0, r.y0, r.x1, r.y1))
            return text, "text"
    if not os.path.exists(os.path.join(tessdata_dir(), "spa.traineddata")):
        raise RuntimeError("The English and Spanish reading files are missing. Please reinstall BASA.")
    images = page.get_image_info() if smooth else []
    native = 72 * images[0]["width"] / page.cropbox.width if images else dpi
    if dpi >= 2 * native:  # a small picture: take its own pixels and enlarge them smoothly
        a = enlarge(_grey(page, matrix=pymupdf.Matrix(native / 72, native / 72), clip=clip), dpi / native)
    else:
        a = _grey(page, dpi=dpi, clip=clip)
    pix = _remove_ruled_lines(_pixmap(a), dpi)
    scratch_doc = pymupdf.open()
    scratch = scratch_doc.new_page(width=pix.width, height=pix.height)  # 1 pixel = 1 point
    scratch.insert_image(scratch.rect, pixmap=pix)
    tp = scratch.get_textpage_ocr(dpi=72, full=True, language=LANGUAGES, tessdata=tessdata_dir())
    if words is not None:
        sx, sy = clip.width / pix.width, clip.height / pix.height
        words.extend((w[4], clip.x0 + w[0] * sx, clip.y0 + w[1] * sy, clip.x0 + w[2] * sx, clip.y0 + w[3] * sy)
                     for w in scratch.get_text("words", textpage=tp) if w[4] != "|")
    return _blocks_text(scratch, textpage=tp, info=info), "ocr"


def second_read(page, clip, dpi, info=None):
    """Read the picture again at a different size. Words the two readings disagree on are doubtful."""
    return read(page, clip, round(dpi * 2 / 3), use_text_layer=False, info=info)[0]


def sample_png(lines, dpi=96, fontsize=11):
    """A picture of the given lines, like a screenshot. Used by the self-test and the tests."""
    doc = pymupdf.open()
    page = doc.new_page(width=520, height=40 + 20 * len(lines))
    y = 30
    for line in lines:
        page.insert_text((24, y), line, fontsize=fontsize, fontname="helv")
        y += 20
    return page.get_pixmap(dpi=dpi).tobytes("png")
