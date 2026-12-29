"""Draws the two pictures the installer shows, from the logo files in resources/. Run from the project root."""
import os
import sys

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def picture(width, height, colour, parts):
    img = QImage(width, height, QImage.Format_RGB32)
    img.fill(QColor(colour))
    p = QPainter(img)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    for name, box in parts:
        part = QImage(os.path.join(ROOT, "resources", name))
        part = part.scaled(box.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        p.drawImage(box.x() + (box.width() - part.width()) // 2, box.y() + (box.height() - part.height()) // 2, part)
    p.end()
    return img


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    out = os.path.join(ROOT, "installer")
    picture(164, 314, "#002060", [("logo.png", QRect(34, 60, 96, 96)),
                                  ("wordmark-white.png", QRect(14, 240, 136, 50))]).save(os.path.join(out, "wizard.bmp"))
    picture(55, 55, "#ffffff", [("logo.png", QRect(3, 3, 49, 49))]).save(os.path.join(out, "wizard-small.bmp"))
