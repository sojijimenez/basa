"""BASA main window: a picture or PDF on the left, its text on the right, ready to copy."""
import os
import re
import sys
import tempfile
from datetime import datetime, timezone

import pymupdf
from PySide6.QtCore import (QBuffer, QEvent, QIODevice, QMimeData, QObject, QPointF, QRectF, QSettings, Qt, QThread,
                            QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QImage, QKeySequence, QPainter, QPalette, QPen,
                           QPixmap, QShortcut, QTextCharFormat, QTextCursor)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QSplitter, QStackedWidget,
                               QTextEdit, QVBoxLayout, QWidget)

from basa import look, marks, ocr, updatecheck

APP_NAME = "BASA"
BRAND = f"{APP_NAME} by sojicreates"
TAGLINE = "Bilingual Assistant for Scanned Attachments"
VERSION = "1.1.0"
FILE_TYPES = ("pdf", "png", "jpg", "jpeg", "jfif", "tif", "tiff", "bmp", "gif", "webp")
NAVY, GOLD = "#002060", "#FFC000"  # USAD / Pahina palette
RED, GREEN, AMBER = "#C00000", "#1B7F3B", "#8A5300"  # green only for what is certain, like "Copied"
MARK_FILL, MARK_LINE, DOUBT_LINE = QColor(255, 170, 0, 80), QColor("#D97706"), QColor("#E5484D")  # light or dark
RECENT = 5  # past results kept, in memory only
PAGE_WAIT = 350  # ms on a page before it is read, so flipping past pages does not read them
# Windows clipboard formats that keep copied text out of clipboard history and the cloud clipboard
PRIVATE = ("CanIncludeInClipboardHistory", "CanUploadToCloudClipboard", "ExcludeClipboardContentFromMonitorProcessing")
SNIP_STEPS = ("Windows can save a copy of every snip on the computer. To stop it:\n\n"
              "1. Open the Start menu, type Snipping Tool and open it.\n"
              "2. Click the three dots (...) at the top right, then Settings.\n"
              "3. Turn off \"Automatically save screenshots\".\n\n"
              "Snips already saved are usually in Pictures, then Screenshots.")


def private_copy(text):
    """Text for the clipboard, marked so Windows does not remember it or send it to the cloud."""
    md = QMimeData()
    md.setText(text)
    for name in PRIVATE:
        md.setData(f'application/x-qt-windows-mime;value="{name}"', bytes(4))  # a zero: "no"
    return md


class TextBox(QPlainTextEdit):
    def createMimeDataFromSelection(self):  # Ctrl+C, Ctrl+X, right-click Copy and dragging text out
        return private_copy(self.textCursor().selectedText().replace("\u2029", "\n"))


def word_at(text, pos, words):
    """The entry of `words` (page, word, x0, y0, x1, y1) for the word at `pos` in `text`, or None. A word that
    appears more than once is told apart by the words beside it, then by how many came before."""
    tokens = [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", text)]
    here = next((i for i, (a, b, _) in enumerate(tokens) if a <= pos <= b), None)
    if here is None:
        return None
    token = tokens[here][2]
    found = [i for i, w in enumerate(words) if w[1] == token]
    if not found:
        return None
    nth = sum(t[2] == token for t in tokens[:here])

    def beside(j):
        return sum(0 <= here + d < len(tokens) and 0 <= found[j] + d < len(words)
                   and tokens[here + d][2] == words[found[j] + d][1] for d in (-2, -1, 1, 2))

    best = max(range(len(found)), key=lambda j: (beside(j), -abs(j - nth)))
    return words[found[best]]


class Reader(QObject):
    """Runs the OCR away from the window, so the window never freezes. Opens its own copy of the document."""
    done = Signal(int, str, str)
    doubted = Signal(int, object)  # always follows done: the doubtful words, found by reading a second time
    failed = Signal(int, str)
    turned = Signal(int, int)  # the page was turned by itself, this many degrees
    either = Signal(int, str, str)  # could be a table or columns: which one done sent, and the other way
    found = Signal(int, object)  # sent before done: where each word is on the page
    latest = 0  # newest job asked for; a second reading of an older one is skipped

    @Slot(int, object, object, int, object, object)
    def run(self, job, data, filetype, page_no, clip, turn):
        """turn: degrees the page is turned; None means never turned yet, so a page read as nonsense may turn itself."""
        if job != self.latest:  # she has moved on: do not spend time reading it
            return
        try:
            doc, is_picture = ocr.open_source(data, filetype)
            page = doc[page_no]
            page.set_rotation((page.rotation + (turn or 0)) % 360)
            dpi = ocr.ocr_dpi(page, is_picture)
            how_to = dict(use_text_layer=not is_picture, smooth=is_picture)
            info, words = {}, []
            text, how = ocr.read(page, clip, dpi, info=info, words=words, **how_to)
            if how == "ocr" and turn is None and clip is None and ocr.looks_turned(text):
                found = ocr.find_turn(page, dpi, text)
                if found:
                    page.set_rotation((page.rotation + found) % 360)
                    info, words = {}, []
                    text, how = ocr.read(page, clip, dpi, info=info, words=words, **how_to)
                    self.turned.emit(job, found)
            if how == "text" and ocr.has_unread_picture(page, clip):
                how = "partial"  # the PDF's own text, with a picture left out
            self.found.emit(job, [(page_no, *w) for w in words])
            self.done.emit(job, text, how)
            if info:
                self.either.emit(job, info["layout"], info["other"])
        except Exception as e:  # shown to the user, never a crash
            self.failed.emit(job, str(e))
            return
        doubts = [], []
        if how == "ocr" and text.strip() and job == self.latest:
            try:
                again = {}
                second = ocr.second_read(page, clip, dpi, info=again)
                doubts = (marks.doubt_spans(text, second),
                          marks.doubt_spans(info["other"], again.get("other", second)) if info else [])
            except Exception:  # the text and its number marks are already shown
                pass
        self.doubted.emit(job, doubts)


class PageView(QWidget):
    """The page as a picture. Dragging a box on it asks for the text in that box only."""
    box_drawn = Signal(object)  # pymupdf.Rect in page points

    def __init__(self):
        super().__init__()
        self._pix = None
        self._scale = 1.0
        self._start = None
        self._box = None
        self.word_box = None  # the word she clicked in the text
        self.setCursor(Qt.CrossCursor)

    def set_page(self, pix, scale):
        self._pix, self._scale, self._box, self.word_box = pix, scale, None, None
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
        if self.word_box:
            p.fillRect(self.word_box, MARK_FILL)
            p.setPen(QPen(DOUBT_LINE, 2))
            p.drawRect(self.word_box)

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
            "<p style='font-size:10pt'><br>Tip: press <b>Windows key + Shift + S</b> to snip any part "
            "of your screen,<br>then come back here and press <b>Ctrl+V</b>.</p>")
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("drophint")

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()


