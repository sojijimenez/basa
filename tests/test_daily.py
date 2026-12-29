"""Batch 3: smoother daily use."""
import pymupdf
from PySide6.QtCore import QMimeData, QPoint, QUrl, Qt
from PySide6.QtGui import QDropEvent, QGuiApplication, QTextCursor

from basa import app as basa_app
from basa import ocr
from test_app import pdf, picture, wait, win  # noqa: F401

PRIVATE = ("CanIncludeInClipboardHistory", "CanUploadToCloudClipboard", "ExcludeClipboardContentFromMonitorProcessing")


def pages(n):
    doc = pymupdf.open()
    for i in range(n):
        doc.new_page().insert_text((72, 72), f"Sheet number {i + 1}")
    return doc.tobytes()


def open_pages(win, n):
    win.load(pages(n), "pdf", "long.pdf")
    wait(win)


def test_the_last_five_results_can_be_brought_back_and_say_where_they_came_from(win):
    for i in range(7):
        win.load(pdf(f"Result {i}"), "pdf", f"doc{i}.pdf")
        wait(win)
    assert win.recent_box.count() == 5
    labels = [win.recent_box.itemText(i) for i in range(5)]
    assert "doc6.pdf" in labels[0] and "doc2.pdf" in labels[4] and "M" in labels[0]  # name and time of day
    win.pick_recent(4)
    assert win.text.toPlainText() == "Result 2"
    assert "doc2.pdf" in win.status.text() and basa_app.AMBER in win.status.styleSheet()


def test_a_typed_fix_stays_with_its_result(win):
    win.load(pdf("First reading"), "pdf", "a.pdf")
    wait(win)
    win.text.setPlainText("First reading, fixed by me")
    win.load(pdf("Second reading"), "pdf", "b.pdf")
    wait(win)
    win.pick_recent(1)
    assert win.text.toPlainText() == "First reading, fixed by me"
    win.pick_recent(0)
    assert win.text.toPlainText() == "Second reading"


def test_clear_forgets_the_past_results(win):
    win.load(pdf("Secret one"), "pdf", "a.pdf")
    wait(win)
    win.clear_btn.click()
    assert not win.results and not win.recent_box.isVisibleTo(win) and not win.pages
    win.load(pdf("Two"), "pdf", "b.pdf")
    wait(win)
    assert win.recent_box.count() == 1


def test_copy_keeps_the_text_out_of_history_and_cloud(win):
    picture(win, "Dose 10 mg")
    win.copy_text()
    formats = " ".join(QGuiApplication.clipboard().mimeData().formats())
    assert all(name in formats for name in PRIVATE)


def test_ctrl_c_in_the_text_box_is_private_too(win):
    picture(win, "Dose 10 mg")
    win.text.selectAll()
    win.text.copy()
    assert all(n in " ".join(QGuiApplication.clipboard().mimeData().formats()) for n in PRIVATE)


def test_copy_takes_the_selection_and_ctrl_shift_c_takes_all(win):
    win.on_read(win.job, "Alpha\nBravo", "ocr")
    cursor = win.text.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(8, QTextCursor.KeepAnchor)
    win.text.setTextCursor(cursor)
    win.copy_text()
    assert QGuiApplication.clipboard().text() == "Alpha\nBr"
    win.copy_all()
    assert QGuiApplication.clipboard().text() == "Alpha\nBravo"


def test_help_has_the_steps_to_stop_windows_saving_snips(win, monkeypatch):
    said = []
    monkeypatch.setattr(win, "_tell", said.append)
    win.act_snips.trigger()
    assert "Automatically save" in said[0] and "Snipping Tool" in said[0]


def click_word(win, word):
    at = win.text.toPlainText().index(word) + 1
    win.word_clicked(at)
    return win.view.word_box


def test_clicking_a_word_shows_where_it_is_in_the_picture(win):
    picture(win, "Alpha first line", "Bravo second line")
    top, bottom = click_word(win, "Alpha"), click_word(win, "Bravo")
    assert top and bottom and top.bottom() < bottom.top()
    assert bottom.left() < win.view.width() / 4


def test_clicking_the_second_of_two_equal_words(win):
    picture(win, "Dose 10 mg", "Dose 20 mg")
    win.word_clicked(win.text.toPlainText().rindex("Dose") + 1)
    second = win.view.word_box
    assert second.top() > click_word(win, "Dose").bottom()


