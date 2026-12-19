"""Export named inventory/equipment icons from Icon.dat and ItemDB.txt locally.

Layer selection and RGB modulation follow the supplied YpfViewer reference.
This is a reconstruction of the viewer, not a verified game-client renderer.
"""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

from PIL import Image
from export_dat_animations import archive_entries
from export_equipment_pngs import protect_output, safe_component, truncate_units
from generate_human_gifs import decode_alpha_mask, decode_frame, parse_ypf
from pixel_upscale import HqxWriter


VIEWS = {"inventory": "item.ko.ypf", "equip": "pitem.ko.ypf"}


def read_items(path):
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp932"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("ItemDB must be UTF-8 or CP932")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames:
        reader.fieldnames = [x.strip().removeprefix("//") for x in reader.fieldnames]
    required = {"MetaKey", "Name", "IconTile", "ColorR", "ColorG", "ColorB"}
    if not reader.fieldnames or not required.issubset(reader.fieldnames):
        raise ValueError("ItemDB missing required columns")
    return list(reader)


def modulate_channel(value, tint, alpha5):
    # Viewer ModulateChannel uses RGB555 and integer arithmetic.
    factor = 7905 - (255 - tint) * alpha5
    q = ((value >> 3) * factor) // 7905
    return (q << 3) | (q >> 2)


def compose_icon(base, base_frame, mask_raw, mask_pos, mask_frame, tint):
    """Place the base and tint mask in their shared coordinate system."""
    if mask_frame is None or tint == (255, 0, 255):
        return base
    l, t = min(base_frame["left"], mask_frame["left"]), min(base_frame["top"], mask_frame["top"])
    r, b = max(base_frame["right"], mask_frame["right"]), max(base_frame["bottom"], mask_frame["bottom"])
    if r <= l or b <= t or (r-l)*(b-t) > 16_777_216:
        raise ValueError("Invalid combined icon bounds")
    result = Image.new("RGBA", (r-l, b-t))
    result.paste(base, (base_frame["left"]-l, base_frame["top"]-t))
    mask = decode_alpha_mask(mask_raw, mask_pos, mask_frame)
    mw = mask_frame["right"] - mask_frame["left"]
    pixels = result.load()
    for i, alpha in enumerate(mask):
        alpha5 = alpha >> 3
        if not alpha5:
            continue
        x, y = mask_frame["left"] - l + i % mw, mask_frame["top"] - t + i // mw
        rgba = pixels[x, y]
        if rgba[3]:
            pixels[x, y] = (*[modulate_channel(v, c, alpha5) for v, c in zip(rgba[:3], tint)], rgba[3])
    return result


class IconBank:
    def __init__(self, raw):
        self.entries = {}
        self.cache = {}
        for name, start, end in archive_entries(raw):
            name = name.lower()
            if name in {v for base in VIEWS.values() for v in (base, base.replace(".ko.", "_color.ko."))}:
                data = raw[start:end]
                sets, pos, palette = parse_ypf(data)
                self.entries[name] = (data, sets, pos, palette)

    def render(self, view, index, tint):
        key = (view, index, tint)
        if key in self.cache:
            return self.cache[key].copy()
        name = VIEWS[view]
        if name not in self.entries:
            raise ValueError("Missing " + name)
        raw, sets, pos, palette = self.entries[name]
        if index >= len(sets) or not sets[index][0]:
            raise ValueError("Icon index has no frame")
        frame = sets[index][0][0]
        base = decode_frame(raw, pos, palette, frame)
        mask_name = name.replace(".ko.", "_color.ko.")
        mask_raw, mask_pos, mask_frame = b"", 0, None
        if tint != (255, 0, 255) and mask_name in self.entries:
            mask_raw, masks, mask_pos, _ = self.entries[mask_name]
            if index < len(masks) and masks[index][0]:
                candidate = masks[index][0][0]
                if candidate["right"] > candidate["left"] and candidate["bottom"] > candidate["top"]:
                    mask_frame = candidate
        image = compose_icon(base, frame, mask_raw, mask_pos, mask_frame, tint)
        # Bound memory when thousands of distinct item colors are present.
        if len(self.cache) >= 512:
            self.cache.clear()
        self.cache[key] = image
        return image.copy()


