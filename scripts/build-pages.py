"""Prepare the public Pages artifact from approved runtime assets."""
import argparse
from pathlib import Path
import shutil


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    files = [
        root / name for name in ("index.html", "sw.js", "manifest.webmanifest")
    ]
    files.append(root / "static" / "offline.html")
    for pattern in ("static/*.js", "static/*.css", "static/icons/*.png"):
        files.extend(root.glob(pattern))
    for lang in ("ka", "en"):
        files.append(root / f"data/training/active_pack_{lang}.json")
    args.output.mkdir(parents=True, exist_ok=False)
    for source in files:
        target = args.output / source.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


if __name__ == "__main__":
    main()
