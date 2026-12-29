import pymupdf

from basa import ocr


def _read_picture(png, clip=None):
    doc, is_pic = ocr.open_source(png, "png")
    assert is_pic
    return ocr.read(doc[0], clip, ocr.ocr_dpi(doc[0], is_pic), use_text_layer=False, smooth=True)  # as the app reads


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


def _scan(draw, dpi=300):
    """A scanned page: draw on a PDF page, then keep only its picture."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=420)
    draw(page)
    pic = pymupdf.open("png", page.get_pixmap(dpi=dpi).tobytes("png"))
    scan, _ = ocr.open_source(pic.convert_to_pdf(), "pdf")
    return scan[0]


def test_table_borders_are_removed_and_rows_kept():
    rows = [("1.", "Jerome Ivan L. Opinaldo", "Cardiology"), ("2.", "Michelle Cleo S. Arizabal", "Radiology"),
            ("3.", "Shanice M. Cabotage", "Pediatrics"), ("4.", "Christian D. Tabernero", "Oncology")]

    def draw(page):
        x = [60, 90, 330, 520]
        for i, row in enumerate(rows):
            y = 60 + 22 * i
            for c, cell in enumerate(row):
                page.insert_text((x[c] + 5, y + 15), cell, fontname="tiro", fontsize=11)
        for i in range(len(rows) + 1):
            page.draw_line((60, 60 + 22 * i), (520, 60 + 22 * i), width=1)
        for xx in x:
            page.draw_line((xx, 60), (xx, 60 + 22 * len(rows)), width=1)

    text, how = ocr.read(_scan(draw), None)
    assert how == "ocr" and "|" not in text
    lines = text.splitlines()
    for num, name, dept in rows:
        assert any(num in line and name in line and dept in line for line in lines), (name, text)


def test_wrapped_lines_join_into_one_paragraph():
    para = ["The patient was seen today for a follow-up visit after the procedure",
            "and reports less pain than last week. She will continue the current",
            "medication."]

    def draw(page):
        page.insert_text((60, 80), "Notes:", fontname="helv", fontsize=11)
        page.insert_textbox(pymupdf.Rect(60, 100, 535, 200), " ".join(para), fontname="helv", fontsize=11,
                            align=pymupdf.TEXT_ALIGN_JUSTIFY)

    text, _ = ocr.read(_scan(draw), None)
    assert text.splitlines()[0] == "Notes:"
    assert "procedure and reports less pain than last week. She will continue the current medication." in text


def test_selftest_passes():
    from basa.app import selftest
    assert selftest() == 0
