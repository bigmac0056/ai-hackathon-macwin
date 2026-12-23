"""Install the pinned MacWin v5 GGUF without overwriting other weights."""
import argparse
import hashlib
import shutil
import tempfile
import urllib.request
from pathlib import Path

URL = "https://github.com/bigmac0056/ai-hackathon-macwin/releases/download/v5.0/model.gguf"
SHA = "ad9f76d255d91d318c7138282e0260ff25cd9497702b88ba5d7e2f1c56598c4e"
TARGET = Path(__file__).resolve().parents[1] / "models/model.gguf"


def verify(path):
    digest = hashlib.sha256()
    with path.open("rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != SHA:
        raise SystemExit(f"SHA-256 mismatch at {path}. Keep your file elsewhere before installing v5.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check the file without downloading")
    args = parser.parse_args()
    if TARGET.exists():
        verify(TARGET)
    elif args.check:
        raise SystemExit("Missing models/model.gguf. Run make model first.")
    else:
        TARGET.parent.mkdir(exist_ok=True)
        print("Downloading MacWin v5 (416 MiB)…", flush=True)
        with tempfile.TemporaryDirectory(dir=TARGET.parent) as tmp:
            path = Path(tmp) / "model.gguf"
            with urllib.request.urlopen(URL, timeout=120) as remote, path.open("wb") as dest:
                shutil.copyfileobj(remote, dest)
            verify(path)
            TARGET.hardlink_to(path)
    print(f"MacWin v5 verified · {SHA}")


if __name__ == "__main__":
    main()
