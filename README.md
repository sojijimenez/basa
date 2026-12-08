# BASA

**Bilingual Assistant for Scanned Attachments.** A small Windows program that turns a picture or PDF into text you
can copy. English and Spanish. It works offline: nothing you open or paste leaves your computer.

Download: <https://github.com/sojijimenez/basa/releases/latest>

**Update notice.** A few seconds after it starts, BASA asks GitHub for the newest version number (nothing else is
sent) and tells you if a newer one is out. Switch it off under **Help**, **Check for updates when BASA starts**.

## How to use it

1. Press **Windows key + Shift + S** and drag a box over the part of the screen you want.
2. Click into BASA and press **Ctrl+V**. The text appears on the right.
3. Click **Copy text**, then paste it wherever you need it.

You can also drag a PDF or picture onto BASA, or click **Open file...**. On a PDF or a large picture, drag a box over
the part you want; with no box, BASA reads the whole page.

Always check names, numbers and doses against the original. BASA reads printed and typed text well; it does not read
handwriting reliably.

## Install

Download `BASA-Setup-x.y.z.exe` from the Releases page and run it. Windows may warn that the program is not
code-signed: click **More info**, then **Run anyway**. No administrator rights are needed.

## Build (developer)

    py -3.13 -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt
    .venv\Scripts\python -m pytest -q
    installer\build.cmd

Text reading: Tesseract inside PyMuPDF, with the English and Spanish data from tesseract-ocr/tessdata
(`tools\get_tessdata.py`). License: AGPL-3.0 (because of PyMuPDF).

## Not done yet

- Handwriting (doctors' notes): offline readers are weak at it; a cloud reader needs her employer's approval for
  patient data.