def test_clicking_a_word_on_a_typed_turned_page(win):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Topword here")
    page.set_rotation(180)
    win.load(doc.tobytes(), "pdf", "a.pdf")
    wait(win)
    box = click_word(win, "Topword")
    assert box.top() > win.view.height() / 2  # shown upside down, so it is at the bottom


def test_read_all_pages(win):
    open_pages(win, 3)
    assert win.all_btn.isVisibleTo(win)
    win.all_btn.click()
    wait(win)
    assert win.text.toPlainText() == "Sheet number 1\n\nSheet number 2\n\nSheet number 3"
    assert not win.cancel_btn.isVisibleTo(win)
    win.word_clicked(win.text.toPlainText().index("3"))
    assert win.page_no == 2 and win.view.word_box is not None


def test_read_all_pages_can_be_cancelled(win):
    open_pages(win, 30)
    win.all_btn.click()
    assert win.cancel_btn.isVisibleTo(win)
    win.cancel_btn.click()
    wait(win)
    assert not win.cancel_btn.isVisibleTo(win) and "Stopped" in win.status.text()
    assert "Sheet number 30" not in win.text.toPlainText()


def test_quick_page_turns_read_only_the_page_she_stops_on(win, monkeypatch):
    open_pages(win, 40)
    seen = []
    real = ocr.read
    monkeypatch.setattr(ocr, "read", lambda page, *a, **k: (seen.append(page.number), real(page, *a, **k))[1])
    for _ in range(8):
        win.next_btn.click()
    assert win.page_no == 8 and win.text.toPlainText() == ""
    wait(win)
    assert seen == [8] and win.text.toPlainText() == "Sheet number 9"
    win.prev_btn.click()
    wait(win)
    del seen[:]
    win.next_btn.click()  # already read: there at once, not read again
    assert win.text.toPlainText() == "Sheet number 9" and not seen


def test_page_number_box(win):
    open_pages(win, 12)
    win.page_box.setValue(11)
    wait(win)
    assert win.page_no == 10 and win.text.toPlainText() == "Sheet number 11"


def test_two_dropped_files_say_only_the_first_opened(win, tmp_path):
    paths = []
    for name in ("one.pdf", "two.pdf"):
        (tmp_path / name).write_bytes(pdf(name))
        paths.append(tmp_path / name)
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    win.dropEvent(QDropEvent(QPoint(5, 5), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
    wait(win)
    assert "first of 2 files" in win.status.text()


def test_small_buttons_have_names_and_tooltips(win):
    for b in (win.out_btn, win.in_btn, win.prev_btn, win.next_btn):
        assert b.toolTip() and b.accessibleName()
    keys = {s.key().toString() for s in win.shortcuts}
    assert {"Ctrl+O", "Ctrl+Shift+C", "PgUp", "PgDown"} <= keys


def test_window_size_is_remembered(win):
    win.resize(780, 600)  # inside the 800 wide test screen
    win.close()
    again = basa_app.MainWindow()
    assert (again.width(), again.height()) == (780, 600)
    again.close()


def test_reading_and_copying_writes_nothing_to_disk(win, monkeypatch):
    import builtins
    wrote = []
    real = builtins.open

    def spy(file, mode="r", *a, **k):
        if set(mode) & set("wax+"):
            wrote.append(file)
        return real(file, mode, *a, **k)

    monkeypatch.setattr(builtins, "open", spy)
    picture(win, "Secret 10 mg")
    win.copy_text()
    win.close()
    assert not wrote


def test_read_whole_page_reads_again_after_she_damages_the_text(win):
    picture(win, "Warfarin 2.5 mg daily")
    wait(win)
    win.text.setPlainText("oops")
    win.whole_btn.click()
    wait(win)
    assert "Warfarin 2.5 mg daily" in win.text.toPlainText()
    assert any(e["text"] == "oops" for e in win.results)


def test_a_page_from_read_all_still_offers_table_or_columns(win):
    doc = pymupdf.open()
    for n in (1, 2):
        page = doc.new_page()
        for i, row in enumerate([("Glucose", "112"), ("Sodium", "140")]):
            page.insert_text((72, 100 + 24 * i), row[0])
            page.insert_text((300, 100 + 24 * i), row[1])
    win.load(doc.tobytes(), "pdf", "two.pdf")
    wait(win)
    win.clear_recent()
    win.read_all()
    wait(win)
    win.next_btn.click()
    wait(win)
    assert win.either is not None and not win.layout_box.isHidden()
