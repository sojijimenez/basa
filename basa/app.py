"""BASA main window: a picture or PDF on the left, its text on the right, ready to copy."""
import os
import sys
import tempfile
from datetime import datetime, timezone

import pymupdf
from PySide6.QtCore import (QBuffer, QEvent, QIODevice, QObject, QPointF, QRectF, QSettings, Qt, QThread, QTimer,
                            QUrl, Signal, Slot)
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QImage, QKeySequence, QPainter, QPalette, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPlainTextEdit,
                               QPushButton, QScrollArea, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from basa import ocr, updatecheck

APP_NAME = "BASA"
BRAND = f"{APP_NAME} by sojicreates"
TAGLINE = "Bilingual Assistant for Scanned Attachments"
VERSION = "1.0.4"
FILE_TYPES = ("pdf", "png", "jpg", "jpeg", "jfif", "tif", "tiff", "bmp", "gif", "webp")
NAVY, GOLD = "#002060", "#FFC000"  # USAD / Pahina palette
CHECK_NOTE = "Check names, numbers and doses against the original."


class Reader(QObject):
    """Runs the OCR away from the window, so the window never freezes. Opens its own copy of the document."""
    done = Signal(int, str, str)
    failed = Signal(int, str)

    @Slot(int, object, object, int, object)
    def run(self, job, data, filetype, page_no, clip):
        try:
            doc, is_picture = ocr.open_source(data, filetype)
            page = doc[page_no]
            text, how = ocr.read(page, clip, ocr.ocr_dpi(page, is_picture), use_text_layer=not is_picture)
            self.done.emit(job, text, how)
        except Exception as e:  # shown to the user, never a crash
            self.failed.emit(job, str(e))


class PageView(QWidget):
    """The page as a picture. Dragging a box on it asks for the text in that box only."""
    box_drawn = Signal(object)  # pymupdf.Rect in page points

    def __init__(self):
        super().__init__()
        self._pix = None
        self._scale = 1.0
        self._start = None
        self._box = None
        self.setCursor(Qt.CrossCursor)

    def set_page(self, pix, scale):
        self._pix, self._scale, self._box = pix, scale, None
        self.setFixedSize(pix.deviceIndependentSize().toSize())
        self.update()

    def clear_box(self):
        self._box = None
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        if self._pix:
            p.drawPixmap(0, 0, self._pix)
        if self._box:
            p.fillRect(self._box, QColor(255, 192, 0, 60))
            p.setPen(QPen(QColor(NAVY), 2, Qt.DashLine))
            p.drawRect(self._box)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._pix:
            self._start = e.position()
            self._box = QRectF(self._start, self._start)

    def mouseMoveEvent(self, e):
        if self._start is not None:
            self._box = QRectF(self._start, e.position()).normalized() & QRectF(self.rect())
            self.update()

    def mouseReleaseEvent(self, e):
        if self._start is None:
            return
        self._start = None
        box = self._box
        if box is None or box.width() < 6 or box.height() < 6:  # a click, not a box
            self.clear_box()
            return
        s = self._scale
        self.box_drawn.emit(pymupdf.Rect(box.left() / s, box.top() / s, box.right() / s, box.bottom() / s))


class DropHint(QLabel):
    """The empty state: what to do, in one box. Clicking it opens a file."""
    clicked = Signal()

    def __init__(self):
        super().__init__(
            "<p style='font-size:17pt; font-weight:600'>Press Ctrl+V to paste a picture</p>"
            "<p style='font-size:11pt'>or drag a PDF or picture into this box<br>or click here to choose a file</p>"
            "<p style='font-size:10pt; color:#555'><br>Tip: press <b>Windows key + Shift + S</b> to snip any part "
            "of your screen,<br>then come back here and press <b>Ctrl+V</b>.</p>")
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(f"QLabel {{ border: 3px dashed {NAVY}; border-radius: 14px; background: #F0F4FA;"
                           f" color: {NAVY}; margin: 14px; padding: 20px; }}")

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()


