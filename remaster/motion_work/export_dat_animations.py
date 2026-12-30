"""Export local YPF/DAT motion and effect visual animations for research."""
import argparse
import hashlib
import io
import json
import re
import struct
import shutil
import subprocess
from runtime_process import quiet_process_options
import tempfile
import sys
import zipfile
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops

from generate_human_gifs import parse_ypf, decode_frame
from pixel_upscale import upscale_images
from export_equipment_pngs import action_bounds, protect_output, write_json, safe_component, resolve_reference


def archive_entries(raw):
    if len(raw) < 4:
        raise ValueError("Truncated DAT header")
    count, reserved = struct.unpack_from("<HH", raw)
    end = 4 + (count - 1) * 36
    if count < 2 or reserved or end + 4 > len(raw):
        raise ValueError("Invalid DAT table")
    result = []
    for i in range(count - 1):
        p = 4 + i * 36
        start = struct.unpack_from("<I", raw, p)[0]
        stop = struct.unpack_from("<I", raw, p + 36)[0] if i + 1 < count - 1 else len(raw)
        name = raw[p + 4:p + 36].split(b"\0", 1)[0].decode("cp949", errors="replace")
        if not name or start < end or not start <= stop <= len(raw):
            raise ValueError("Invalid DAT entry boundaries")
        result.append((name, start, stop))
    return result


def sources(raw, name):
    if name.lower().endswith(".ypf"):
        yield name, raw
        return
    for entry, start, end in archive_entries(raw):
        if entry.lower().endswith(".ypf"):
            yield entry, raw[start:end]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def gif_frame(image):
    # GIF supports one transparent palette entry and binary alpha.
    rgba = image.convert("RGBA")
    rgb = rgba.convert("RGB").quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    palette = rgb.getpalette() or []
    rgb.putpalette((palette + [0] * 768)[:768])
    mask = rgba.getchannel("A").point(lambda a: 255 if a < 128 else 0)
    rgb.paste(255, mask=mask)
    rgb.info["transparency"] = 255
    return rgb


def save_video(images, durations, target):
    # MP4 has no alpha in the broadly compatible H.264 format.
    from ffmpeg_runtime import require_ffmpeg
    executable = require_ffmpeg()
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        lines = []
        for i, (image, duration) in enumerate(zip(images, durations)):
            filename = f"frame_{i:06d}.png"
            background = Image.new("RGBA", image.size, (0, 0, 0, 255))
            background.alpha_composite(image.convert("RGBA"))
            background.convert("RGB").save(directory / filename)
            effective = max(1, duration - 1) if i == len(images) - 1 else duration
            lines.extend([f"file '{filename}'", "option framerate 1000", f"duration {effective / 1000:.3f}"])
        lines.extend([f"file 'frame_{len(images)-1:06d}.png'", "option framerate 1000"])
        (directory / "frames.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        # B-frame reordering can shorten MP4 stream/container duration for VFR
        # even when the final PTS is correct. Keep DTS/PTS monotonic.
        command = [executable, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat",
                   "-safe", "0", "-i", str(directory / "frames.txt"), "-t", f"{sum(durations)/1000:.3f}",
                   "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-fps_mode", "vfr",
                   "-c:v", "libx264", "-bf", "0", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target)]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", **quiet_process_options())
        if result.returncode:
            target.unlink(missing_ok=True)
            raise ValueError("MP4 encoding failed: " + result.stderr[-1000:])


def scale_animation(images, scale, method="nearest"):
    if scale not in (1, 2, 4, 8):
        raise ValueError("Scale must be 1, 2, 4 or 8")
    if scale == 1:
        return images
    if sum(im.width * im.height for im in images) * scale * scale > 100_000_000:
        raise ValueError("Scaled animation exceeds memory budget; reduce --scale")
    if method == "hqx":
        return upscale_images(images, scale)
    return [im.resize((im.width * scale, im.height * scale), Image.Resampling.NEAREST) for im in images]


def save_animation(images, durations, folder, stem, formats, scale=1, upscale="nearest"):
    images = scale_animation(images, scale, upscale)
    if "mp4" in formats:
        save_video(images, durations, folder / (stem + ".mp4"))
    if "apng" in formats:
        images[0].save(folder / (stem + ".png"), format="PNG", save_all=True,
                       append_images=images[1:], duration=durations, loop=0,
                       disposal=0, blend=0)
    if "gif" in formats:
        frames = [gif_frame(im) for im in images]
        frames[0].save(folder / (stem + ".gif"), save_all=True, append_images=frames[1:],
                       duration=[max(10, round(t / 10) * 10) for t in durations],
                       loop=0, transparency=255, disposal=2, optimize=False)


