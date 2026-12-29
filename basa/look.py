"""The Soji Creates look: the colours, light and dark, as one style sheet for the whole program."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

NAVY_BAR, GOLD, GOLD_TEXT = "#002060", "#ffc000", "#1a1400"  # the same in both themes
THEMES = (("Follow Windows", "system"), ("Light", "light"), ("Dark", "dark"))
LIGHT = dict(page="#f0f4fa", card="#ffffff", raised="#e6edf8", text="#0b1530", quiet="#46597a", line="#b9c6dc",
             behind="#e6e9ec", pick="#002060", red="#C00000", green="#1B7F3B", amber="#8A5300")
DARK = dict(page="#0b1530", card="#10224f", raised="#162b60", text="#f0f4fa", quiet="#9db3d1", line="#3a5391",
            behind="#060c1d", pick="#3b63b8", red="#ff8a8a", green="#6ad894", amber="#ffc000")

SHEET = """
#topbar {{ background: {bar}; }}
#topbar QLabel {{ color: white; }}
#topbar #brand {{ font-size: 13pt; font-weight: 600; }}
#topbar QPushButton {{ background: transparent; color: white; border: 1px solid #7f93c4; }}
#topbar QPushButton:hover {{ background: #1d3f86; }}
#topbar QPushButton:focus {{ border: 2px solid {gold}; }}
QPushButton {{ background: {raised}; color: {text}; border: 1px solid {line}; border-radius: 8px; padding: 5px 10px; }}
QPushButton:hover {{ border-color: {quiet}; }}
QPushButton:focus {{ border: 2px solid {pick}; }}
QPushButton:disabled {{ color: {quiet}; }}
QPushButton#gold {{ background: {gold}; color: {gold_text}; border: 2px solid {gold}; font-size: 13pt; font-weight: 600; }}
QPushButton#gold:hover {{ background: #ffd04d; }}
QPushButton#gold:focus {{ border: 2px solid {text}; }}
QPushButton#gold:disabled {{ background: {raised}; color: {quiet}; border-color: {line}; }}
QPlainTextEdit {{ background: {card}; color: {text}; border: 1px solid {line}; border-radius: 10px; padding: 4px; }}
QPlainTextEdit:focus {{ border: 2px solid {pick}; }}
QLabel#heading {{ font-size: 15pt; font-weight: 700; }}
QLabel#quiet {{ color: {quiet}; }}
QLabel#drophint {{ border: 3px dashed {quiet}; border-radius: 14px; background: {card}; color: {text};
                  margin: 14px; padding: 20px; }}
QScrollArea#pages, QScrollArea#pages > #qt_scrollarea_viewport {{ background: {behind}; border: none; }}
QFrame#card {{ background: {card}; border-radius: 10px; }}
QCheckBox::indicator:unchecked {{ border: 1px solid {quiet}; border-radius: 3px; width: 13px; height: 13px; }}
"""


def colours(mode):
    """The theme for a saved choice: "light", "dark", or "system" to follow Windows."""
    hints = QGuiApplication.styleHints()
    # also turns the window's title bar light or dark
    hints.setColorScheme({"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}.get(mode, Qt.ColorScheme.Unknown))
    dark = mode == "dark" or (mode == "system" and hints.colorScheme() == Qt.ColorScheme.Dark)
    return DARK if dark else LIGHT


def apply(mode, app=None):
    app = app or QApplication.instance()
    theme = colours(mode)
    if app.style().name().lower() != "fusion":
        app.setStyle("Fusion")
    pal = QPalette()
    for role, key in ((QPalette.Window, "page"), (QPalette.Base, "card"), (QPalette.AlternateBase, "page"),
                      (QPalette.WindowText, "text"), (QPalette.Text, "text"), (QPalette.Button, "raised"),
                      (QPalette.ButtonText, "text"), (QPalette.PlaceholderText, "quiet"), (QPalette.Highlight, "pick"),
                      (QPalette.ToolTipBase, "card"), (QPalette.ToolTipText, "text")):
        pal.setColor(role, QColor(theme[key]))
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    sheet = SHEET.format(bar=NAVY_BAR, gold=GOLD, gold_text=GOLD_TEXT, **theme)
    if app.styleSheet() != sheet:  # restyling every widget is slow, so only on a real change
        app.setPalette(pal)
        app.setStyleSheet(sheet)
    return theme
