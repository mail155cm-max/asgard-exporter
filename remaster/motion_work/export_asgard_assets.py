"""Export supported Asgard DAT assets locally, using still PNGs by default."""
import argparse
import io
import json
import re
import struct
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from export_dat_animations import archive_entries, process, sha
from export_equipment_pngs import action_bounds, output_label, protect_output, resolve_reference, safe_component, write_json
from generate_human_gifs import decode_alpha_mask, decode_frame, parse_ypf
from pixel_upscale import HqxWriter


def is_icon_dat(path):
    return bool(re.fullmatch(r"icon(?:\s*\(\d+\))?\.dat", Path(path).name, re.I))


def classify(path, raw, requested):
    if requested != "auto":
        return requested
    if path.suffix.lower() == ".zip" and path.name.lower() == "effectdat.zip":
        return "effect"
    if re.fullmatch(r"effect\d+\.dat", path.name, re.I) or re.fullmatch(r"effect\d+\.ypf", path.name, re.I):
        return "effect"
    if path.suffix.lower() == ".dat" and not raw.startswith((b"BM", b"\x89PNG")):
        try:
            if any(re.fullmatch(r"effect\d+\.ypf", n, re.I) for n, _, _ in archive_entries(raw)):
                return "effect"
        except ValueError:
            pass
    if re.fullmatch(r"(?:mb|wb|mh|wh)000\.dat", path.name, re.I):
        return "motion"
    if any(p.lower() in ("monster", "monsters") for p in path.parts[:-1]) or re.match(r"monster", path.stem, re.I):
        return "motion"
    return "static"


def save_still(image, target, scale=1, writer=None):
    target.parent.mkdir(parents=True, exist_ok=True)
    if image.width * image.height * scale * scale > 16_777_216:
        raise ValueError("Scaled image exceeds pixel budget; reduce --scale")
    if writer is not None:
        writer.add(image, target)
        return
    image = image.convert("RGBA")
    if scale != 1:
        image = image.resize((image.width * scale, image.height * scale), Image.Resampling.NEAREST)
    image.save(target, format="PNG")


