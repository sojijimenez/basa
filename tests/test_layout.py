"""Hard pages: dark screens, phone photos, turned pages, tables and two columns. Made-up content only."""
import numpy as np
import pymupdf
import pytest

from basa import marks, ocr

LINES = ["Patient: Elena Ruiz", "Warfarin 2.5 mg daily", "Digoxin 0.125 mg daily", "Please call the office today"]


def grey(png):
    pix = pymupdf.Pixmap(png)
    pix = pymupdf.Pixmap(pymupdf.csGRAY, pix) if pix.n > 1 else pix
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width].copy()


def png(a):
    a = np.ascontiguousarray(a)
    return pymupdf.Pixmap(pymupdf.csGRAY, a.shape[1], a.shape[0], a.tobytes(), 0).tobytes("png")


def read(data, **kw):
    doc, is_picture = ocr.open_source(data, "png")
    return ocr.read(doc[0], None, ocr.ocr_dpi(doc[0], is_picture), use_text_layer=False, smooth=True, **kw)[0]


def test_dark_screen_is_read():
    text = read(png(255 - grey(ocr.sample_png(LINES))))
    assert "Warfarin 2.5 mg daily" in text and "0.125 mg" in text


def test_shaded_photo_is_read():
    a = grey(ocr.sample_png(LINES, dpi=200)).astype(float)
    light = np.linspace(0.45, 0.85, a.shape[1])[None, :]
    photo = np.full((a.shape[0] + 120, a.shape[1] + 120), 60, np.uint8)
    photo[60:-60, 60:-60] = (a * light).astype(np.uint8)
    text = read(png(photo))
    assert "Warfarin 2.5 mg daily" in text and "0.125 mg" in text


def table(rows, xs, border):
    doc = pymupdf.open()
    page = doc.new_page(width=560, height=40 + 24 * len(rows))
    for i, row in enumerate(rows):
        for x, cell in zip(xs, row):
            page.insert_text((x + 6, 36 + 24 * i), cell, fontsize=11)
    if border:
        for i in range(len(rows) + 1):
            page.draw_line((xs[0], 20 + 24 * i), (xs[-1], 20 + 24 * i))
        for x in xs:
            page.draw_line((x, 20), (x, 20 + 24 * len(rows)))
    return doc


ROWS = [("Test", "Result", "Flag", "Units"), ("Glucose", "112", "High", "mg/dL"),
        ("Creatinine", "0.9", "", "mg/dL"), ("Potassium", "5.1", "High", "mmol/L")]
XS = [20, 150, 250, 350, 540]
PASTED = "\n".join("\t".join(r) for r in ROWS)


@pytest.mark.parametrize("border", [True, False])
def test_table_in_a_picture_pastes_into_the_right_cells(border):
    assert read(table(ROWS, XS, border)[0].get_pixmap(dpi=96).tobytes("png")) == PASTED


def test_table_in_a_typed_pdf():
    assert ocr.read(table(ROWS, XS, True)[0]) == (PASTED, "text")


def test_numbers_in_a_table_are_still_marked():
    marked = [PASTED[a:b] for a, b in marks.number_spans(PASTED)]
    assert {"112", "0.9", "5.1", "mg/dL", "mmol/L"} <= set(marked)


LEFT = "The patient reports two weeks of chest tightness with exertion. No syncope. Symptoms resolve with rest."
RIGHT = "Plan: start aspirin daily, order a stress test, and return in ten days. Call the office at once if it lasts."


def two_columns():
    doc = pymupdf.open()
    page = doc.new_page(width=560, height=170)
    for x, text in ((20, LEFT), (295, RIGHT)):
        page.insert_textbox(pymupdf.Rect(x, 20, x + 245, 160), text, fontsize=11)
    return doc


@pytest.mark.parametrize("picture", [True, False])
def test_two_columns_read_one_after_the_other(picture):
    doc = two_columns()
    text = read(doc[0].get_pixmap(dpi=96).tobytes("png")) if picture else ocr.read(doc[0])[0]
    assert "\t" not in text
    assert " ".join(text.split()) == LEFT + " " + RIGHT


def test_box_on_a_turned_typed_page_reads_the_right_place():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Top line here")
    page.insert_text((72, 700), "Bottom line here")
    page.set_rotation(180)
    top_of_what_is_shown = pymupdf.Rect(0, 0, page.rect.width, page.rect.height / 2)
    assert ocr.read(page, top_of_what_is_shown)[0] == "Bottom line here"


def snip(rows, xs=(20, 130, 240), size=(340, 190)):
    doc = pymupdf.open()
    page = doc.new_page(width=size[0], height=size[1])
    for i, row in enumerate(rows):
        for x, cell in zip(xs, row):
            page.insert_text((x, 40 + 24 * i), cell, fontsize=11)
    return doc


@pytest.mark.parametrize("rows", [
    [("BP 128/76", "HR 72", "SpO2 95%"), ("T 37.8", "RR 16", "BMI 24.1")],
    [("0.125", "12.5", "850"), ("2.5", "0.4", "70-99")]])
def test_an_upright_snip_of_numbers_is_not_turned(rows):
    doc, is_picture = ocr.open_source(snip(rows)[0].get_pixmap(dpi=96).tobytes("png"), "png")
    dpi = ocr.ocr_dpi(doc[0], is_picture)
    text = ocr.read(doc[0], None, dpi, use_text_layer=False, smooth=True)[0]
    assert not ocr.looks_turned(text) or ocr.find_turn(doc[0], dpi, text) == 0


MEDS = [("Metformin 850 mg oral tablet", "Take one tablet twice daily with meals"),
        ("Lisinopril 10 mg oral tablet", "Take one tablet every morning before food"),
        ("Atorvastatin 40 mg oral tablet", "Take one tablet at bedtime for cholesterol")]


@pytest.mark.parametrize("picture", [True, False])
def test_a_medicine_list_keeps_each_name_with_its_instruction(picture):
    doc, info = snip(MEDS, (50, 300), (560, 140)), {}
    if picture:
        text = read(doc[0].get_pixmap(dpi=96).tobytes("png"), info=info)
    else:
        text = ocr.read(doc[0], info=info)[0]
    assert text == "\n".join("\t".join(r) for r in MEDS)
    assert info["layout"] == "table" and "\t" not in info["other"]


def test_two_columns_of_writing_still_offer_the_switch():
    info = {}
    ocr.read(two_columns()[0], info=info)
    assert info["layout"] == "columns" and "\t" in info["other"]