def render_action(data, sets, pos, palette, action, layout, fallback):
    selected = list(enumerate(sets)) if layout == "layers" else [(0, sets[0])]
    active = [(i, frames, actions[action]) for i, (frames, actions) in selected
              if frames and action < len(actions) and actions[action]]
    if not active:
        return [], [], [], None
    if any(frames and (action >= len(actions) or not actions[action]) for _, (frames, actions) in selected):
        raise ValueError("Layer action missing; use --layout sets for independent sets")
    timeline = active[0][2]
    for _, _, elements in active[1:]:
        if elements != timeline:
            raise ValueError("Layer timelines differ; export with --layout sets for independent sets")
    active_sets = [(frames, []) for _, frames, _ in active]
    for frame_id, _ in timeline:
        if any(frame_id >= len(frames) for _, frames, _ in active):
            raise ValueError("Frame index outside layer")
    bounds = action_bounds(active_sets, [f for f, _ in timeline]) or (0, 0, 1, 1)
    l, t, r, b = bounds
    if len(timeline) * (r - l) * (b - t) > 100_000_000:
        raise ValueError("Animation exceeds memory budget")
    cache, images, durations = {}, [], []
    for frame_id, ms in timeline:
        if frame_id not in cache:
            image = Image.new("RGBA", (r - l, b - t))
            for _, frames, _ in active:
                f = frames[frame_id]
                if f["right"] <= f["left"] or f["bottom"] <= f["top"]:
                    continue
                pic = decode_frame(data, pos, palette, f)
                image.alpha_composite(pic, (f["left"] - l, f["top"] - t))
            cache[frame_id] = image
        images.append(cache[frame_id])
        durations.append(ms if ms > 0 else fallback)
    return images, durations, timeline, bounds


