"""Export Human DAT actions as transparent PNGs and paged contact sheets."""
import argparse
import csv
import hashlib
import json
import re
import shutil
import struct
import sys
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw

from generate_human_gifs import dat_ypf, decode_frame, parse_ypf

ITEM_FIELDS = ["Name", "MetaKey", "dat_candidate", "category", "sex",
               "inventory_status", "mapping_evidence"]
RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", re.I)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def csv_value(value):
    # Prevent spreadsheet applications interpreting untrusted item names as formulas.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    if isinstance(value, str) and value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def write_row(writer, row):
    writer.writerow({key: csv_value(value) for key, value in row.items()})


def action_bounds(sets, frame_ids):
    boxes = []
    for frame_id in set(frame_ids):
        for frames, _ in sets:
            if not 0 <= frame_id < len(frames):
                continue
            f = frames[frame_id]
            if f["right"] > f["left"] and f["bottom"] > f["top"]:
                boxes.append((f["left"], f["top"], f["right"], f["bottom"]))
    if not boxes:
        return None
    box = (min(b[0] for b in boxes), min(b[1] for b in boxes),
           max(b[2] for b in boxes), max(b[3] for b in boxes))
    w, h = box[2] - box[0], box[3] - box[1]
    if w > 4096 or h > 4096 or w * h > 16_777_216:
        raise ValueError(f"Action bounds too large: {w}x{h}")
    return box


def reference_name(raw):
    if len(raw) != 40 or raw[:8] != struct.pack("<II", 1, 40):
        return None
    length = struct.unpack_from("<I", raw, 8)[0]
    if not 1 <= length <= 10 or raw[12:20] != bytes(8) or any(raw[20 + length * 2:]):
        raise ValueError("Invalid DAT reference padding or length")
    try:
        name = raw[20:20 + length * 2].decode("utf-16-le")
    except UnicodeError as exc:
        raise ValueError("Invalid DAT reference encoding") from exc
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.dat", name, re.I):
        raise ValueError("Invalid DAT reference filename")
    return name


def resolve_reference(path, lookup):
    current, seen, chain = path, set(), []
    while True:
        if current.name.lower() in seen:
            raise ValueError("Circular DAT reference")
        seen.add(current.name.lower())
        if current.stat().st_size != 40:
            return current, chain
        target = reference_name(current.read_bytes())
        if target is None:
            return current, chain
        chain.append(target)
        if target.lower() not in lookup:
            raise ValueError(f"Referenced DAT not found in input folder: {target}")
        current = lookup[target.lower()]


def safe_component(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(value)).strip(" .")
    if RESERVED.match(value):
        value = "_" + value
    return value or "_"


def units(value):
    return len(str(value).encode("utf-16-le")) // 2


def truncate_units(value, budget):
    while value and units(value) > budget:
        value = value[:-1]
    return value.rstrip(" .")


def output_label(path, items, output):
    named = next((i for i in items if i.get("Name", "").strip()), None)
    named = named or next((i for i in items if i.get("MetaKey", "").strip()), {})
    title = named.get("Name") or named.get("MetaKey") or path.stem
    # Reserve space for action_65535/frame_65535.png and a safety margin.
    budget = min(72, 240 - units(output.resolve()) - 1 - 1 - 32)
    if budget < 12:
        raise ValueError("Output path is too long; choose a shorter output directory")
    suffix = "__" + digest(path.name.lower().encode("utf-8"))[:8]
    stem = truncate_units(safe_component(title) + "__" + safe_component(path.stem), budget - units(suffix))
    return safe_component(stem) + suffix


def protect_output(output):
    resolved = output.resolve()
    for parent in (resolved, *resolved.parents):
        marker = parent / ".git"
        if (marker.is_dir() and (marker / "HEAD").is_file()) or marker.is_file():
            relative = resolved.relative_to(parent)
            if not relative.parts or relative.parts[0].lower() != "local_data":
                raise ValueError("Inside a Git worktree, output must be under local_data/")
            break


