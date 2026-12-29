"""Batch 4: the family look."""
import os
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from basa import app as basa_app
from basa import look
from test_app import pdf, picture, wait, win  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def contrast(a, b):
    def lum(c):
        c = look.QColor(c)
        parts = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (c.redF(), c.greenF(), c.blueF())]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_the_top_bar_has_the_logo_the_name_open_paste_and_settings_but_no_snip(win):
    buttons = [b.text() for b in win.top_bar.findChildren(QPushButton)]
    assert [t.split()[0] for t in buttons] == ["Open", "Paste", "Settings"]
    labels = win.top_bar.findChildren(QLabel)
    assert any("BASA by sojicreates" in lbl.text() for lbl in labels)
    assert any(not lbl.pixmap().isNull() for lbl in labels)
    assert not any("snip" in t.lower() for t in buttons)


def test_the_choice_of_theme_is_remembered_and_follows_windows_at_first(win):
    assert win.theme_box.currentData() == "system"
    win.theme_box.setCurrentIndex(win.theme_box.findData("dark"))
    assert win.palette().color(QPalette.Window).name() == look.DARK["page"]
    assert win._settings.value("theme") == "dark"
    again = basa_app.MainWindow()
    assert again.theme_box.currentData() == "dark"
    again.close()
    win.theme_box.setCurrentIndex(win.theme_box.findData("light"))
    assert win.palette().color(QPalette.Window).name() == look.LIGHT["page"]


def test_status_words_and_quiet_text_can_be_read_in_both_themes():
    for theme in (look.LIGHT, look.DARK):
        for key in ("text", "quiet", "red", "green", "amber"):
            assert contrast(theme[key], theme["page"]) >= 4.5, key


def test_a_status_already_showing_is_recoloured_when_the_theme_changes(win):
    win.theme_box.setCurrentIndex(win.theme_box.findData("light"))
    win.say("Careful.", basa_app.AMBER)
    win.theme_box.setCurrentIndex(win.theme_box.findData("dark"))
    assert look.DARK["amber"] in win.status.styleSheet()
    win.theme_box.setCurrentIndex(win.theme_box.findData("light"))
    assert basa_app.AMBER in win.status.styleSheet()


def test_the_picture_is_never_darkened(win):
    win.theme_box.setCurrentIndex(win.theme_box.findData("dark"))
    picture(win, "Take 5 mg daily")
    shot = win.view.grab().toImage().convertToFormat(QImage.Format_RGB32)
    assert shot.pixelColor(2, 2).name() == "#ffffff"
    win.theme_box.setCurrentIndex(win.theme_box.findData("light"))


def test_settings_is_its_own_screen_and_going_back_keeps_the_place(win):
    win.load(pdf("\n".join(f"Line {i}" for i in range(60))), "pdf", "long.pdf")
    wait(win)
    win.resize(800, 420)
    win.show()
    QApplication.processEvents()
    win.text.verticalScrollBar().setValue(20)
    at = win.text.verticalScrollBar().value()
    win.settings_btn.click()
    assert win.screens.currentWidget() is win.settings_screen
    words = " ".join(lbl.text() for lbl in win.settings_screen.findChildren(QLabel))
    assert "Automatically save screenshots" in words
    win.back_btn.click()
    assert win.screens.currentWidget() is win.main_screen
    assert win.text.verticalScrollBar().value() == at > 0


def test_opening_something_while_on_settings_shows_it(win):
    win.settings_btn.click()
    win.load(pdf("Hello there"), "pdf", "a.pdf")
    wait(win)
    assert win.screens.currentWidget() is win.main_screen


def test_the_update_switch_on_settings_is_the_same_as_the_one_in_help(win):
    win.update_check.setChecked(False)
    assert not win.act_auto_update.isChecked()
    assert win._settings.value("check_for_updates", type=bool) is False
    win.act_auto_update.setChecked(True)
    assert win.update_check.isChecked()


def test_copy_is_the_one_gold_button(win):
    assert win.copy_btn.objectName() == "gold"
    assert "#ffc000" in QApplication.instance().styleSheet().lower()
    assert [b for b in win.findChildren(QPushButton) if b.objectName() == "gold"] == [win.copy_btn]


def test_about_says_the_name_version_and_brand(win):
    text = win.about_text()
    assert "BASA by sojicreates" in text and basa_app.VERSION in text and "AGPL" in text
    assert "helper" not in text.lower() and "Developed by" not in text


def test_the_windows_file_details_and_installer_match_the_version():
    with open(os.path.join(ROOT, "installer", "version_info.txt"), encoding="utf-8") as f:
        info = f.read()
    assert f"'FileVersion', '{basa_app.VERSION}'" in info and f"'ProductVersion', '{basa_app.VERSION}'" in info
    assert "'CompanyName', 'sojicreates'" in info
    with open(os.path.join(ROOT, "installer", "basa.spec"), encoding="utf-8") as f:
        spec = f.read()
    assert "version_info.txt" in spec and all(n in spec for n in ("logo.png", "wordmark.png", "wordmark-white.png"))
    with open(os.path.join(ROOT, "installer", "basa.iss"), encoding="utf-8") as f:
        iss = f.read()
    assert "AppPublisher=sojicreates" in iss
    for key, size in (("WizardImageFile", (164, 314)), ("WizardSmallImageFile", (55, 55))):
        name = re.search(rf"^{key}=(.+)$", iss, re.M).group(1).strip()
        img = QImage(os.path.join(ROOT, "installer", name))
        assert (img.width(), img.height()) == size, key


def test_escape_leaves_settings_and_the_keyboard_reaches_it(win):
    win.show()
    win.activateWindow()
    QApplication.processEvents()
    win.settings_btn.setFocus()
    QTest.keyClick(win.settings_btn, Qt.Key_Space)
    assert win.screens.currentWidget() is win.settings_screen
    QTest.keyClick(win.back_btn, Qt.Key_Escape)
    assert win.screens.currentWidget() is win.main_screen
