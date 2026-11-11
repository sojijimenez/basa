"""Download the English and Spanish Tesseract data (Apache 2.0) into resources/tessdata/ if missing."""
import os
import sys
import urllib.request

BASE = "https://github.com/tesseract-ocr/tessdata/raw/main/"
DEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources", "tessdata")


def main():
    os.makedirs(DEST, exist_ok=True)
    for name in ("eng.traineddata", "spa.traineddata"):
        path = os.path.join(DEST, name)
        if not os.path.exists(path) or os.path.getsize(path) < 1_000_000:
            tmp = path + ".tmp"
            urllib.request.urlretrieve(BASE + name, tmp)
            if os.path.getsize(tmp) < 1_000_000:  # an error page, not the data
                os.remove(tmp)
                sys.exit(f"Download of {name} failed: file is too small. Check the internet connection and try again.")
            os.replace(tmp, path)
        print(f"{path}: {os.path.getsize(path):,} bytes")


if __name__ == "__main__":
    main()