class MainWindow(QMainWindow):
    want_read = Signal(int, object, object, int, object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{BRAND} - {TAGLINE}")
        self.resize(1200, 760)
        self.setAcceptDrops(True)
        self.data = self.filetype = self.doc = None
        self.is_picture = False
        self.page_no = 0
        self.zoom = 1.0
        self.job = 0
        self._settings = QSettings("BASA", "BASA")
        self._build_menu()

        # left: the picture or PDF
        self.hint = DropHint()
        self.hint.clicked.connect(self.open_file)
        self.view = PageView()
        self.view.box_drawn.connect(self.read)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.view)
        self.scroll.setAlignment(Qt.AlignHCenter)
        self.scroll.setStyleSheet("QScrollArea { background: #E6E9EC; border: none; }")
        self.scroll.viewport().installEventFilter(self)  # Ctrl + mouse wheel zooms
        self.stack = QStackedWidget()
        self.stack.addWidget(self.hint)
        self.stack.addWidget(self.scroll)

        bar = QHBoxLayout()
        self.open_btn = self._button("Open file...", self.open_file)
        self.paste_btn = self._button("Paste  (Ctrl+V)", self.paste)
        self.prev_btn = self._button("<", lambda: self.go_page(-1), 34)
        self.page_lbl = QLabel()
        self.next_btn = self._button(">", lambda: self.go_page(1), 34)
        self.whole_btn = self._button("Read whole page", lambda: self.read(None))
        self.out_btn = self._button("-", lambda: self.set_zoom(self.zoom / 1.25), 34)
        self.in_btn = self._button("+", lambda: self.set_zoom(self.zoom * 1.25), 34)
        for w in (self.open_btn, self.paste_btn):
            bar.addWidget(w)
        bar.addSpacing(12)
        for w in (self.prev_btn, self.page_lbl, self.next_btn):
            bar.addWidget(w)
        bar.addStretch()
        for w in (self.whole_btn, self.out_btn, self.in_btn):
            bar.addWidget(w)
        self.box_tip = QLabel("Drag a box over the part you want. No box = the whole page.")
        self.box_tip.setStyleSheet("color: #555;")
        left = QVBoxLayout()
        left.addLayout(bar)
        left.addWidget(self.stack, 1)
        left.addWidget(self.box_tip)

        # right: the text
        title = QLabel(f"<span style='font-size:15pt; font-weight:700; color:{NAVY}'>Text</span>")
        self.text = QPlainTextEdit()
        self.text.setAcceptDrops(False)  # a file dropped here opens it instead of pasting its name
        self.text.setPlaceholderText("The text will appear here.")
        self.text.setFont(QFont("Segoe UI", 12))
        self.copy_btn = QPushButton("Copy text")
        self.copy_btn.setMinimumHeight(44)
        self.copy_btn.setStyleSheet(f"QPushButton {{ background: {NAVY}; color: white; font-size: 13pt;"
                                    f" font-weight: 600; border-radius: 6px; }}"
                                    f" QPushButton:hover {{ background: #1F497D; }}"
                                    f" QPushButton:disabled {{ background: #9AA6BF; }}")
        self.copy_btn.clicked.connect(self.copy_text)
        self.status = QLabel()
        self.status.setWordWrap(True)
        right = QVBoxLayout()
        right.addWidget(title)
        right.addWidget(self.text, 1)
        right.addWidget(self.copy_btn)
        right.addWidget(self.status)

        split = QSplitter()
        for lay in (left, right):
            w = QWidget()
            w.setLayout(lay)
            split.addWidget(w)
        split.setSizes([700, 500])
        self.setCentralWidget(split)
        self.footer = QLabel(f" {BRAND} ")
        self.statusBar().addPermanentWidget(self.footer)

        self.thread = QThread(self)
        self.reader = Reader()
        self.reader.moveToThread(self.thread)
        self.want_read.connect(self.reader.run)
        self.reader.done.connect(self.on_read)
        self.reader.failed.connect(self.on_failed)
        self.thread.start()

        QApplication.instance().installEventFilter(self)  # Ctrl+V anywhere in the window
        self.update_controls()
        self.say("Ready.")
        QTimer.singleShot(3000, self._check_updates)  # a few seconds after the window is up

    def _build_menu(self):
        help_menu = self.menuBar().addMenu("&Help")
        check = QAction("Check for &updates...", self)
        check.triggered.connect(lambda: self._check_updates(manual=True))
        help_menu.addAction(check)
        self.act_auto_update = QAction("Check for updates when BASA &starts", self, checkable=True)
        self.act_auto_update.setChecked(self._settings.value("check_for_updates", True, type=bool))
        self.act_auto_update.toggled.connect(self._set_auto_update)
        help_menu.addAction(self.act_auto_update)

    def _button(self, text, slot, width=None):
        b = QPushButton(text)
        b.clicked.connect(slot)
        if width:
            b.setFixedWidth(width)
        return b

    def say(self, text, colour="#333"):
        self.status.setStyleSheet(f"color: {colour};")
        self.status.setText(text)

    def update_controls(self):
        has = self.doc is not None
        many = has and self.doc.page_count > 1
        for w in (self.prev_btn, self.page_lbl, self.next_btn):
            w.setVisible(many)
        if many:
            self.page_lbl.setText(f"Page {self.page_no + 1} of {self.doc.page_count}")
            self.prev_btn.setEnabled(self.page_no > 0)
            self.next_btn.setEnabled(self.page_no < self.doc.page_count - 1)
        for w in (self.whole_btn, self.out_btn, self.in_btn, self.box_tip):
            w.setVisible(has)
        self.copy_btn.setEnabled(bool(self.text.toPlainText().strip()))
        self.stack.setCurrentIndex(1 if has else 0)

    # ---- getting a picture or PDF in

    def open_file(self):
        pattern = " ".join(f"*.{t}" for t in FILE_TYPES)
        path, _ = QFileDialog.getOpenFileName(self, "Open a PDF or picture", "", f"PDFs and pictures ({pattern})")
        if path:
            self.load_file(path)

    def load_file(self, path):
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        if ext not in FILE_TYPES:
            self.say(f"BASA can't open .{ext} files. It opens PDFs and pictures (PNG, JPG, TIFF, BMP, GIF).", "#C00000")
            return
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as e:
            self.say(f"Couldn't open the file: {e.strerror}.", "#C00000")
            return
        self.load(data, ext, os.path.basename(path))

    def paste(self):
        md = QGuiApplication.clipboard().mimeData()
        if md.hasImage():
            img = QImage(QGuiApplication.clipboard().image())
            if not img.isNull():
                buf = QBuffer()
                buf.open(QIODevice.WriteOnly)
                img.save(buf, "PNG")
                self.load(bytes(buf.data()), "png", "Pasted picture")
                return True
        files = [u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md.hasUrls() else []
        if files:
            self.load_file(files[0])
            return True
        self.say("There is no picture to paste. Press Windows key + Shift + S to snip part of the screen, "
                 "or copy a picture, then press Ctrl+V here.", "#C00000")
        return False

    def load(self, data, filetype, name):
        try:
            doc, is_picture = ocr.open_source(data, filetype)
            if doc.page_count == 0:
                raise ValueError("no pages")
        except Exception:
            self.say(f"Couldn't read \"{name}\". It may be damaged, or not really a PDF or picture.", "#C00000")
            return
        self.data, self.filetype, self.doc, self.is_picture = data, filetype, doc, is_picture
        self.page_no, self.zoom = 0, 1.0
        self.setWindowTitle(f"{name} - {BRAND}")
        self.update_controls()
        self.show_page()
        self.read(None)

    def go_page(self, step):
        self.page_no = max(0, min(self.doc.page_count - 1, self.page_no + step))
        self.update_controls()
        self.show_page()
        self.read(None)

    # ---- showing it

    def set_zoom(self, zoom):
        self.zoom = max(0.25, min(6.0, zoom))
        self.show_page()

    def show_page(self):
        if self.doc is None:
            return
        page = self.doc[self.page_no]
        fit = max(100, self.scroll.viewport().width() - 24) / page.rect.width
        if self.is_picture:
            fit = min(fit, 1.5)  # a small snip is not blown up until it blurs
        scale = fit * self.zoom
        dpr = self.devicePixelRatioF()
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale * dpr, scale * dpr), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        qpix = QPixmap.fromImage(img)
        qpix.setDevicePixelRatio(dpr)
        self.view.set_page(qpix, scale)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.show_page()

    def showEvent(self, e):
        super().showEvent(e)
        self.show_page()

    # ---- reading

    def read(self, clip):
        if self.doc is None:
            return
        if clip is None:
            self.view.clear_box()
        self.job += 1
        self.text.clear()
        self.text.setPlaceholderText("Reading...")
        self.update_controls()
        self.say("Reading..." if clip is None else "Reading the box...")
        self.want_read.emit(self.job, self.data, self.filetype, self.page_no, clip)

    def on_read(self, job, text, how):
        if job != self.job:  # an older request finished after a newer one started
            return
        self.text.setPlaceholderText("The text will appear here.")
        self.text.setPlainText(text)
        self.update_controls()
        if not text.strip():
            self.say("No text found here. Try a bigger box, or a clearer picture.", "#C00000")
        elif how == "text":
            self.say("Done. This text came straight from the PDF, so it is exact.", "#1B7F3B")
        else:
            self.say(f"Done. Read from the picture. {CHECK_NOTE}", "#1B7F3B")

    def on_failed(self, job, message):
        if job == self.job:
            self.text.setPlaceholderText("The text will appear here.")
            self.update_controls()
            self.say(f"Couldn't read it: {message}", "#C00000")

    def copy_text(self):
        text = self.text.toPlainText()
        if text.strip():
            QGuiApplication.clipboard().setText(text)
            self.say("Copied. Paste it with Ctrl+V wherever you need it.", "#1B7F3B")

    # ---- keyboard, mouse wheel, drag and drop

    def eventFilter(self, obj, e):
        if e.type() == QEvent.KeyPress and e.matches(QKeySequence.Paste) and self.isActiveWindow():
            md = QGuiApplication.clipboard().mimeData()
            if md.hasImage() or md.hasUrls() or not self.text.hasFocus():
                self.paste()
                return True  # plain text pasted into the text box is left to the text box
        if obj is self.scroll.viewport() and e.type() == QEvent.Wheel and e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15))
            return True
        return super().eventFilter(obj, e)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasImage():
            e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        files = [u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md.hasUrls() else []
        if files:
            self.load_file(files[0])
        elif md.hasImage():
            buf = QBuffer()
            buf.open(QIODevice.WriteOnly)
            QImage(md.imageData()).save(buf, "PNG")
            self.load(bytes(buf.data()), "png", "Dropped picture")

    # ---- update notice (asks GitHub only for the newest version number; no document data leaves the PC)

    def _set_auto_update(self, on):
        self._settings.setValue("check_for_updates", bool(on))
        self._settings.sync()

    def _check_updates(self, manual=False, now=None):
        """At start: once every 12 hours (the saved answer is used in between), only if the switch is on."""
        s, now = self._settings, now or datetime.now(timezone.utc)
        if not manual:
            if not s.value("check_for_updates", True, type=bool):
                return
            if not updatecheck.due(s.value("update_last_check"), now):
                return self._update_result(s.value("update_latest"), manual=False, save=False)
        self._update_fetch = updatecheck.Fetch(self)
        self._update_fetch.done.connect(lambda v: self._update_result(v or None, manual))
        QApplication.instance().aboutToQuit.connect(self._update_fetch.wait)  # never destroy a running thread
        self._update_fetch.start()

    def _update_result(self, latest, manual, save=True):
        s = self._settings
        if latest and save:
            s.setValue("update_last_check", datetime.now(timezone.utc).strftime(updatecheck.STAMP))
            s.setValue("update_latest", latest)
        if not latest:
            if manual:
                self._tell("Could not reach the update page. Check your internet connection and try again.")
        elif not updatecheck.is_newer(latest, VERSION):
            if manual:
                self._tell(f"You have the newest version ({VERSION}).")
        elif manual or latest != s.value("update_dismissed"):
            if self._ask_update(latest):
                QDesktopServices.openUrl(QUrl(updatecheck.DOWNLOAD_URL))
            else:
                s.setValue("update_dismissed", latest)
        s.sync()

    def _ask_update(self, latest) -> bool:
        box = QMessageBox(QMessageBox.Icon.Information, APP_NAME,
                          f"{APP_NAME} {latest} is available. You have {VERSION}.", parent=self)
        box.setInformativeText("Download opens the page where you get the new setup file. "
                               "Run it over your current copy.")
        download = box.addButton("Download", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is download

    def _tell(self, text):
        QMessageBox.information(self, APP_NAME, text)

    def closeEvent(self, e):
        self.thread.quit()
        self.thread.wait(3000)
        super().closeEvent(e)


def selftest():
    """For the installed program: read a built-in English and Spanish sample, write the result to
    %TEMP%\\BASA-selftest.txt (a windowed program has no console). Exit code 0 when both languages read."""
    out = os.path.join(tempfile.gettempdir(), "BASA-selftest.txt")
    try:
        doc, is_pic = ocr.open_source(ocr.sample_png(["Patient name: John Smith", "El paciente tiene dolor de cabeza."]),
                                      "png")
        text, how = ocr.read(doc[0], None, ocr.ocr_dpi(doc[0], is_pic), use_text_layer=False)
        ok = "Patient" in text and "paciente" in text
        result = f"{'PASS' if ok else 'FAIL'}\n{how}\n{text}\n"
    except Exception as e:
        ok, result = False, f"FAIL\n{e!r}\n"
    with open(out, "w", encoding="utf-8") as f:
        f.write(result)
    return 0 if ok else 1


def main(argv=None):
    argv = sys.argv if argv is None else argv
    if "--selftest" in argv:
        return selftest()
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")  # BASA's own light look, the same in Windows light and dark mode
    pal = app.palette()
    for role, colour in ((QPalette.Window, "#F0F4FA"), (QPalette.Base, "#FFFFFF"), (QPalette.AlternateBase, "#F0F4FA"),
                         (QPalette.WindowText, "#161616"), (QPalette.Text, "#161616"), (QPalette.Button, "#FFFFFF"),
                         (QPalette.ButtonText, "#161616"), (QPalette.PlaceholderText, "#4B5766"),
                         (QPalette.Highlight, NAVY), (QPalette.HighlightedText, "#FFFFFF"),
                         (QPalette.ToolTipBase, "#FFFFFF"), (QPalette.ToolTipText, "#161616")):
        pal.setColor(role, QColor(colour))
    app.setPalette(pal)
    app.setFont(QFont("Segoe UI", 10))
    icon = os.path.join(ocr.resource_dir(), "app.ico")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    win = MainWindow()
    win.show()
    files = [a for a in argv[1:] if not a.startswith("--") and os.path.isfile(a)]
    if files:
        win.load_file(files[0])
    return app.exec()