def export_stills(raw, name, folder, layout, flat_prefix=None, include_masks=False, scale=1, icon_set="all", writer=None):
    records, errors = [], []
    if raw.startswith((b"BM", b"\x89PNG")):
        entries = [(name, raw, "bitmap")]
    elif name.lower().endswith(".ypf"):
        entries = [(name, raw, "ypf")]
    else:
        entries = []
        for entry, start, end in archive_entries(raw):
            if icon_set != "all":
                allowed = {"item": {"item.ko.ypf"}, "pitem": {"pitem.ko.ypf"},
                           "both": {"item.ko.ypf", "pitem.ko.ypf"}}[icon_set]
                if entry.lower() not in allowed:
                    continue
            data = raw[start:end]
            kind = ("ypf" if entry.lower().endswith(".ypf") else
                    "bitmap" if data.startswith((b"BM", b"\x89PNG")) else "unsupported")
            if kind == "unsupported":
                records.append({"entry": entry, "status": "skipped_non_image"})
            else:
                entries.append((entry, data, kind))
    for entry_index, (entry, data, kind) in enumerate(entries):
        record = {"entry": entry, "kind": kind, "sha256": sha(data), "images": []}
        records.append(record)
        entry_label = f"{entry_index:03d}_" + safe_component(Path(entry).stem)[:48]
        target = folder if flat_prefix is not None else folder / entry_label

        def image_path(relative):
            relative = Path(relative)
            if flat_prefix is None:
                return relative
            return Path("_".join((flat_prefix, entry_label, *relative.parts)))

        try:
            if kind == "bitmap":
                with Image.open(io.BytesIO(data)) as image:
                    if image.width * image.height > 16_777_216:
                        raise ValueError("Bitmap exceeds pixel budget")
                    rel = image_path("image.png")
                    save_still(image, target / rel, scale, writer)
                    record["images"].append({"file": str(rel), "size": list(image.size)})
            else:
                sets, pos, palette = parse_ypf(data)
                layered = layout == "layers" or (layout == "auto" and
                    re.fullmatch(r"(?:mb|wb|mh|wh|pb|ph|b|h|w|s)\d+(?:\(\d+\))?\.dat", name, re.I))
                # Colorless alpha planes have no RGB sprite. Export only on request.
                record["alpha_masks_skipped"] = 0
                for set_id, (frames, _) in enumerate(sets):
                    for frame_id, frame in enumerate(frames):
                        if frame["base"] is not None or frame["alpha"] is None:
                            continue
                        w, h = frame["right"] - frame["left"], frame["bottom"] - frame["top"]
                        if w <= 0 or h <= 0:
                            continue
                        if not include_masks:
                            record["alpha_masks_skipped"] += 1
                            continue
                        alpha = decode_alpha_mask(data, pos, frame)
                        rel = image_path(Path(f"mask_{set_id:03d}") / f"frame_{frame_id:03d}.png")
                        (target / rel).parent.mkdir(parents=True, exist_ok=True)
                        mask = Image.frombytes("L", (w, h), bytes(alpha))
                        if scale != 1:
                            if w * h * scale * scale > 16_777_216:
                                raise ValueError("Scaled mask exceeds pixel budget; reduce --scale")
                            mask = mask.resize((w * scale, h * scale), Image.Resampling.NEAREST)
                        mask.save(target / rel)
                        record["images"].append({"file": str(rel), "kind": "alpha_mask",
                                                 "set": set_id, "frame_id": frame_id,
                                                 "bounds": [frame[k] for k in ("left", "top", "right", "bottom")]})
                if layered:
                    for frame_id in range(max((len(frames) for frames, _ in sets), default=0)):
                        if not any(frame_id < len(frames) and frames[frame_id]["base"] is not None
                                   for frames, _ in sets):
                            continue
                        box = action_bounds(sets, [frame_id])
                        if not box:
                            continue
                        left, top, right, bottom = box
                        image = Image.new("RGBA", (right - left, bottom - top))
                        for frames, _ in sets:
                            if frame_id >= len(frames):
                                continue
                            f = frames[frame_id]
                            if f["base"] is None or f["right"] <= f["left"] or f["bottom"] <= f["top"]:
                                continue
                            image.alpha_composite(decode_frame(data, pos, palette, f),
                                                  (f["left"] - left, f["top"] - top))
                        rel = image_path(Path("layers") / f"frame_{frame_id:03d}.png")
                        save_still(image, target / rel, scale, writer)
                        record["images"].append({"file": str(rel), "frame_id": frame_id, "bounds": list(box)})
                # Independent sets retain their original coordinates.
                for set_id, (frames, _) in enumerate(sets):
                    if layered:
                        break
                    for frame_id, frame in enumerate(frames):
                        if frame["base"] is None:
                            continue
                        box = [frame[k] for k in ("left", "top", "right", "bottom")]
                        if box[2] <= box[0] or box[3] <= box[1]:
                            continue
                        action_bounds([(frames, [])], [frame_id])
                        image = decode_frame(data, pos, palette, frame)
                        rel = image_path(Path(f"set_{set_id:03d}") / f"frame_{frame_id:03d}.png")
                        save_still(image, target / rel, scale, writer)
                        record["images"].append({"file": str(rel), "set": set_id, "frame_id": frame_id,
                                                 "bounds": box})
                record["action_counts"] = [sum(bool(a) for a in actions) for _, actions in sets]
                record["layout"] = "layers" if layered else "sets"
            record["status"] = "ok" if record["images"] else "empty"
        except (ValueError, IndexError, OSError, struct.error) as exc:
            record["status"] = "error"
            record["error"] = str(exc)
            errors.append({"entry": entry, "error": str(exc)})
    if not entries:
        if icon_set != "all":
            errors.append({"error": "Requested item entries not found in Icon.dat"})
            return {"entries": records, "errors": errors}
        video = any(r.get("entry", "").lower().endswith(".bik") for r in records)
        errors.append({"error": "Bink video entries require a video decoder" if video else
                       "No supported image entries (YPF, BMP or PNG)"})
    return {"entries": records, "errors": errors}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path, help="DAT/YPF/BMP/PNG, EffectDAT.zip, or a folder")
    p.add_argument("output", type=Path, help="New or empty local output directory")
    p.add_argument("--kind", choices=("auto", "static", "motion", "effect"), default="auto")
    p.add_argument("--format", choices=("apng", "gif", "mp4", "both", "all"), default="apng",
                   help="Animation format for motion and effect")
    p.add_argument("--sequence-preview", action="store_true", help="Preview single-frame effect actions in numeric order (unverified timing)")
    p.add_argument("--upscale", choices=("nearest", "hqx"), default="nearest", help="Pixel enlargement algorithm")
    p.add_argument("--scale", type=int, choices=(1, 2, 4, 8), default=1, help="Nearest-neighbor pixel scale")
    p.add_argument("--icon-set", choices=("all", "item", "pitem", "both"), default="all",
                   help="Select base item entries from Icon.dat")
    p.add_argument("--include-masks", action="store_true", help="Also export colorless alpha masks as grayscale PNGs")
    p.add_argument("--flat", action="store_true", help="Write PNGs and animations directly into the output folder")
    p.add_argument("--static-layout", choices=("auto", "layers", "sets"), default="auto")
    p.add_argument("--visual-id", type=int, nargs="+", help="Filter effect visual IDs")
    p.add_argument("--action", type=int, nargs="+", help="Filter animation actions")
    args = p.parse_args()
    if any(n < 0 for n in (args.visual_id or []) + (args.action or [])):
        p.error("IDs must be nonnegative")
    try:
        protect_output(args.output)
        if args.output.exists() and (not args.output.is_dir() or any(args.output.iterdir())):
            raise ValueError("Output must be new or empty")
        paths = (sorted(p for p in args.input.iterdir() if p.is_file() and p.suffix.lower() in
                        (".dat", ".skn", ".ypf", ".bmp", ".png", ".zip")) if args.input.is_dir() else [args.input])
        if not paths or any(not f.is_file() for f in paths):
            raise ValueError("No input files")
        args.output.mkdir(parents=True, exist_ok=True)
        report = {"kind": args.kind, "animation_format": args.format, "static_layout": args.static_layout,
                  "visual_ids": args.visual_id, "actions": args.action, "flat_output": args.flat, "include_masks": args.include_masks,
                  "scale": args.scale, "upscale": args.upscale, "icon_set": args.icon_set, "files": [], "finished": False}
        options = SimpleNamespace(visual_id=args.visual_id, action=args.action, layout="auto", format=args.format,
                                  inventory=False, fallback_ms=100, sequence_preview=args.sequence_preview, scale=args.scale, upscale=args.upscale)
        used = set()
        for file_index, path in enumerate(paths):
            row = {"source": path.name, "errors": []}
            report["files"].append(row)
            try:
                raw = path.read_bytes()
                row["sha256"] = sha(raw)
                resolved, references = path, []
                if path.suffix.lower() == ".dat":
                    lookup = {f.name.lower(): f for f in path.parent.iterdir()
                              if f.is_file() and f.suffix.lower() == ".dat"}
                    resolved, references = resolve_reference(path, lookup)
                if resolved != path:
                    raw = resolved.read_bytes()
                row.update(resolved_source=resolved.name, references=references, resolved_sha256=sha(raw))
                kind = classify(resolved, raw, args.kind)
                row["kind"] = kind
                effective_icon_set = args.icon_set if is_icon_dat(path) else "all"
                row["icon_set"] = effective_icon_set
                if args.icon_set != "all" and effective_icon_set == "all":
                    row.setdefault("warnings", []).append("--icon-set ignored for non-Icon DAT")
                label = output_label(path, [], args.output)
                if label in used:
                    raise ValueError("Duplicate output label")
                used.add(label)
                flat = args.flat
                folder = args.output if flat else args.output / label
                folder.mkdir(parents=True, exist_ok=True)
                row["output"] = "." if flat else label
                if kind == "static":
                    prefix = f"{file_index:03d}_{safe_component(path.name)[:32]}" if flat else None
                    writer = HqxWriter(args.scale) if args.upscale == "hqx" and args.scale > 1 else None
                    result = export_stills(raw, resolved.name, folder, args.static_layout, prefix, args.include_masks,
                                           args.scale, effective_icon_set, writer)
                    if writer is not None:
                        writer.flush()
                else:
                    options.visual_id = args.visual_id if kind == "effect" else None
                    prefix = f"{file_index:03d}_{safe_component(path.name)[:32]}" if flat else None
                    result = process(raw, resolved.name, folder, options, prefix)
                row.update(result)
                row["source"] = path.name
            except (ValueError, IndexError, OSError, struct.error, zipfile.BadZipFile, OverflowError) as exc:
                row["errors"].append({"error": str(exc)})
            write_json(args.output / "run_manifest.json", report)
            print(path.name, row.get("kind", "unknown"), "error" if row["errors"] else "ok")
        report["finished"] = True
        write_json(args.output / "run_manifest.json", report)
        return int(any(f["errors"] for f in report["files"]))
    except (ValueError, OSError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
