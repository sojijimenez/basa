# PyInstaller spec: a one-folder build of BASA (dist\BASA\BASA.exe, no console window).
# Run from the project root:  .venv\Scripts\python -m PyInstaller --noconfirm --clean installer\basa.spec
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
TESS = os.path.join(ROOT, "resources", "tessdata")

a = Analysis(
    [os.path.join(ROOT, "main.py")],
    pathex=[ROOT],
    datas=[
        (os.path.join(ROOT, "resources", "app.ico"), "resources"),
        (os.path.join(ROOT, "resources", "logo.png"), "resources"),
        (os.path.join(ROOT, "resources", "wordmark.png"), "resources"),
        (os.path.join(ROOT, "resources", "wordmark-white.png"), "resources"),
        (os.path.join(TESS, "eng.traineddata"), os.path.join("resources", "tessdata")),
        (os.path.join(TESS, "spa.traineddata"), os.path.join("resources", "tessdata")),
    ],
    excludes=[
        "tkinter", "pytest", "PIL", "matplotlib", "scipy",
        "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf", "PySide6.QtSql",
        "PySide6.QtMultimedia", "PySide6.QtOpenGL", "PySide6.QtTest", "PySide6.QtXml", "PySide6.QtDBus",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="BASA",
    console=False,  # windowed: --selftest writes %TEMP%\BASA-selftest.txt
    icon=os.path.join(ROOT, "resources", "app.ico"),
    upx=False,
    version=os.path.join(ROOT, "installer", "version_info.txt"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="BASA", upx=False)
