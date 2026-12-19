"""Copy exported PNGs into one folder and build numbered contact sheets."""
import argparse
import csv
import shutil
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageDraw


def default_output(source):
    return source.parent / (source.name + "_一覧_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:6])


def make_tile(path):
    with Image.open(path) as original:
        original.seek(0)
        image = original.convert("RGBA")
    image.thumbnail((72, 72), Image.Resampling.LANCZOS)
    tile = Image.new("RGBA", (72, 72), (232, 232, 232, 255))
    draw = ImageDraw.Draw(tile)
    for y in range(0, 72, 8):
        for x in range(0, 72, 8):
            if (x // 8 + y // 8) % 2:
                draw.rectangle((x, y, x + 7, y + 7), fill=(199, 199, 199, 255))
    tile.alpha_composite(image, ((72 - image.width) // 2, (72 - image.height) // 2))
    return tile.convert("RGB")


def organize(source, output=None):
    source = Path(source).resolve()
    if not source.is_dir():
        raise ValueError("入力フォルダが見つかりません。")
    output = Path(output).resolve() if output else default_output(source)
    if output == source or source in output.parents:
        raise ValueError("出力先は入力フォルダの外にしてください。")
    files = sorted((p for p in source.rglob("*") if p.is_file() and p.suffix.lower() == ".png"),
                   key=lambda p: p.relative_to(source).as_posix().casefold())
    if not files:
        raise ValueError("PNGが見つかりません。画像を含む出力フォルダを選んでください。")
    output.mkdir(parents=True, exist_ok=False)
    sheets = output / "sheets"
    sheets.mkdir()
    sheet = draw = None
    count = failed = 0
    with (output / "index.csv").open("w", encoding="utf-8-sig", newline="") as index:
        writer = csv.writer(index)
        writer.writerow(("number", "file", "source", "status"))
        for path in files:
            try:
                tile = make_tile(path)
                number = count + 1
                filename = f"{number:06d}.png"
                shutil.copyfile(path, output / filename)
                slot = count % 192
                if slot == 0:
                    sheet = Image.new("RGB", (16 * 80, 12 * 96), "white")
                    draw = ImageDraw.Draw(sheet)
                x, y = (slot % 16) * 80 + 4, (slot // 16) * 96 + 2
                sheet.paste(tile, (x, y))
                draw.text((x + 2, y + 73), f"{number:06d}", fill="black")
                count += 1
                writer.writerow((number, filename, path.relative_to(source).as_posix(), "ok"))
                if count % 192 == 0:
                    sheet.save(sheets / f"sheet_{(count - 1) // 192 + 1:03d}.png")
                    sheet = None
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                failed += 1
                writer.writerow(("", "", path.relative_to(source).as_posix(), str(exc)))
            if (count + failed) % 500 == 0:
                print(f"{count + failed}/{len(files)}", flush=True)
    if sheet is not None:
        sheet.save(sheets / f"sheet_{(count - 1) // 192 + 1:03d}.png")
    return output, count, failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?")
    parser.add_argument("--output")
    parser.add_argument("--gui", action="store_true")
    args = parser.parse_args()
    if args.gui:
        import tkinter as tk
        from tkinter import filedialog, messagebox
        root = tk.Tk()
        root.withdraw()
        source = filedialog.askdirectory(title="PNGを出力したフォルダを選択")
        if not source:
            root.destroy()
            return 0
    else:
        source = args.source
        if not source:
            parser.error("入力フォルダを指定してください。")
    try:
        output, count, failed = organize(source, args.output)
        message = f"PNG {count}枚、失敗 {failed}件\n{output}\n一覧画像は sheets フォルダにあります。"
        print(message)
        if args.gui:
            messagebox.showinfo("一覧作成完了", message)
            if sys.platform == "win32":
                import os
                os.startfile(str(output))
        return int(failed > 0)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        if args.gui:
            messagebox.showerror("一覧を作成できません", str(exc))
        return 1
    finally:
        if args.gui:
            root.destroy()


if __name__ == "__main__":
    sys.exit(main())