def export_icons(icon_path, db_path, output, views=("equip",), scale=4, upscale="hqx", query="", limit=None):
    protect_output(output)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Output must be new or empty")
    if scale not in (1, 2, 4, 8) or upscale not in ("hqx", "nearest"):
        raise ValueError("Invalid scale or upscale method")
    raw = icon_path.read_bytes()
    items = read_items(db_path)
    bank = IconBank(raw)
    output.mkdir(parents=True, exist_ok=True)
    writer = HqxWriter(scale) if upscale == "hqx" and scale != 1 else None
    rows = []
    selected = 0
    for rownum, item in enumerate(items, 1):
        if query and query.casefold() not in (item["MetaKey"] + " " + item["Name"]).casefold():
            continue
        if limit is not None and selected >= limit:
            break
        selected += 1
        for view in views:
            row = {"row": rownum, "MetaKey": item["MetaKey"], "Name": item["Name"], "view": view,
                   "IconTile": item["IconTile"], "index": "", "tint": "", "tint_status": "", "file": "", "status": "", "error": ""}
            rows.append(row)
            try:
                tile = int(item["IconTile"])
                if tile < 0 or tile > 65535:
                    raise ValueError("IconTile outside unsigned 16-bit range")
                index = tile & 0x7fff
                tint = tuple(int(item[k]) for k in ("ColorR", "ColorG", "ColorB"))
                if any(c < 0 or c > 255 for c in tint):
                    raise ValueError("RGB outside 0..255")
                row.update(index=index, tint="#%02X%02X%02X" % tint)
                image = bank.render(view, index, tint)
                mask_entry = bank.entries.get(VIEWS[view].replace(".ko.", "_color.ko."))
                has_mask = bool(mask_entry and index < len(mask_entry[1]) and mask_entry[1][index][0]
                                and mask_entry[1][index][0][0]["right"] > mask_entry[1][index][0][0]["left"]
                                and mask_entry[1][index][0][0]["bottom"] > mask_entry[1][index][0][0]["top"])
                row["tint_status"] = "untinted" if tint == (255, 0, 255) else "mask" if has_mask else "no_mask"
                if not image.getchannel("A").getbbox():
                    raise ValueError("Empty icon")
                label = truncate_units(safe_component(item["Name"] or item["MetaKey"]), 32)
                key = truncate_units(safe_component(item["MetaKey"]), 40)
                filename = f"{rownum:06d}_{label}_{key}_{view}.png"
                target = output / filename
                if writer:
                    writer.add(image, target)
                else:
                    if image.width * image.height * scale * scale > 16_777_216:
                        raise ValueError("Scaled icon exceeds pixel budget")
                    image.resize((image.width*scale, image.height*scale), Image.Resampling.NEAREST).save(target)
                row.update(file=filename, status="ok")
            except (ValueError, OSError, IndexError, KeyError, TypeError) as exc:
                row.update(status="error", error=str(exc))
    if writer:
        writer.flush()
    fields = ["row", "MetaKey", "Name", "view", "IconTile", "index", "tint", "tint_status", "file", "status", "error"]
    with (output / "index.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fields)
        w.writeheader()
        w.writerows(rows)
    report = {"icon_sha256": hashlib.sha256(raw).hexdigest(), "itemdb_sha256": hashlib.sha256(db_path.read_bytes()).hexdigest(),
              "views": views, "scale": scale, "upscale": upscale, "rows": len(rows),
              "errors": sum(r["status"] != "ok" for r in rows), "mapping": "YpfViewer reference; client unverified"}
    (output / "manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("icon", type=Path)
    p.add_argument("itemdb", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--view", choices=("equip", "inventory", "both"), default="equip")
    p.add_argument("--scale", type=int, choices=(1, 2, 4, 8), default=4)
    p.add_argument("--upscale", choices=("hqx", "nearest"), default="hqx")
    p.add_argument("--query", default="")
    p.add_argument("--limit", type=int)
    a = p.parse_args()
    if a.limit is not None and a.limit < 1:
        p.error("--limit must be positive")
    try:
        report = export_icons(a.icon, a.itemdb, a.output, tuple(VIEWS) if a.view == "both" else (a.view,),
                              a.scale, a.upscale, a.query, a.limit)
    except (ValueError, OSError, IndexError) as exc:
        p.exit(1, str(exc) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report["errors"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