def export_ypf(data, entry, output, layout, visual_base, visual_ids, actions, formats, inventory, fallback, flat_prefix=None, sequence_preview=False, scale=1, upscale="nearest"):
    sets, pos, palette = parse_ypf(data)
    is_effect = visual_base is not None
    jobs = [(i, [s]) for i, s in enumerate(sets)] if layout == "sets" else [(None, sets)]
    records, errors = [], []
    for set_id, layers in jobs:
        visual_id = visual_base + set_id if is_effect and set_id is not None else None
        if visual_ids is not None and visual_id not in visual_ids:
            continue
        slots = max((len(a) for _, a in layers), default=0)
        record = {"set": set_id, "visual_id": visual_id, "frame_counts": [len(f) for f, _ in layers],
                  "action_slots": slots, "actions": []}
        if inventory:
            record["frame_metadata"] = [[{k: f[k] for k in ("top", "left", "bottom", "right", "flags")}
                                         for f in frames] for frames, _ in layers]
        records.append(record)
        folder = output if flat_prefix is not None else output / (
            f"visual_{visual_id:05d}" if visual_id is not None else
            f"set_{set_id:03d}" if set_id is not None else "layers")
        stem_prefix = (f"{flat_prefix}_v{visual_id:05d}" if visual_id is not None else
                       f"{flat_prefix}_s{set_id:03d}" if set_id is not None else flat_prefix) if flat_prefix is not None else None
        if not inventory:
            folder.mkdir(parents=True, exist_ok=True)
        preview_frames = []
        preview_eligible = sequence_preview and is_effect and not inventory
        for action in range(slots):
            if actions is not None and action not in actions:
                continue
            if not any(action < len(a) and a[action] for _, a in layers):
                continue
            info = {"action": action}
            record["actions"].append(info)
            try:
                images, durations, timeline, bounds = render_action(data, layers, pos, palette, action,
                                                                    "layers", fallback) if not inventory else ([], [], [], None)
                if inventory:
                    # Metadata only. Preserve per-layer timelines without decoding.
                    info["timelines"] = [[{"frame_id": f, "duration": t} for f, t in a[action]]
                                         if action < len(a) else [] for _, a in layers]
                    info["duration_ms"] = [sum(t if t else fallback for _, t in a[action])
                                           if action < len(a) else 0 for _, a in layers]
                    info["status"] = "metadata_only"
                    continue
                info.update(bounds=bounds, frames=[{"frame_id": f, "duration": t, "playback_ms": ms}
                                                   for (f, t), ms in zip(timeline, durations)])
                if not images:
                    info["status"] = "empty"
                    continue
                stem = f"{stem_prefix}_action_{action:03d}" if stem_prefix is not None else f"action_{action:03d}"
                save_animation(images, durations, folder, stem, formats, scale, upscale)
                info["frame_count"] = len(images)
                info["animated_source"] = len({hashlib.sha256(im.tobytes()).digest() for im in images}) > 1
                if preview_eligible:
                    if (len(images) != 1 or len(preview_frames) >= 256 or
                        sum(im.width * im.height for _, im, _, _ in preview_frames)
                        + images[0].width * images[0].height > 100_000_000):
                        preview_eligible = False
                        preview_frames.clear()
                    else:
                        preview_frames.append((action, images[0], durations[0], bounds))
                if flat_prefix is not None:
                    extensions = {"apng": "png", "gif": "gif", "mp4": "mp4"}
                    info["files"] = [stem + "." + extensions[f] for f in sorted(formats)]
                info["status"] = "ok" if any(im.getchannel("A").getbbox() for im in images) else "empty"
            except (ValueError, IndexError, struct.error, OSError, OverflowError) as exc:
                preview_eligible = False
                info.update(status="error", error=str(exc))
                errors.append({"set": set_id, "action": action, "error": str(exc)})
        if preview_eligible and len(preview_frames) > 1:
            boxes = [box for _, _, _, box in preview_frames if box]
            if len(boxes) == len(preview_frames):
                left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
                right, bottom = max(b[2] for b in boxes), max(b[3] for b in boxes)
                width, height = right - left, bottom - top
                if width > 0 and height > 0 and width * height * len(boxes) <= 100_000_000:
                    frames = []
                    for _, image, _, box in preview_frames:
                        canvas = Image.new("RGBA", (width, height))
                        canvas.alpha_composite(image, (box[0] - left, box[1] - top))
                        frames.append(canvas)
                    if len({hashlib.sha256(im.tobytes()).digest() for im in frames}) > 1:
                        stem = f"{stem_prefix}_actions_preview" if stem_prefix is not None else "actions_preview"
                        try:
                            save_animation(frames, [ms for _, _, ms, _ in preview_frames], folder, stem, formats, scale, upscale)
                            record["sequence_preview"] = {"stem": stem, "actions": [a for a, _, _, _ in preview_frames],
                                "note": "Numeric action order only; game playback order and timing are unverified."}
                        except (ValueError, OSError) as exc:
                            errors.append({"set": set_id, "preview": True, "error": str(exc)})
    return {"entry": entry, "ypf_sha256": sha(data), "layout": layout, "sets": records, "errors": errors}


def formats_for(value):
    return {"apng", "gif", "mp4"} if value == "all" else {"apng", "gif"} if value == "both" else {value}


