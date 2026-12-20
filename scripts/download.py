"""Download the public benchmark datasets into data/raw and verify their SHA-256 checksums.

    python scripts/download.py            # download what is missing, then verify
    python scripts/download.py --verify   # verify only

NASA's own download (data.nasa.gov / PHM S3 bucket) returned "Access Denied" when this project was built, so
C-MAPSS FD001 is fetched from a public GitHub mirror and checked byte-for-byte against the checksums below
(recorded in data/README.md). AI4I 2020 comes from the UCI Machine Learning Repository (CC BY 4.0).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
CMAPSS_MIRROR = "https://raw.githubusercontent.com/edwardzjl/CMAPSSData/master"
AI4I_URL = "https://archive.ics.uci.edu/static/public/601/ai4i+2020+predictive+maintenance+dataset.zip"

FILES = {
    "cmapss/train_FD001.txt": ("963b5e22825b34d8b21c69e1aeb4af3e647050eb672ee8834ba4b5d91d2de0f8", f"{CMAPSS_MIRROR}/train_FD001.txt"),
    "cmapss/test_FD001.txt": ("3cda7109ce17bafb5443f2ac926cfcf88154b941b8c4cf95eb55d1ddd6f52851", f"{CMAPSS_MIRROR}/test_FD001.txt"),
    "cmapss/RUL_FD001.txt": ("a19c8ec94931949d0485bdc35118206e9c81c4547b422efb9cf86f4ceddbceca", f"{CMAPSS_MIRROR}/RUL_FD001.txt"),
    "cmapss/readme.txt": ("4f5270554b775c67e73aff383c5436fd329d6e4cc3d3a116913276fae511269b", f"{CMAPSS_MIRROR}/readme.txt"),
    "ai4i/ai4i2020.csv": ("dc6630cd9b1f0f853922fad78a1b6436570d3f1ec863f1dd5c4340ac56bc8a8e", AI4I_URL),
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "predictai-dataset-download"})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 (fixed https URLs above)
        return resp.read()


def download_missing() -> None:
    for rel, (_, url) in FILES.items():
        target = RAW / rel
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        print(f"downloading {rel}")
        payload = fetch(url)
        if url.endswith(".zip"):
            (target.parent / "ai4i2020.zip").write_bytes(payload)
            with zipfile.ZipFile(io.BytesIO(payload)) as zf:
                name = next(n for n in zf.namelist() if n.endswith("ai4i2020.csv"))
                target.write_bytes(zf.read(name))
        else:
            target.write_bytes(payload)


def verify() -> bool:
    ok = True
    for rel, (expected, _) in FILES.items():
        path = RAW / rel
        if not path.exists():
            print(f"MISSING  {rel}")
            ok = False
        elif (actual := sha256(path)) != expected:
            print(f"MISMATCH {rel}: {actual}")
            ok = False
        else:
            print(f"ok       {rel}")
    return ok


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--verify", action="store_true", help="only verify checksums")
    args = parser.parse_args()
    if not args.verify:
        download_missing()
    sys.exit(0 if verify() else 1)
