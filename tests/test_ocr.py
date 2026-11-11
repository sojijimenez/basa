import pymupdf

from basa import ocr


def _read_picture(png, clip=None):
    doc, is_pic = ocr.open_source(png, "png")
    assert is_pic
    return ocr.read(doc[0], clip, ocr.ocr_dpi(doc[0], is_pic), use_text_layer=False)


def test_screenshot_english_and_spanish():
    png = ocr.sample_png([
        "Patient: Maria Lopez   DOB: 03/14/1985",
        "Diagnosis: hypertension, follow up in 2 weeks.",
        "La paciente tiene dolor de cabeza y fiebre.",
        "Medicamento: ibuprofeno 400 mg cada ocho horas.",
    ])
    text, how = _read_picture(png)
    assert how == "ocr"
    for word in ("Patient", "Lopez", "03/14/1985", "hypertension", "paciente", "cabeza", "ibuprofeno", "400"):
        assert word in text, (word, text)


def test_spanish_accents():
    text, _ = _read_picture(ocr.sample_png(["El niño está en la habitación número cinco.",
                                            "Copied from a snip: señora García, José Martínez"]))
    for word in ("niño", "está", "habitación", "número", "señora", "García", "Martínez"):
        assert word in text, (word, text)


def test_box_reads_only_inside():
    png = ocr.sample_png(["Top line about apples", "", "", "Bottom line about oranges"])
    doc, _ = ocr.open_source(png, "png")
    r = doc[0].rect
    text, _ = ocr.read(doc[0], pymupdf.Rect(0, 0, r.width, r.height / 2), ocr.ocr_dpi(doc[0], True), False)
    assert "apples" in text and "oranges" not in text


def test_pdf_with_text_uses_the_text():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Referral for cardiology", fontname="helv", fontsize=12)
    data = doc.tobytes()
    doc2, is_pic = ocr.open_source(data, "pdf")
    assert not is_pic
    text, how = ocr.read(doc2[0], None)
    assert how == "text" and text == "Referral for cardiology"


def test_scanned_pdf_falls_back_to_ocr():
    pic = pymupdf.open("png", ocr.sample_png(["Lab results attached"]))
    doc, _ = ocr.open_source(pic.convert_to_pdf(), "pdf")  # a PDF holding only a picture, like a scan
    text, how = ocr.read(doc[0], None)
    assert how == "ocr" and "Lab results attached" in text


def test_multipage_scan_reads_any_page():
    pages = [pymupdf.open("png", ocr.sample_png([f"Fax page {n}"])) for n in (1, 2)]
    pix = [p[0].get_pixmap() for p in pages]
    out = pymupdf.open()
    for px in pix:
        pg = out.new_page(width=px.width, height=px.height)
        pg.insert_image(pg.rect, pixmap=px)
    assert out.page_count == 2
    doc, _ = ocr.open_source(out.tobytes(), "pdf")
    assert doc.page_count == 2
    assert "Fax page 2" in ocr.read(doc[1], None)[0]


def test_selftest_passes():
    from basa.app import selftest
    assert selftest() == 0
