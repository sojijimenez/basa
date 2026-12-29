"""Which pages are read from the picture, and how small pictures are enlarged."""
import numpy as np
import pymupdf

from basa import ocr


def _scan_pdf(typed_header="", hidden=""):
    """A PDF page that is one picture, like a fax, with optional typed or invisible text on top."""
    png = ocr.sample_png(["Warfarin 2.5 mg daily", "Digoxin 0.125 mg daily"], dpi=200)
    pix = pymupdf.Pixmap(png)
    doc = pymupdf.open()
    page = doc.new_page(width=pix.width * 72 / 200, height=pix.height * 72 / 200)
    page.insert_image(page.rect, stream=png)
    if typed_header:
        page.insert_text((20, 8), typed_header, fontsize=6)
    if hidden:
        page.insert_text((24, 30), hidden, fontsize=11, render_mode=3)
    return pymupdf.open("pdf", doc.tobytes())


def test_picture_page_with_typed_header_reads_the_picture():
    doc = _scan_pdf(typed_header="FROM: 5125550143 PAGE 1 OF 1")
    text, how = ocr.read(doc[0])
    assert how == "ocr"
    assert "Warfarin" in text and "Digoxin" in text


def test_picture_page_ignores_wrong_hidden_text():
    doc = _scan_pdf(hidden="Warfarin 25 mg daily")
    text, how = ocr.read(doc[0])
    assert how == "ocr"
    assert "2.5" in text and "Warfarin 25" not in text


def test_text_page_with_a_small_logo_keeps_its_text():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(pymupdf.Rect(40, 40, 120, 100), stream=ocr.sample_png(["LOGO"]))
    page.insert_text((72, 200), "Referral for cardiology", fontsize=12)
    assert ocr.read(page)[1] == "text"


def test_enlarge_keeps_flat_areas_and_triples_the_size():
    a = np.full((10, 20), 200, np.uint8)
    b = ocr.enlarge(a, 3)
    assert b.shape == (30, 60) and (b == 200).all()


def test_small_snip_keeps_the_decimal_point():
    doc, _ = ocr.open_source(ocr.sample_png(["INR 2.4", "Range 3.5-5.0"], fontsize=10), "png")
    text, _ = ocr.read(doc[0], None, ocr.ocr_dpi(doc[0], True), False, smooth=True)
    assert "2.4" in text and "3.5-5.0" in text
