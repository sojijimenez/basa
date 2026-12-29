"""The window: locked PDFs, typed corrections, marks and messages. Made-up content only."""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pymupdf
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from basa import app as basa_app
from basa import ocr


@pytest.fixture
def win(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    ini = str(tmp_path / "s.ini")
    monkeypatch.setattr(basa_app, "QSettings", lambda *a: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setattr(basa_app.MainWindow, "_check_updates", lambda self, *a, **k: None)
    w = basa_app.MainWindow()
    yield w
    w.close()


def wait(w, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        QApplication.processEvents()
        if not w.reading:
            return
        time.sleep(0.02)
    raise AssertionError("reading did not finish")


def picture(w, *lines):
    w.load(ocr.sample_png(list(lines)), "png", "Pasted picture")
    wait(w)


def pdf(text, **save):
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), text, fontsize=12)
    return doc.tobytes(**save)


def locked():
    return pdf("Secret referral", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="open sesame", owner_pw="o")


def test_picture_shows_amber_count_and_marks_but_copies_plain_text(win):
    picture(win, "Metoprolol 12.5 mg twice daily", "INR 2.4 on 11/02/2026")
    assert win.status.text() == "3 numbers to check against the picture."
    assert basa_app.AMBER in win.status.styleSheet()
    assert len(win.text.extraSelections()) >= 3
    win.copy_text()
    assert QGuiApplication.clipboard().text() == win.text.toPlainText()
    assert basa_app.GREEN in win.status.styleSheet()


def test_marks_can_be_hidden(win):
    picture(win, "INR 2.4")
    win.marks_box.setChecked(False)
    assert win.text.extraSelections() == []
    win.marks_box.setChecked(True)
    assert win.text.extraSelections()


def test_pdf_text_is_never_called_exact_and_has_no_marks(win):
    win.load(pdf("Dose 10 mg"), "pdf", "a.pdf")
    wait(win)
    assert "exact" not in win.status.text().lower()
    assert "PDF's own text" in win.status.text()
    assert win.text.extraSelections() == []


def test_locked_pdf_right_password(win, monkeypatch):
    monkeypatch.setattr(win, "_ask_password", lambda name: "open sesame")
    win.load(locked(), "pdf", "locked.pdf")
    wait(win)
    assert "Secret referral" in win.text.toPlainText()


@pytest.mark.parametrize("answer", ["wrong", None])
def test_locked_pdf_wrong_password_or_cancel_keeps_the_open_document(win, monkeypatch, answer):
    win.load(pdf("First document"), "pdf", "first.pdf")
    wait(win)
    doc, title = win.doc, win.windowTitle()
    monkeypatch.setattr(win, "_ask_password", lambda name: answer)
    win.load(locked(), "pdf", "locked.pdf")
    wait(win)
    assert win.doc is doc and win.windowTitle() == title and win.text.toPlainText() == "First document"
    assert "locked.pdf" in win.status.text() and "password" in win.status.text().lower()


NOT_READ = "This page also has a picture that was not read. Drag a box around it."


def typed_page_with_picture(rect):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 30), "Fax cover: see the order below.")
    page.insert_image(rect, stream=ocr.sample_png(["Warfarin 2.5 mg daily", "Digoxin 0.125 mg", "Insulin 10 units"],
                                                  dpi=200))
    return doc.tobytes()


def test_unread_picture_on_a_typed_page_is_said_and_a_box_reads_it(win):
    win.load(typed_page_with_picture(pymupdf.Rect(40, 100, 550, 350)), "pdf", "a.pdf")
    wait(win)
    assert win.status.text() == NOT_READ
    assert basa_app.AMBER in win.status.styleSheet()
    win.read((40, 100, 550, 350))
    wait(win)
    assert "Warfarin 2.5 mg" in win.text.toPlainText()


def test_small_logo_and_plain_text_pdf_stay_quiet(win):
    for data in (typed_page_with_picture(pymupdf.Rect(480, 20, 560, 60)), pdf("Dose 10 mg")):
        win.load(data, "pdf", "a.pdf")
        wait(win)
        assert win.status.text() == "Copied from the PDF's own text."


TURN_LINES = ("Patient: Elena Ruiz", "Warfarin 2.5 mg daily", "Please call the office today")


def turned(quarters, *lines):
    pix = pymupdf.Pixmap(ocr.sample_png(list(lines or TURN_LINES), dpi=200))
    a = np.rot90(np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3], quarters)
    a = np.ascontiguousarray(a)
    return pymupdf.Pixmap(pymupdf.csRGB, a.shape[1], a.shape[0], a.tobytes(), 0).tobytes("png")


@pytest.mark.parametrize("quarters", [1, 2, 3])
def test_a_turned_page_turns_itself_and_a_box_still_reads(win, quarters):
    win.load(turned(quarters), "png", "Pasted picture")
    wait(win)
    assert "Warfarin 2.5 mg daily" in win.text.toPlainText()
    assert win.view.width() > win.view.height()  # the picture shown is upright again
    w, h = win.view.width() / win.view._scale, win.view.height() / win.view._scale
    win.read(pymupdf.Rect(0, 0, w, h * 0.45))
    wait(win)
    assert "Patient" in win.text.toPlainText() and "office" not in win.text.toPlainText()


def test_turn_page_button(win):
    picture(win, *TURN_LINES)
    wide = win.view.width() > win.view.height()
    win.turn_btn.click()
    wait(win)
    assert (win.view.width() > win.view.height()) != wide
    for _ in range(3):
        win.turn_btn.click()
        wait(win)
    assert "Warfarin 2.5 mg daily" in win.text.toPlainText()


def test_table_or_columns_switch_only_when_it_could_be_either(win):
    picture(win, "Plain line one", "Plain line two")
    assert not win.layout_box.isVisibleTo(win)
    doc = pymupdf.open()
    page = doc.new_page()
    for i, (a, b) in enumerate([("Take one tablet daily", "Return in ten days"),
                                ("Call if it worsens", "Bring all your medicines")]):
        page.insert_text((60, 100 + 20 * i), a)
        page.insert_text((330, 100 + 20 * i), b)
    win.load(doc.tobytes(), "pdf", "either.pdf")
    wait(win)
    assert win.layout_box.isVisibleTo(win)
    first = win.text.toPlainText()
    win.layout_box.setCurrentIndex(1 - win.layout_box.currentIndex())
    second = win.text.toPlainText()
    assert first != second and ("\t" in first) != ("\t" in second)


def test_a_table_is_not_wrapped_on_screen(win):
    win.on_read(win.job, "Test\tResult\nGlucose\t112", "ocr")
    assert win.text.lineWrapMode() == win.text.LineWrapMode.NoWrap
    win.on_read(win.job, "An ordinary sentence.", "ocr")
    assert win.text.lineWrapMode() == win.text.LineWrapMode.WidgetWidth