def save_sheet(cells, destination, columns, thumb, page):
    rows = (len(cells) + columns - 1) // columns
    cell_w, cell_h = max(82, thumb + 12), thumb + 42
    sheet = Image.new("RGB", (columns * cell_w + 12, rows * cell_h + 36), "#e8e8e8")
    draw = ImageDraw.Draw(sheet)
    draw.text((6, 6), f"Page {page}", fill="black")
    for i, (action_id, count, picture, status, scale) in enumerate(cells):
        x = 6 + (i % columns) * cell_w
        y = 28 + (i // columns) * cell_h
        draw.rectangle((x, y, x + thumb, y + thumb),
                       fill="#e5a0a0" if status == "error" else "#b9b9b9", outline="#888888")
        if picture is not None:
            preview = picture.copy()
            preview.thumbnail((thumb, thumb), Image.Resampling.NEAREST)
            sheet.paste(preview, (x + (thumb - preview.width) // 2,
                                  y + (thumb - preview.height) // 2), preview)
        draw.text((x, y + thumb + 3), f"{action_id:03d} / {count}f" if status != "error"
                  else f"{action_id:03d} ERROR", fill="black")
        if scale is not None:
            draw.text((x, y + thumb + 16), f"{scale:.2f}x", fill="black")
    sheet.save(destination)


def export_dat(path, data_path, references, output, *, sheets_only, columns, thumb, per_page, items):
    raw = data_path.read_bytes()
    ypf, entry = dat_ypf(raw)
    sets, data_pos, palette = parse_ypf(ypf)
    if not any(frames for frames, _ in sets):
        raise ValueError("No image frames in any set")
    output.mkdir(parents=True, exist_ok=False)
    records, cells, sheets, errors, warnings = [], [], [], [], []
    set_info = [{"set": i, "frame_count": len(frames), "action_slots": len(actions),
                 "action_count": sum(bool(a) for a in actions), "has_frames": bool(frames)}
                for i, (frames, actions) in enumerate(sets)]

    @lru_cache(maxsize=32)
    def decoded(set_id, frame_id):
        frames = sets[set_id][0]
        if not 0 <= frame_id < len(frames):
            raise ValueError(f"Frame {frame_id} outside set {set_id}")
        f = frames[frame_id]
        w, h = f["right"] - f["left"], f["bottom"] - f["top"]
        if w > 4096 or h > 4096 or w * h > 16_777_216:
            raise ValueError("Frame bounds too large")
        return decode_frame(ypf, data_pos, palette, f)

    def flush():
        if cells:
            filename = f"sheet_{len(sheets) + 1:03d}.png"
            save_sheet(cells, output / filename, columns, thumb, len(sheets) + 1)
            sheets.append(filename)
            cells.clear()

    slots = max(len(actions) for _, actions in sets)
    for action_id in range(slots):
        # Empty image sets can contain action metadata referring to nonexistent
        # frames. They have no drawable layer and are excluded from composition.
        timelines = [(i, actions[action_id] if action_id < len(actions) else [])
                     for i, (frames, actions) in enumerate(sets) if frames]
        active = [(i, elements) for i, elements in timelines if elements]
        if not active:
            continue
        reference_set, elements = active[0]
        mismatches = [i for i, timeline in timelines if timeline != elements]
        record = {"action": action_id, "frame_count": len(elements), "reference_set": reference_set,
                  "frames": [{"frame_id": f, "duration": t} for f, t in elements],
                  "set_timelines": [{"set": i, "frames": [{"frame_id": f, "duration": t}
                                     for f, t in timeline]} for i, timeline in timelines]}
        records.append(record)
        first, scale, temporary = None, None, output / f".action_{action_id:03d}.tmp"
        try:
            if mismatches:
                warning = f"Action {action_id}: set timelines differ: {mismatches}"
                warnings.append(warning)
                record["warning"] = warning
            # Validate every frame referenced by every set, including unmatched timelines.
            for set_id, timeline in active:
                for frame_id, _ in timeline:
                    decoded(set_id, frame_id)
            bounds = action_bounds(sets, [f for f, _ in elements])
            record["bounds"] = list(bounds) if bounds else None
            bounds = bounds or (0, 0, 1, 1)
            visible = False
            if not sheets_only:
                temporary.mkdir()
            for index, (frame_id, _) in enumerate(elements):
                left, top, right, bottom = bounds
                image = Image.new("RGBA", (right - left, bottom - top))
                for set_id, (frames, _) in enumerate(sets):
                    if not frames or frame_id >= len(frames):
                        continue
                    f = frames[frame_id]
                    if f["right"] <= f["left"] or f["bottom"] <= f["top"]:
                        continue
                    picture = decoded(set_id, frame_id)
                    image.alpha_composite(picture, (f["left"] - left, f["top"] - top))
                if image.getchannel("A").getbbox():
                    visible = True
                    if first is None:
                        first = image.copy()
                        scale = min(1.0, thumb / image.width, thumb / image.height)
                        first.thumbnail((thumb, thumb), Image.Resampling.NEAREST)
                        record["preview_frame"] = index
                        record["preview_scale"] = scale
                if not sheets_only:
                    image.save(temporary / f"frame_{index:03d}.png")
            if not sheets_only:
                temporary.rename(output / f"action_{action_id:03d}")
            record["status"] = "partial" if mismatches else "ok" if visible else "empty"
        except (ValueError, IndexError, struct.error, OSError) as exc:
            if temporary.exists():
                shutil.rmtree(temporary)
            record.update(status="error", error=str(exc))
            errors.append({"action": action_id, "error": str(exc)})
            first = None
            scale = None
        cells.append((action_id, len(elements), first, record["status"], scale))
        if len(cells) >= per_page:
            flush()
    flush()
    manifest = {"source": path.name, "sha256": digest(path.read_bytes()),
                "resolved_source": data_path.name, "resolved_sha256": digest(raw),
                "references": references, "ypf": entry, "items": items,
                "image_sets": set_info, "action_slots": slots,
                "nonempty_actions": sum(r["status"] in ("ok", "partial") for r in records),
                "action_records": len(records), "sheets": sheets, "frames_exported": not sheets_only,
                "all_referenced_frames_validated": not errors,
                "note": "Composite uses reference-set frame indices; differing timelines require review. "
                        "Action IDs are DAT IDs, not server Motion IDs.",
                "actions": records, "errors": errors, "warnings": warnings}
    write_json(output / "manifest.json", manifest)
    return manifest


def load_catalog(path):
    items = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not {"dat_candidate", "Name"}.issubset(reader.fieldnames):
            raise ValueError("Catalog must contain dat_candidate and Name columns")
        for row in reader:
            item = {key: row.get(key) or "" for key in ITEM_FIELDS}
            candidate = item["dat_candidate"].strip()
            if candidate and not re.fullmatch(r"[^/\\]+\.dat", candidate, re.I):
                raise ValueError(f"Invalid catalog filename: {candidate}")
            item["dat_candidate"] = candidate
            items.append(item)
    return items


def load_item_db(path):
    from build_equipment_catalog import PARTS, candidates

    items = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"//MetaKey", "Name", "EquipPart", "EquipTile", "AllowedUserType", "HeadUsesHair"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("ItemDB lacks required equipment columns")
        for row in reader:
            try:
                part, tile = int(row["EquipPart"]), int(row["EquipTile"])
            except (ValueError, TypeError):
                continue
            sex = row["AllowedUserType"]
            if part not in PARTS or sex == "4":
                continue
            transparent = part == 17 and tile == 0 and row["HeadUsesHair"] == "1"
            if tile <= 0 and not transparent:
                continue
            matches = [(sex, "")] if transparent else candidates(part, sex, tile)
            for variant, filename in matches:
                items.append({"Name": row["Name"] or "", "MetaKey": row["//MetaKey"] or "",
                              "dat_candidate": filename, "category": PARTS[part][0], "sex": variant,
                              "inventory_status": "no_dat_hair_visible" if transparent else
                                                  "candidate_unverified" if filename else "unresolved_gender",
                              "mapping_evidence": "ItemDB_transparent_hair_item_no_DAT" if transparent
                                                  else "filename_tile_candidate_unverified_client"})
    return items


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Human folder or a single DAT")
    parser.add_argument("output", type=Path, help="New or empty output folder")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--catalog", type=Path)
    source.add_argument("--item-db", type=Path)
    parser.add_argument("--sheets-only", action="store_true", help="Validate frames but save only sheets")
    parser.add_argument("--columns", type=int, default=8)
    parser.add_argument("--thumb", type=int, default=128)
    parser.add_argument("--per-page", type=int, default=64)
    parser.add_argument("--strict-catalog", action="store_true",
                        help="Fail for absent inventory_present candidates when scanning a folder")
    args = parser.parse_args()
    if not (1 <= args.columns <= 16 and 32 <= args.thumb <= 256 and 1 <= args.per_page <= 128):
        parser.error("columns must be 1..16, thumb 32..256, per-page 1..128")
    if not args.input.exists():
        parser.error("Input does not exist")
    if args.output.exists() and (not args.output.is_dir() or any(args.output.iterdir())):
        parser.error("Output must be a new or empty directory")
    try:
        protect_output(args.output)
        items = load_catalog(args.catalog) if args.catalog else load_item_db(args.item_db) if args.item_db else []
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    folder = args.input if args.input.is_dir() else args.input.parent
    candidates = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".dat"]
    lookup = {p.name.lower(): p for p in candidates}
    if len(lookup) != len(candidates):
        parser.error("Duplicate case-insensitive DAT filenames")
    paths = (sorted(lookup.values(), key=lambda p: p.name.lower()) if args.input.is_dir()
             else [args.input] if args.input.suffix.lower() == ".dat" else [])
    if not paths:
        parser.error("No DAT files found")
    named = bool(args.catalog or args.item_db)
    by_file = {}
    for item in items:
        if item["dat_candidate"]:
            by_file.setdefault(item["dat_candidate"].lower(), []).append(item)
    present = {p.name.lower() for p in paths}
    missing = sorted(set(by_file) - present) if args.input.is_dir() else []
    expected_missing = [n for n in missing if any(i["inventory_status"] == "inventory_present" for i in by_file[n])]
    selected = [p for p in paths if not named or p.name.lower() in by_file]
    args.output.mkdir(parents=True, exist_ok=True)
    source_file = args.catalog or args.item_db
    report = {"input_count": len(paths), "selected_count": len(selected),
              "skipped_count": len(paths) - len(selected), "catalog_missing_from_input": missing,
              "expected_missing_from_input": expected_missing,
              "mapping_source_sha256": digest(source_file.read_bytes()) if source_file else None,
              "parameters": {"sheets_only": args.sheets_only, "columns": args.columns,
                             "thumb": args.thumb, "per_page": args.per_page,
                             "strict_catalog": args.strict_catalog}, "files": [], "finished": False}
    results = {}
    with (args.output / "index.csv").open("w", encoding="utf-8-sig", newline="") as index_stream, \
         (args.output / "items_index.csv").open("w", encoding="utf-8-sig", newline="") as items_stream:
        index = csv.DictWriter(index_stream, fieldnames=["file", "Name", "MetaKey", "category", "sex",
                                                        "inventory_status", "mapping_evidence", "item_count", "output",
                                                        "status", "actions", "errors", "error"])
        item_index = csv.DictWriter(items_stream, fieldnames=ITEM_FIELDS + ["output", "status"])
        index.writeheader()
        item_index.writeheader()
        for path in selected:
            matches = sorted(by_file.get(path.name.lower(), []),
                             key=lambda i: (not bool(i["Name"].strip()), i["Name"], i["MetaKey"]))
            label = ""
            try:
                label = output_label(path, matches, args.output)
                data_path, references = resolve_reference(path, lookup)
                result = export_dat(path, data_path, references, args.output / label,
                                    sheets_only=args.sheets_only, columns=args.columns, thumb=args.thumb,
                                    per_page=args.per_page, items=matches)
                row = {"file": path.name, "status": "partial" if result["errors"] or result["warnings"] else "ok",
                       "actions": result["nonempty_actions"], "errors": len(result["errors"])}
            except (ValueError, IndexError, struct.error, UnicodeError, OSError) as exc:
                row = {"file": path.name, "status": "error", "error": str(exc)}
            representative = matches[0] if matches else {}
            row.update(Name=representative.get("Name", ""), MetaKey=representative.get("MetaKey", ""),
                       item_count=len(matches), output=label)
            row.update({key: representative.get(key, "") for key in
                        ("category", "sex", "inventory_status", "mapping_evidence")})
            report["files"].append(row)
            results[path.name.lower()] = row
            write_row(index, row)
            index_stream.flush()
            for item in matches:
                write_row(item_index, {**item, "output": label, "status": row["status"]})
            items_stream.flush()
            write_json(args.output / "run_manifest.json", report)
            print(f"{path.name}: {row['status']}")
        for item in items:
            candidate = item["dat_candidate"].lower()
            if candidate in results:
                continue
            status = ("no_dat" if not candidate else "outside_selected_input" if candidate in present
                      else "missing_from_input" if args.input.is_dir() else "outside_selected_input")
            write_row(item_index, {**item, "output": "", "status": status})
        items_stream.flush()
    report["finished"] = True
    write_json(args.output / "run_manifest.json", report)
    return int(not selected or any(r["status"] != "ok" for r in report["files"])
               or (args.strict_catalog and bool(expected_missing)))


if __name__ == "__main__":
    sys.exit(main())
