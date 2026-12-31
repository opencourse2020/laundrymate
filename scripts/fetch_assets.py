"""One-off asset downloader used while preparing the repository.

The resulting files are committed to static/ so the app runs without a CDN.
Run from the project root with: python scripts/fetch_assets.py
"""

from __future__ import annotations

import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"

SOURCES = {
    "vendor/htmx.min.js": "https://cdn.jsdelivr.net/npm/htmx.org@2.0.4/dist/htmx.min.js",
    "vendor/bootstrap.min.css": "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css",
    "vendor/bootstrap.bundle.min.js": "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js",
    "vendor/bootstrap-icons.min.css": "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css",
    "vendor/fonts/bootstrap-icons.woff2": "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/fonts/bootstrap-icons.woff2",
    "vendor/fonts/bootstrap-icons.woff": "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/fonts/bootstrap-icons.woff",
}

ARTICLE_PHOTOS = {
    "chemise.jpg": 13381986,
    "pantalon.jpg": 18533669,
    "veste.jpg": 13094233,
    "robe.jpg": 8743972,
    "manteau.jpg": 8743972,
    "costume-2-pieces.jpg": 13094233,
    "drap.jpg": 31034512,
    "couverture.jpg": 6462892,
    "t-shirt.jpg": 8146450,
    "jupe.jpg": 6061727,
    "nappe.jpg": 28937080,
    "rideau.jpg": 38241320,
    "jalaba-femme.jpg": 33408992,
    "jalaba-homme.jpg": 36591030,
    "kaftan.jpg": 30457747,
    "jabadore.jpg": 35790409,
    "jacket-doudoune.jpg": 16430970,
    "foulard.jpg": 30992409,
    "labssa-2-pieces.jpg": 33203841,
    "dara3iya-homme.jpg": 19853518,
}


def download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 LaundryMate asset fetch"}
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        data = response.read()
    target.write_bytes(data)
    print(f"{target.relative_to(ROOT)} ({len(data) // 1024} KB)")


def main() -> int:
    failures = 0
    for relative, url in SOURCES.items():
        try:
            download(url, STATIC / relative)
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"FAILED {relative}: {exc}", file=sys.stderr)
    for filename, pexels_id in ARTICLE_PHOTOS.items():
        url = (
            f"https://images.pexels.com/photos/{pexels_id}/"
            f"pexels-photo-{pexels_id}.jpeg?auto=compress&cs=tinysrgb&h=650&w=940"
        )
        try:
            download(url, STATIC / "img" / "articles" / filename)
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"FAILED {filename}: {exc}", file=sys.stderr)
    source_logo = ROOT / "_source" / "laundry-main" / "public" / "images" / "IMG_2494.png"
    if source_logo.exists():
        target = STATIC / "img" / "logo.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_logo, target)
        print("img/logo.png")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