class MainWindow(QMainWindow):
    want_read = Signal(int, object, object, int, object, object)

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
        self.reading = False
        self.how = ""
        self._read_text = ""  # the text as BASA put it there; anything else means it was edited
        self._doubts = []  # cursors on the doubtful words; they move with her typing
        self.turns = {}  # page number: degrees it is turned
        self.either = None  # [layout shown, the other text, its doubtful spans] when it could be either
        self.results = []  # past results, newest first. In memory only, never saved.
        self.pages = {}  # (page number, turn): the result of reading that whole page, so it is read once
        self.current = None  # the result in the text box
        self.doc_no, self.name = 0, ""
        self.reading_page, self.reading_clip = 0, None
        self.all = None  # progress while reading all pages
        self.note = ""  # said in front of the next messages, such as "Opened the first of 2 files. "
        self._words = []
        self._later = QTimer(self, singleShot=True, interval=PAGE_WAIT)
        self._later.timeout.connect(self._send)
        self._settings = QSettings("BASA", "BASA")
        if self._settings.value("window") is not None:
            self.restoreGeometry(self._settings.value("window"))
        self._build_menu()

        # left: the picture or PDF
        self.hint = DropHint()
        self.hint.clicked.connect(self.open_file)
        self.view = PageView()
        self.view.box_drawn.connect(self.read)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.view)
        self.scroll.setAlignment(Qt.AlignHCenter)
        self.scroll.setObjectName("pages")
        self.scroll.viewport().installEventFilter(self)  # Ctrl + mouse wheel zooms
        self.stack = QStackedWidget()
        self.stack.addWidget(self.hint)
        self.stack.addWidget(self.scroll)

        bar = QHBoxLayout()
        self.open_btn = self._button("Open file...", self.open_file)
        self.paste_btn = self._button("Paste  (Ctrl+V)", self.paste)
        self.prev_btn = self._button("<", lambda: self.go_page(-1), 34)
        self.page_lbl = QLabel("Page")
        self.page_box = QSpinBox()
        self.page_box.setButtonSymbols(QSpinBox.NoButtons)
        self.page_box.setKeyboardTracking(False)  # typing 12 does not stop at page 1 on the way
        self.page_box.setAccessibleName("Page number")
        self.page_box.setToolTip("Type a page number and press Enter")
        self.page_box.valueChanged.connect(lambda n: self.go_page(n - 1 - self.page_no))
        self.pages_lbl = QLabel()
        self.next_btn = self._button(">", lambda: self.go_page(1), 34)
        self.all_btn = self._button("Read all pages", self.read_all)
        self.cancel_btn = self._button("Cancel", self.cancel_all)
        self.whole_btn = self._button("Read whole page", lambda: self.read(None, fresh=True))
        self.turn_btn = self._button("Turn page", self.turn_page)
        self.out_btn = self._button("-", lambda: self.set_zoom(self.zoom / 1.25), 34)
        self.in_btn = self._button("+", lambda: self.set_zoom(self.zoom * 1.25), 34)
        bar.addStretch()
        pages = QHBoxLayout()
        for w in (self.prev_btn, self.page_lbl, self.page_box, self.pages_lbl, self.next_btn, self.all_btn,
                  self.cancel_btn):
            pages.addWidget(w)
        pages.addStretch()
        for button, name, tip in ((self.prev_btn, "Previous page", "Previous page (Page Up)"),
                                  (self.next_btn, "Next page", "Next page (Page Down)"),
                                  (self.out_btn, "Zoom out", "Zoom out (Ctrl + mouse wheel)"),
                                  (self.in_btn, "Zoom in", "Zoom in (Ctrl + mouse wheel)")):
            button.setAccessibleName(name)
            button.setToolTip(tip)
        self.open_btn.setToolTip("Open a PDF or picture (Ctrl+O)")
        for w in (self.turn_btn, self.whole_btn, self.out_btn, self.in_btn):
            bar.addWidget(w)
        self.box_tip = QLabel("Drag a box over the part you want. No box = the whole page.")
        self.box_tip.setObjectName("quiet")
        left = QVBoxLayout()
        left.addLayout(bar)
        left.addLayout(pages)
        left.addWidget(self.stack, 1)
        left.addWidget(self.box_tip)

        # right: the text
        title = QLabel("Text")
        title.setObjectName("heading")
        self.text = TextBox()
        self.text.setAcceptDrops(False)  # a file dropped here opens it instead of pasting its name
        self.text.setPlaceholderText("The text will appear here.")
        self.text.setFont(QFont("Segoe UI", 12))
        self.text.setTabStopDistance(110)  # table columns stay apart on screen
        self.layout_box = QComboBox()
        self.layout_box.addItems(["Table", "Columns"])
        self.layout_box.currentIndexChanged.connect(self.switch_layout)
        self.marks_box = QCheckBox("Show marks")
        self.marks_box.setChecked(True)
        self.marks_box.toggled.connect(lambda on: self.show_marks())
        self.legend = QLabel("Highlighted: numbers and units. Wavy: read two ways. "
                             "Unmarked words can be wrong too.")
        self.legend.setWordWrap(True)
        self.recent_lbl = QLabel("Recent")
        self.recent_box = QComboBox()
        self.recent_box.setAccessibleName("Recent results")
        self.recent_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.recent_box.setMinimumContentsLength(20)
        self.recent_box.activated.connect(self.pick_recent)
        self.clear_btn = self._button("Clear", self.clear_recent)
        self.clear_btn.setToolTip("Forget the recent results")
        self.copy_all_tip = "Copies the selected text, or all of it. Ctrl+Shift+C copies all."
        self.copy_btn = QPushButton("Copy text")
        self.copy_btn.setMinimumHeight(44)
        self.copy_btn.setObjectName("gold")
        self.copy_btn.clicked.connect(self.copy_text)
        self.copy_btn.setToolTip(self.copy_all_tip)
        self.status = QLabel()
        self.status.setWordWrap(True)
        right = QVBoxLayout()
        top = QHBoxLayout()
        top.addWidget(title)
        top.addStretch()
        top.addWidget(self.layout_box)
        top.addWidget(self.marks_box)
        right.addLayout(top)
        self.text.setMinimumHeight(120)
        right.addWidget(self.text, 1)
        right.addWidget(self.legend)
        recent = QHBoxLayout()
        recent.addWidget(self.recent_lbl)
        recent.addWidget(self.recent_box, 1)
        recent.addWidget(self.clear_btn)
        right.addLayout(recent)
        right.addWidget(self.copy_btn)
        right.addWidget(self.status)

        split = QSplitter()
        for lay in (left, right):
            w = QWidget()
            w.setLayout(lay)
            split.addWidget(w)
        split.setSizes([700, 500])
        self.main_screen = split
        self.screens = QStackedWidget()
        self.screens.addWidget(self.main_screen)
        self.settings_screen = self._settings_page()
        self.screens.addWidget(self.settings_screen)
        whole = QWidget()
        rows = QVBoxLayout(whole)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        rows.addWidget(self._top_bar())
        rows.addWidget(self.screens, 1)
        self.setCentralWidget(whole)
        self.footer = QLabel(f" {BRAND} ")
        self.statusBar().addPermanentWidget(self.footer)

        self.thread = QThread(self)
        self.reader = Reader()
        self.reader.moveToThread(self.thread)
        self.want_read.connect(self.reader.run)
        self.reader.done.connect(self.on_read)
        self.reader.doubted.connect(self.on_doubted)
        self.reader.failed.connect(self.on_failed)
        self.reader.turned.connect(self.on_turned)
        self.reader.either.connect(self.on_either)
        self.reader.found.connect(self.on_found)
        self.thread.start()

        self.shortcuts = []
        for keys, slot in (("Ctrl+O", self.open_file), ("Ctrl+Shift+C", self.copy_all),
                           ("PgUp", lambda: self.go_page(-1)), ("PgDown", lambda: self.go_page(1))):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(slot)
            self.shortcuts.append(shortcut)
        escape = QShortcut(QKeySequence("Esc"), self)
        escape.activated.connect(self.show_main)
        QApplication.instance().installEventFilter(self)  # Ctrl+V anywhere in the window
        QGuiApplication.styleHints().colorSchemeChanged.connect(self.on_windows_theme)
        self._colour = "#333"
        self.apply_theme()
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
        self.act_snips = QAction("Stop Windows &saving snips...", self)
        self.act_snips.triggered.connect(lambda: self._tell(SNIP_STEPS))
        help_menu.addAction(self.act_snips)
        about = QAction("&About BASA", self)
        about.triggered.connect(self.show_about)
        help_menu.addAction(about)

    def _top_bar(self):
        """Navy bar: logo, name, and the three things she does from anywhere."""
        self.top_bar = QWidget()
        self.top_bar.setObjectName("topbar")
        self.top_bar.setAttribute(Qt.WA_StyledBackground)
        row = QHBoxLayout(self.top_bar)
        row.setContentsMargins(12, 8, 12, 8)
        logo = QLabel()
        pix = QPixmap(os.path.join(ocr.resource_dir(), "logo.png"))
        if not pix.isNull():
            ratio = self.devicePixelRatioF()
            pix = pix.scaledToHeight(round(30 * ratio), Qt.SmoothTransformation)
            pix.setDevicePixelRatio(ratio)
            logo.setPixmap(pix)
        name = QLabel(BRAND)
        name.setObjectName("brand")
        self.settings_btn = self._button("Settings", self.show_settings)
        row.addWidget(logo)
        row.addWidget(name)
        row.addStretch()
        for w in (self.open_btn, self.paste_btn, self.settings_btn):
            row.addWidget(w)
        return self.top_bar

    def _settings_page(self):
        def card(title, *widgets):
            frame = QFrame()
            frame.setObjectName("card")
            column = QVBoxLayout(frame)
            column.setContentsMargins(16, 12, 16, 12)
            heading = QLabel(title)
            heading.setStyleSheet("font-weight: 700; font-size: 12pt;")
            column.addWidget(heading)
            for w in widgets:
                column.addWidget(w, 0, Qt.AlignLeft) if not isinstance(w, QLabel) else column.addWidget(w)
            return frame

        self.back_btn = self._button("Back to the text", self.show_main)
        self.theme_box = QComboBox()
        for words, mode in look.THEMES:
            self.theme_box.addItem(words, mode)
        self.theme_box.setCurrentIndex(max(0, self.theme_box.findData(self._settings.value("theme", "system"))))
        self.theme_box.currentIndexChanged.connect(self.set_theme)
        self.theme_box.setAccessibleName("Colours")
        self.update_check = QCheckBox("Check for a new version when BASA starts")
        self.update_check.setChecked(self.act_auto_update.isChecked())
        self.update_check.toggled.connect(self.act_auto_update.setChecked)
        self.act_auto_update.toggled.connect(self.update_check.setChecked)
        online = QLabel("This is the only time BASA goes online. Your pictures and text are never sent.")
        snips = QLabel(SNIP_STEPS)
        for label in (online, snips):
            label.setWordWrap(True)
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(24, 18, 24, 18)
        column.setSpacing(12)
        column.addWidget(self.back_btn, 0, Qt.AlignLeft)
        column.addWidget(card("Colours", self.theme_box))
        column.addWidget(card("New versions", self.update_check, online))
        column.addWidget(card("Snips saved on this computer", snips))
        column.addWidget(card("About", self._button("About BASA", self.show_about)))
        column.addStretch()
        area = QScrollArea()  # a small window can still reach everything
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setWidget(page)
        return area

    def show_settings(self):
        self.screens.setCurrentWidget(self.settings_screen)
        self.back_btn.setFocus()

    def show_main(self):
        self.screens.setCurrentWidget(self.main_screen)

    def set_theme(self, *_):
        self._settings.setValue("theme", self.theme_box.currentData())
        self.apply_theme()

    def on_windows_theme(self, *_):
        if self.theme_box.currentData() == "system":
            self.apply_theme()

    def apply_theme(self):
        self._theme = look.apply(self.theme_box.currentData())
        self.say(self.status.text(), self._colour)

    def about_text(self):
        return (f"<h3>{BRAND}</h3><p>{TAGLINE}<br>Version {VERSION}</p>"
                "<p>Turns pictures and PDFs into text on this computer, in English and Spanish.</p>"
                "<p>Free software under the AGPL-3.0 licence. The source is in the program's folder, "
                "under \"source\".</p>")

    def show_about(self):
        box = QMessageBox(self)
        box.setWindowTitle(f"About {APP_NAME}")
        box.setText(self.about_text())
        dark = self._theme is look.DARK
        pix = QPixmap(os.path.join(ocr.resource_dir(), "wordmark-white.png" if dark else "wordmark.png"))
        if not pix.isNull():
            box.setIconPixmap(pix.scaledToWidth(150, Qt.SmoothTransformation))
        box.exec()

    def _button(self, text, slot, width=None):
        b = QPushButton(text)
        b.clicked.connect(slot)
        if width:
            b.setFixedWidth(width)
        return b

    def say(self, text, colour="#333"):
        self._colour = colour  # kept, so a change of theme can recolour what is showing
        key = {RED: "red", GREEN: "green", AMBER: "amber"}.get(colour, "text")
        theme = getattr(self, "_theme", look.LIGHT)
        self.status.setStyleSheet(f"color: {theme[key]};")
        self.status.setText(text if text.startswith(self.note) else self.note + text)

    def update_controls(self):
        has = self.doc is not None
        many = has and self.doc.page_count > 1
        for w in (self.prev_btn, self.page_lbl, self.page_box, self.pages_lbl, self.next_btn, self.all_btn):
            w.setVisible(many)
        self.cancel_btn.setVisible(self.all is not None)
        self.all_btn.setEnabled(self.all is None)
        if many:
            self.page_box.blockSignals(True)
            self.page_box.setRange(1, self.doc.page_count)
            self.page_box.setValue(self.page_no + 1)
            self.page_box.blockSignals(False)
            self.pages_lbl.setText(f"of {self.doc.page_count}")
            self.prev_btn.setEnabled(self.page_no > 0)
            self.next_btn.setEnabled(self.page_no < self.doc.page_count - 1)
        for w in (self.turn_btn, self.whole_btn, self.out_btn, self.in_btn, self.box_tip):
            w.setVisible(has)
        self.copy_btn.setEnabled(bool(self.text.toPlainText().strip()))
        self.stack.setCurrentIndex(1 if has else 0)
        for w in (self.recent_lbl, self.recent_box, self.clear_btn):
            w.setVisible(bool(self.results))
        for w in (self.marks_box, self.legend):
            w.setVisible(self.how == "ocr" and bool(self.text.toPlainText().strip()))
        self.layout_box.setVisible(self.either is not None)
        # a table stays one line per row on screen too
        wrap = QPlainTextEdit.NoWrap if "\t" in self.text.toPlainText() else QPlainTextEdit.WidgetWidth
        self.text.setLineWrapMode(wrap)

    # ---- getting a picture or PDF in

    def open_file(self):
        pattern = " ".join(f"*.{t}" for t in FILE_TYPES)
        path, _ = QFileDialog.getOpenFileName(self, "Open a PDF or picture", "", f"PDFs and pictures ({pattern})")
        if path:
            self.load_file(path)

    def load_file(self, path):
        self.show_main()
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        if ext not in FILE_TYPES:
            self.say(f"BASA can't open .{ext} files. It opens PDFs and pictures (PNG, JPG, TIFF, BMP, GIF).", RED)
            return
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as e:
            self.say(f"Couldn't open the file: {e.strerror}.", RED)
            return
        self.load(data, ext, os.path.basename(path))

    def paste(self):
        self.show_main()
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
            self._open_files(files)
            return True
        self.say("There is no picture to paste. Press Windows key + Shift + S to snip part of the screen, "
                 "or copy a picture, then press Ctrl+V here.", RED)
        return False

    def load(self, data, filetype, name):
        self.show_main()
        try:
            doc, is_picture = ocr.open_source(data, filetype)
            if doc.needs_pass:
                password = self._ask_password(name)
                if password is None:
                    self.say(f"\"{name}\" needs a password. It was not opened.", RED)
                    return
                if not doc.authenticate(password):
                    self.say(f"Wrong password for \"{name}\". It was not opened.", RED)
                    return
                # an unlocked copy, in memory only, so the password is not needed or kept after this
                data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE)
                doc = ocr.open_source(data, filetype)[0]
            if doc.page_count == 0:
                raise ValueError("no pages")
        except Exception:
            self.say(f"Couldn't read \"{name}\". It may be damaged, or not really a PDF or picture.", RED)
            return
        self._save()  # keep her corrections with the document they belong to
        self.current, self.note, self._read_text = None, "", ""
        self.text.clear()
        self.data, self.filetype, self.doc, self.is_picture = data, filetype, doc, is_picture
        self.doc_no, self.name, self.pages = self.doc_no + 1, name, {}
        self.page_no, self.zoom, self.turns = 0, 1.0, {}
        self.setWindowTitle(f"{name} - {BRAND}")
        self.update_controls()
        self.show_page()
        self.read(None)

    def _ask_password(self, name):
        """The password typed, or None on Cancel. Never stored."""
        text, ok = QInputDialog.getText(self, APP_NAME, f"\"{name}\" is locked. Type its password:", QLineEdit.Password)
        return text if ok else None

    def _open_files(self, files):
        self.load_file(files[0])
        if len(files) > 1:
            self.note = f"Opened the first of {len(files)} files. "
            self.say(self.status.text())

    def go_page(self, step):
        if self.doc is None:
            return
        page_no = max(0, min(self.doc.page_count - 1, self.page_no + step))
        if page_no == self.page_no:
            return
        self._save()  # before the page changes under the text
        self.current, self.note, self._read_text = None, "", ""
        self.text.clear()
        self.page_no = page_no
        self.update_controls()
        self.show_page()
        self.read(None, PAGE_WAIT)

    # ---- showing it

    def set_zoom(self, zoom):
        self.zoom = max(0.25, min(6.0, zoom))
        self.show_page()

    def turn_page(self):
        self.turns[self.page_no] = (self.turns.get(self.page_no, 0) + 90) % 360
        self.show_page()
        self.read(None)

    def show_page(self):
        if self.doc is None:
            return
        page = self.doc[self.page_no]
        own = page.rotation
        page.set_rotation((own + self.turns.get(self.page_no, 0)) % 360)
        fit = max(100, self.scroll.viewport().width() - 24) / page.rect.width
        if self.is_picture:
            fit = min(fit, 1.5)  # a small snip is not blown up until it blurs
        scale = fit * self.zoom
        dpr = self.devicePixelRatioF()
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale * dpr, scale * dpr), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        qpix = QPixmap.fromImage(img)
        qpix.setDevicePixelRatio(dpr)
        page.set_rotation(own)
        self.view.set_page(qpix, scale)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.show_page()

    def showEvent(self, e):
        super().showEvent(e)
        self.show_page()

    # ---- reading

    def read(self, clip, wait=0, fresh=False):
        """Read the page shown, or a box on it. wait: ms before starting, while she may still be flipping pages.
        fresh: read the page again even if it was read before."""
        if self.doc is None:
            return
        if clip is None:
            self.view.clear_box()
        self._save()
        self._stop_reading()
        if clip is None and not fresh:
            cached = self.pages.get((self.page_no, self.turns.get(self.page_no, 0)))
            if cached and cached["done"]:
                self._remember(cached)
                self._show(cached)
                self._say_how(cached["how"], cached["text"])
                return
        self._blank()
        self.say("Reading..." if clip is None else "Reading the box...")
        self._ask(self.page_no, clip, wait)

    def _stop_reading(self):
        """Whatever is being read now no longer counts."""
        self._later.stop()
        self.job += 1
        self.reader.latest = self.job
        self.reading, self.all = False, None

    def _blank(self):
        self.current = None
        self.how, self._doubts, self._read_text, self.either = "", [], "", None
        self.text.clear()
        self.text.setPlaceholderText("Reading...")
        self.update_controls()

    def _ask(self, page_no, clip, wait=0):
        self.reading, self.reading_page, self.reading_clip, self._words = True, page_no, clip, []
        if wait:
            self._later.start(wait)
        else:
            self._send()

    def _send(self):
        self.want_read.emit(self.job, self.data, self.filetype, self.reading_page, self.reading_clip,
                            self.turns.get(self.reading_page))

    def on_found(self, job, words):
        if job == self.job:
            self._words = words

    def _entry(self, **values):
        entry = dict(doc=self.doc_no, name=self.name or "Typed text", page=self.page_no, box=False, all=False,
                     many=self.doc is not None and self.doc.page_count > 1, turn=self.turns.get(self.page_no, 0),
                     stamp=datetime.now().strftime("%I:%M:%S %p").lstrip("0"), text="", how="", doubts=[],
                     scroll=0, either=None, words=[], edited=False, done=False)
        entry.update(values)
        return entry

    def _page_entry(self, text, how, clip):
        """The result for the page just read. A page read again keeps its place, unless she had corrected it."""
        turn = self.turns.get(self.reading_page, 0)
        old = self.pages.get((self.reading_page, turn)) if clip is None else None
        entry = old if old and not old["edited"] else self._entry()
        entry.update(page=self.reading_page, turn=turn, box=clip is not None, text=text, how=how, words=self._words)
        if clip is None:
            self.pages[(self.reading_page, turn)] = entry
        return entry

    def on_read(self, job, text, how):
        if job != self.job:  # an older request finished after a newer one started
            return
        self._save()  # she may have typed while it was reading
        if self.all is not None:
            self.all["read"] = (text, how)  # taken in when its doubtful words arrive
            return
        entry = self._page_entry(text, how, self.reading_clip)
        if text.strip():
            self._remember(entry)
        self._show(entry)
        self._say_how(how, text)

    def _say_how(self, how, text):
        if not text.strip():
            self.say("No text found here. Try a bigger box, or a clearer picture.", RED)
        elif how == "partial":
            self.say("This page also has a picture that was not read. Drag a box around it.", AMBER)
        elif how == "text":
            self.say("Copied from the PDF's own text.")
        else:
            self._say_check()

    def on_turned(self, job, degrees):
        if job == self.job:
            self.turns[self.reading_page] = degrees
            if self.reading_page == self.page_no:
                self.show_page()

    def on_either(self, job, layout, other):
        if job != self.job:
            return
        if self.all is not None:
            self.all["either"] = [layout, other, []]  # kept with that page, for when she flips to it
            return
        self.either = [layout, other, []]
        if self.current:
            self.current["either"] = self.either
        self._set_layout_box()
        self.update_controls()

    def _set_layout_box(self):
        self.layout_box.blockSignals(True)
        self.layout_box.setCurrentIndex(0 if self.either and self.either[0] == "table" else 1)
        self.layout_box.blockSignals(False)

    def switch_layout(self, index):
        if self.either is None:
            return
        layout, other, other_doubts = self.either
        self._save()
        here = self.text.verticalScrollBar().value()
        edited = self.current is not None and self.current["edited"]
        shown = self._read_text if not edited else self.current["text"]
        doubts = [(c.selectionStart(), c.selectionEnd()) for c in self._doubts]
        self.either = ["table" if index == 0 else "columns", shown, doubts]
        if edited:  # her corrected version stays in the recent list as it is
            self.current = self._entry(words=self.current["words"], how=self.how, done=True)
            self._remember(self.current)
        self.text.setPlainText(other)
        self._read_text = self.text.toPlainText()
        self._doubts = [self._cursor(a, b) for a, b in other_doubts]
        if self.current:
            self.current.update(text=other, doubts=other_doubts, either=self.either)
        self.update_controls()
        self.show_marks()
        self.text.verticalScrollBar().setValue(here)

    def on_doubted(self, job, spans):
        if job != self.job:
            return
        spans, other = spans
        if self.all is not None:
            entry = self._page_entry(*self.all.pop("read"), None)
            either = self.all.pop("either", None)
            if not entry["edited"]:
                if either:
                    either[2] = other
                entry.update(doubts=spans, either=either, done=True)
            self._take(entry)
            self._next_page()
            return
        self.reading = False
        if self.current:
            self.current["done"] = True
        if self.either:
            self.either[2] = other
        if self.text.toPlainText() == self._read_text:  # never over an edit she has started
            self._doubts = [self._cursor(a, b) for a, b in spans]
            if self.current:
                self.current["doubts"] = spans
            self.show_marks()

    def on_failed(self, job, message):
        if job != self.job:
            return
        if self.all is not None:
            self._finish_all()
        self.reading = False
        self.text.setPlaceholderText("The text will appear here.")
        self.update_controls()
        self.say(f"Couldn't read it: {message}", RED)

    # ---- all pages, one at a time, so it can show progress and be stopped

    def read_all(self):
        if self.doc is None:
            return
        self._save()
        self._stop_reading()
        self.view.clear_box()
        self.note = ""
        self.all = dict(page=0, text="", doubts=[], words=[], hows=set(), empty=[])
        self._blank()
        self._next_page()

    def _next_page(self):
        while self.all["page"] < self.doc.page_count:
            page_no = self.all["page"]
            cached = self.pages.get((page_no, self.turns.get(page_no, 0)))
            if not (cached and cached["done"]):
                self.say(f"Reading page {page_no + 1} of {self.doc.page_count}...")
                self._ask(page_no, None)
                return
            self._take(cached)
        self._finish_all()

    def _take(self, entry):
        """Add one page to the text of all pages."""
        a = self.all
        a["page"] += 1
        a["hows"].add(entry["how"])
        a["words"] += entry["words"]
        if not entry["text"].strip():
            a["empty"].append(str(a["page"]))
            return
        start = len(a["text"]) + 2 if a["text"] else 0
        a["text"] += ("\n\n" if a["text"] else "") + entry["text"]
        a["doubts"] += [(start + x, start + y) for x, y in entry["doubts"]]

    def cancel_all(self):
        if self.all is not None:
            self._finish_all()

    def _finish_all(self):
        a, total = self.all, self.doc.page_count
        self._stop_reading()
        how = next((h for h in ("ocr", "partial", "text") if h in a["hows"]), "")
        entry = self._entry(text=a["text"], how=how, doubts=a["doubts"], words=a["words"], all=True, done=True)
        if a["text"]:
            self._remember(entry)
        self._show(entry)
        said = f"Read all {total} pages." if a["page"] == total else f"Stopped after {a['page']} of {total} pages."
        colour = "#333" if a["page"] == total else AMBER
        if a["empty"]:
            said, colour = f"{said} No text found on page {', '.join(a['empty'])}.", AMBER
        if "partial" in a["hows"]:
            said, colour = f"{said} A picture on a typed page was not read.", AMBER
        if how == "ocr":
            said, colour = f"{said} Check the numbers against the pictures.", AMBER
        self.say(said, colour)

    # ---- the last results, in memory only

    def _show(self, entry):
        self.current = entry
        self.text.setPlaceholderText("The text will appear here.")
        self.text.setPlainText(entry["text"])
        self.how, self.either = entry["how"], entry["either"]
        self._read_text = None if entry["edited"] else self.text.toPlainText()  # None: still counts as edited
        self._doubts = [self._cursor(a, b) for a, b in entry["doubts"]]
        self._set_layout_box()
        self._refresh_recent()
        self.update_controls()
        self.show_marks()
        self.text.verticalScrollBar().setValue(entry["scroll"])

    def _remember(self, entry):
        if not any(e is entry for e in self.results):
            self.results.insert(0, entry)
            del self.results[RECENT:]
        self._refresh_recent()

    def _label(self, entry):
        where = ", all pages" if entry["all"] else f", page {entry['page'] + 1}" if entry["many"] else ""
        start = " ".join(entry["text"].split())[:30]
        return f"{entry['stamp']} - {entry['name']}{where}{' (box)' if entry['box'] else ''} - {start}"

    def _refresh_recent(self):
        self.recent_box.blockSignals(True)
        self.recent_box.clear()
        self.recent_box.addItems([self._label(e) for e in self.results])
        self.recent_box.setCurrentIndex(next((i for i, e in enumerate(self.results) if e is self.current), -1))
        self.recent_box.blockSignals(False)

    def _save(self):
        """Put what she typed, and where she had scrolled to, with the result it belongs to."""
        text = self.text.toPlainText()
        scroll = self.text.verticalScrollBar().value()
        if not text.strip() or text == self._read_text:
            if self.current:
                self.current["scroll"] = scroll
            return
        if self.current is None:  # typed while a page was still being read
            self.current = self._entry(how=self.how, done=True)
            self._remember(self.current)
        doubts = [(c.selectionStart(), c.selectionEnd()) for c in self._doubts if c.hasSelection()]
        self.current.update(text=text, doubts=doubts, scroll=scroll, edited=True, either=None)
        self._remember(self.current)

    def pick_recent(self, index):
        self._save()
        entry = self.results[index]
        self._stop_reading()
        self.note = ""
        same = entry["doc"] == self.doc_no
        if same and not entry["all"]:
            self._go_to(entry["page"], entry["turn"])
        self._show(entry)
        if same:
            self._say_how(entry["how"], entry["text"])
        else:
            self.say(f"From {entry['name']}, {entry['stamp']}. It does not match the picture shown.", AMBER)

    def clear_recent(self):
        self.results, self.pages, self.current = [], {}, None
        self._read_text = self.text.toPlainText()  # what is on screen is not put back in the list
        self._refresh_recent()
        self.update_controls()

    # ---- where a word is in the picture

    def _go_to(self, page_no, turn):
        if (page_no, turn) != (self.page_no, self.turns.get(self.page_no, 0)):
            self.page_no = page_no
            self.turns[page_no] = turn
            self.update_controls()
            self.show_page()

    def word_clicked(self, pos):
        self.view.word_box = None
        self.view.update()
        entry = self.current
        if not entry or entry["doc"] != self.doc_no:
            return
        word = word_at(self.text.toPlainText(), pos, entry["words"])
        if word is None:
            return
        page_no, _, x0, y0, x1, y1 = word
        kept = self.pages.get((page_no, self.turns.get(page_no, 0)))
        self._go_to(page_no, self.turns.get(page_no, 0) if entry["all"] or kept is None else entry["turn"])
        s = self.view._scale
        box = QRectF(x0 * s, y0 * s, (x1 - x0) * s, (y1 - y0) * s).adjusted(-3, -2, 3, 2)
        self.view.word_box = box
        self.view.update()
        self.scroll.ensureVisible(int(box.center().x()), int(box.center().y()), 80, 80)

    def _say_check(self):
        n = len(marks.number_spans(self.text.toPlainText()))
        what = f"{n} number{'s' if n != 1 else ''} to check" if n else "Check the text"
        self.say(f"{what} against the picture.", AMBER)

    # ---- marks: drawn over the text, never part of it

    def _cursor(self, start, end):
        cursor = QTextCursor(self.text.document())
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.KeepAnchor)
        return cursor

    def _mark(self, cursor, line, colour, fill=None):
        mark = QTextEdit.ExtraSelection()
        mark.cursor = cursor
        style = QTextCharFormat()
        if fill:
            style.setBackground(fill)
        style.setUnderlineStyle(line)
        style.setUnderlineColor(colour)
        mark.format = style
        return mark

    def show_marks(self):
        shown = []
        if self.how == "ocr" and self.marks_box.isChecked():
            shown = [self._mark(self._cursor(a, b), QTextCharFormat.DotLine, MARK_LINE, MARK_FILL)
                     for a, b in marks.number_spans(self.text.toPlainText())]
            shown += [self._mark(c, QTextCharFormat.WaveUnderline, DOUBT_LINE) for c in self._doubts]
        self.text.setExtraSelections(shown)

    # ---- copying

    def copy_text(self):
        """The selected text, or all of it."""
        cursor = self.text.textCursor()
        if cursor.hasSelection():
            self._copy(cursor.selectedText().replace("\u2029", "\n"), "Copied the selected text.")
        else:
            self.copy_all()

    def copy_all(self):
        self._copy(self.text.toPlainText(), "Copied.")

    def _copy(self, text, said):
        if text.strip():
            QGuiApplication.clipboard().setMimeData(private_copy(text))
            self.say(f"{said} Paste it with Ctrl+V wherever you need it.", GREEN)

    # ---- keyboard, mouse wheel, drag and drop

    def eventFilter(self, obj, e):
        if e.type() == QEvent.KeyPress and e.matches(QKeySequence.Paste) and self.isActiveWindow():
            md = QGuiApplication.clipboard().mimeData()
            if md.hasImage() or md.hasUrls() or not self.text.hasFocus():
                self.paste()
                return True  # plain text pasted into the text box is left to the text box
        box = getattr(self, "text", None)
        if box is not None and obj is box.viewport() and e.type() == QEvent.MouseButtonRelease:
            if e.button() == Qt.LeftButton and not box.textCursor().hasSelection():
                self.word_clicked(box.cursorForPosition(e.position().toPoint()).position())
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
            self._open_files(files)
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
        self._settings.setValue("window", self.saveGeometry())  # the size and place, nothing else
        self._settings.sync()
        self._later.stop()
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
        text, how = ocr.read(doc[0], None, ocr.ocr_dpi(doc[0], is_pic), use_text_layer=False, smooth=True)
        ok = "Patient" in text and "paciente" in text
        result = f"{'PASS' if ok else 'FAIL'}\n{how}\n{text}\n"
    except Exception as e:
        ok, result = False, f"FAIL\n{e!r}\n"
    with open(out, "w", encoding="utf-8") as f:
        f.write(result)
    return 0 if ok else 1


def light(app):
    look.apply("light", app)


def main(argv=None):
    argv = sys.argv if argv is None else argv
    if "--selftest" in argv:
        return selftest()
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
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
