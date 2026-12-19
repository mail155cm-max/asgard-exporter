"""Collect installed dependency notices and the actual FFmpeg build information."""
import importlib.metadata
import shutil
import sys
from pathlib import Path


def main():
    dest = Path(sys.argv[1])
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("Pillow", "PyInstaller"):
        dist = importlib.metadata.distribution(name)
        for item in dist.files or ():
            if "license" in str(item).lower() or "copying" in str(item).lower():
                src = Path(dist.locate_file(item))
                if src.is_file():
                    shutil.copyfile(src, dest / (name + "_" + src.name))
    license_file = Path(sys.base_prefix) / "LICENSE.txt"
    if license_file.is_file():
        shutil.copyfile(license_file, dest / "Python_LICENSE.txt")


if __name__ == "__main__":
    main()