def process(raw, name, output, args, flat_prefix=None):
    items, errors = [], []
    if name.lower().endswith(".zip"):
        archive = zipfile.ZipFile(io.BytesIO(raw))
        members = sorted((n for n in archive.namelist() if re.fullmatch(r"(?:.*/)?Effect\d+\.dat", n, re.I)),
                         key=lambda n: int(re.search(r"Effect(\d+)\.dat$", n, re.I).group(1)))
        if not members:
            raise ValueError("ZIP has no EffectN.dat banks")
        if args.visual_id:
            banks = {v // 1000 for v in args.visual_id}
            members = [n for n in members if int(re.search(r"Effect(\d+)\.dat$", n, re.I).group(1)) in banks]
        inputs = ((n, archive.read(n)) for n in members)
    else:
        inputs = [(name, raw)]
    for member_index, (member, bank_raw) in enumerate(inputs):
        try:
            for entry_index, (entry, data) in enumerate(sources(bank_raw, member)):
                match = re.fullmatch(r"effect(\d+)\.ypf", entry, re.I)
                base = int(match.group(1)) * 1000 if match else None
                if args.visual_id and base is None:
                    continue
                character = re.fullmatch(r"(?:mb|wb|mh|wh|pb|ph|b|h|w|s)\d+(?:\(\d+\))?",
                                         Path(member).stem, re.I)
                monster = re.fullmatch(r"Monster\d+(?:\(\d+\))?", Path(member).stem, re.I)
                layout = args.layout if args.layout != "auto" else (
                    "layers" if (character or monster) and not match else "sets")
                if base is not None and layout != "sets":
                    raise ValueError("Effect visual banks require --layout sets")
                folder = output if flat_prefix is not None else output / safe_component(Path(member).stem) / safe_component(Path(entry).stem)
                prefix = (f"{flat_prefix}_b{member_index:03d}_{safe_component(Path(entry).stem)[:24]}_{entry_index:03d}"
                          if flat_prefix is not None else None)
                result = export_ypf(data, entry, folder, layout, base, set(args.visual_id) if args.visual_id else None,
                                    set(args.action) if args.action else None,
                                    formats_for(args.format),
                                    args.inventory, args.fallback_ms, prefix, getattr(args, "sequence_preview", False),
                                    getattr(args, "scale", 1), getattr(args, "upscale", "nearest"))
                result["member"] = member
                items.append(result)
                errors.extend({"member": member, "entry": entry, **e} for e in result["errors"])
        except (ValueError, IndexError, struct.error, OSError) as exc:
            errors.append({"member": member, "error": str(exc)})
    if not items:
        errors.append({"error": "No matching YPF entries"})
    if args.visual_id:
        found = {s["visual_id"] for item in items for s in item["sets"]}
        for visual in sorted(set(args.visual_id) - found):
            errors.append({"error": f"Visual ID not found: {visual}"})
    return {"source": name, "sha256": sha(raw), "entries": items, "errors": errors}


def graph_visuals(graph, conditional):
    """Use the renderer v61 weight heuristic for optional branches."""
    elements = graph.get("elements", [])
    excluded = {edge["target"] for e in elements for edge in e.get("created", []) + e.get("linked", [])
                if edge.get("weight", 100) < 100}
    while True:
        before = len(excluded)
        for e in elements:
            if e["index"] in excluded:
                excluded.update(edge["target"] for edge in e.get("created", []))
                if isinstance(e.get("creates"), int):
                    excluded.add(e["creates"])
        if len(excluded) == before:
            break
    return [e["data_id"] for e in elements if e.get("type") == 2 and "data_id" in e
            and (conditional or e["index"] not in excluded)]


def effect_bank_sources(source):
    """Return lazy bank readers for ZIP bytes, ZIP files, DATs or directories."""
    readers = {}
    def add_zip(value):
        def open_zip():
            return zipfile.ZipFile(io.BytesIO(value) if isinstance(value, bytes) else value)
        with open_zip() as archive:
            names = archive.namelist()
        for name in names:
            match = re.fullmatch(r"(?:.*/)?Effect(\d+)\.dat", name, re.I)
            if match:
                def read(name=name):
                    with open_zip() as archive:
                        return archive.read(name)
                readers.setdefault(int(match[1]), read)
    if isinstance(source, bytes):
        add_zip(source)
        return readers
    paths = [source] if isinstance(source, (str, Path)) else source
    expanded = []
    for path in map(Path, paths):
        if path.is_dir():
            expanded.extend(sorted(p for p in path.rglob("*") if p.is_file() and
                (re.fullmatch(r"Effect\d+\.dat", p.name, re.I) or p.name.lower() == "effectdat.zip")))
        else:
            expanded.append(path)
    # Prefer an unpacked DAT when both forms are present.
    for path in sorted(expanded, key=lambda p: p.suffix.lower() == ".zip"):
        match = re.fullmatch(r"Effect(\d+)\.dat", path.name, re.I)
        if match:
            readers.setdefault(int(match[1]), path.read_bytes)
        elif path.suffix.lower() == ".zip":
            add_zip(path)
    return readers


def soften_crystal_matte(image):
    """Preview-only correction for the dark matte observed in Effect 1116 / Visual 1123.

    Preserve colored pixels and fade near-black pixels instead of flattening
    the whole sprite. The game's actual blend mode remains unverified.
    """
    rgba = image.convert("RGBA")
    red, green, blue, alpha = rgba.split()
    peak = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    fade = peak.point(lambda v: 0 if v <= 8 else min(255, round((v-8)*255/40)))
    rgba.putalpha(ImageChops.multiply(alpha, fade))
    return rgba


def export_graphs(raw, graph_path, ids, output, formats, conditional, fallback, scale=1, upscale="nearest"):
    graphs = graph_path if isinstance(graph_path, dict) else json.loads(graph_path.read_text(encoding="utf-8-sig"))
    members = effect_bank_sources(raw)
    bank_hashes = {}

    @lru_cache(maxsize=1)
    def bank(number):
        if number not in members:
            raise ValueError(f"Missing Effect{number}.dat")
        data = members[number]()
        bank_hashes[str(number)] = sha(data)
        entry = next((d for n, d in sources(data, f"Effect{number}.dat")
                      if n.lower() == f"effect{number:02d}.ypf"), None)
        if entry is None:
            raise ValueError(f"Missing effect bank YPF {number}")
        return entry, parse_ypf(entry)

    results = []
    for effect_id in ids:
        result = {"effect_id": effect_id, "status": "error"}
        results.append(result)
        try:
            graph = graphs[str(effect_id)]
            visuals = graph_visuals(graph, conditional)
            if not visuals:
                raise ValueError("Effect graph contains no visual nodes")
            tracks, boxes = [], []
            for visual in visuals:
                number, index = divmod(visual, 1000)
                data, (sets, pos, palette) = bank(number)
                if index >= len(sets):
                    raise ValueError(f"Visual ID {visual} outside bank")
                frames, actions = sets[index]
                action = next((i for i, a in enumerate(actions) if len(a) > 1),
                              next((i for i, a in enumerate(actions) if a), None))
                if action is None:
                    raise ValueError(f"Visual ID {visual} has no action")
                timeline = actions[action]
                if any(f >= len(frames) for f, _ in timeline):
                    raise ValueError(f"Visual ID {visual} has invalid frame")
                box = action_bounds([(frames, [])], [f for f, _ in timeline])
                if box:
                    boxes.append(box)
                tracks.append((visual, data, pos, palette, frames, action, timeline))
            if not boxes:
                raise ValueError("No drawable bounds")
            l, t = min(b[0] for b in boxes), min(b[1] for b in boxes)
            r, b = max(b[2] for b in boxes), max(b[3] for b in boxes)
            if r - l > 4096 or b - t > 4096:
                raise ValueError("Composite bounds too large")
            timelines = []
            boundaries = {0}
            for visual, data, pos, palette, frames, action, timeline in tracks:
                elapsed, spans = 0, []
                for frame, ms in timeline:
                    end = elapsed + (ms if ms else fallback)
                    spans.append((elapsed, end, frame))
                    boundaries.add(end)
                    elapsed = end
                timelines.append(spans)
            ticks = sorted(boundaries)
            if len(ticks) > 251 or (len(ticks) - 1) * (r - l) * (b - t) > 100_000_000:
                raise ValueError("Composite exceeds preview budget")
            images, durations = [], []
            for start, end in zip(ticks, ticks[1:]):
                image = Image.new("RGBA", (r - l, b - t))
                for track, spans in zip(tracks, timelines):
                    visual, data, pos, palette, frames, action, _ = track
                    frame = next((f for s, e, f in spans if s <= start < e), None)
                    if frame is None:
                        continue
                    f = frames[frame]
                    if f["right"] > f["left"] and f["bottom"] > f["top"]:
                        picture = decode_frame(data, pos, palette, f)
                        if effect_id == 1116 and visual == 1123:
                            picture = soften_crystal_matte(picture)
                        image.alpha_composite(picture, (f["left"] - l, f["top"] - t))
                images.append(image)
                durations.append(end - start)
            folder = output / f"effect_{effect_id:05d}"
            folder.mkdir(parents=True, exist_ok=True)
            save_animation(images, durations, folder, "preview", formats, scale, upscale)
            result.update(status="preview", bounds=[l, t, r, b], duration_ms=sum(durations),
                          tracks=[{"visual_id": v, "action": a} for v, _, _, _, _, a, _ in tracks])
        except (KeyError, ValueError, IndexError, OSError, struct.error, OverflowError) as exc:
            result["error"] = str(exc)
    return {"graph_sha256": sha(json.dumps(graph_path, sort_keys=True, separators=(",", ":")).encode("utf-8") if isinstance(graph_path, dict) else graph_path.read_bytes()), "effectdat_sha256": sha(raw) if isinstance(raw, bytes) else None,
            "bank_sha256": bank_hashes,
            "conditional": conditional, "effects": results,
            "note": "v61-inspired preview: first multi-event action, common origin, no verified game placement or graph scheduling."}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path, help="DAT, YPF, EffectDAT.zip, or directory of DAT/YPF files")
    p.add_argument("output", type=Path, help="New or empty local output directory")
    p.add_argument("--format", choices=("apng", "gif", "mp4", "both", "all"), default="apng")
    p.add_argument("--layout", choices=("auto", "layers", "sets"), default="auto",
                   help="Human layers or independent image sets; effect banks always use sets")
    p.add_argument("--visual-id", type=int, nargs="+", help="EffectDAT visual data IDs, not skill effect IDs")
    p.add_argument("--action", type=int, nargs="+", help="Export only selected YPF action indices")
    p.add_argument("--upscale", choices=("nearest", "hqx"), default="nearest")
    p.add_argument("--scale", type=int, choices=(1, 2, 4, 8), default=1, help="Nearest-neighbor pixel scale")
    p.add_argument("--sequence-preview", action="store_true", help="Preview single-frame actions in numeric order")
    p.add_argument("--inventory", action="store_true", help="Read metadata only; do not decode or export images")
    p.add_argument("--fallback-ms", type=int, default=100, help="Playback duration for zero-time events")
    p.add_argument("--graphs", type=Path, help="Renderer effect_graphs.json for effect composition previews")
    p.add_argument("--effect-id", type=int, nargs="+", help="Effect graph IDs to preview with --graphs")
    p.add_argument("--include-conditional", action="store_true", help="Include conditional graph nodes")
    args = p.parse_args()
    if args.fallback_ms < 1 or any(x < 0 for x in (args.visual_id or []) + (args.action or [])):
        p.error("IDs must be nonnegative and fallback duration positive")
    if bool(args.graphs) != bool(args.effect_id) or (args.graphs and (args.visual_id or args.action or args.inventory)):
        p.error("--graphs and --effect-id must be used together, without visual/action/inventory filters")
    if any(x < 0 for x in (args.effect_id or [])):
        p.error("Effect IDs must be nonnegative")
    if args.output.exists() and (not args.output.is_dir() or any(args.output.iterdir())):
        p.error("Output must be new or empty")
    try:
        protect_output(args.output)
        if args.graphs:
            if not args.input.is_dir() and args.input.suffix.lower() not in (".zip", ".dat"):
                raise ValueError("Graph previews require an Effect DAT folder, DAT or ZIP")
            raw = args.input
            formats = formats_for(args.format)
            result = export_graphs(raw, args.graphs, args.effect_id, args.output, formats,
                                   args.include_conditional, args.fallback_ms, args.scale, args.upscale)
            args.output.mkdir(parents=True, exist_ok=True)
            write_json(args.output / "run_manifest.json", result)
            return int(any(x["status"] != "preview" for x in result["effects"]))
        paths = sorted((f for f in args.input.iterdir() if f.is_file() and f.suffix.lower() in (".dat", ".ypf")),
                       key=lambda f: f.name.lower()) if args.input.is_dir() else [args.input]
        if not paths or any(not f.is_file() or f.suffix.lower() not in (".dat", ".ypf", ".zip") for f in paths):
            raise ValueError("No supported input files")
        args.output.mkdir(parents=True, exist_ok=True)
        report = {"format": args.format, "layout": args.layout, "inventory_only": args.inventory,
                  "visual_ids": args.visual_id, "actions": args.action, "fallback_ms": args.fallback_ms,
                  "files": [], "finished": False,
                  "note": "YPF action IDs and visual IDs are resource IDs, not confirmed game motion/skill IDs."}
        for path in paths:
            try:
                resolved, references = path, []
                if path.suffix.lower() == ".dat":
                    lookup = {f.name.lower(): f for f in path.parent.iterdir()
                              if f.is_file() and f.suffix.lower() == ".dat"}
                    resolved, references = resolve_reference(path, lookup)
                result = process(resolved.read_bytes(), resolved.name, args.output / safe_component(path.stem), args)
                result.update(source=path.name, source_sha256=sha(path.read_bytes()),
                              resolved_source=resolved.name, references=references)
            except (ValueError, IndexError, struct.error, OSError, zipfile.BadZipFile) as exc:
                result = {"source": path.name, "errors": [{"error": str(exc)}]}
            report["files"].append(result)
            write_json(args.output / "run_manifest.json", report)
            print(path.name, "error" if result["errors"] else "ok")
        report["finished"] = True
        write_json(args.output / "run_manifest.json", report)
        return int(any(f["errors"] for f in report["files"]))
    except (ValueError, OSError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
