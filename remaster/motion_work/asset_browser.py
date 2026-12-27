"""Local asset discovery, preview and single-selection export for the browser."""
import csv
import hashlib
import io
import json
import os
import re
import struct
import tempfile
import unicodedata
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops
from export_dat_animations import export_graphs, render_action, save_animation
from export_item_icons import IconBank, read_items
from generate_human_gifs import parse_ypf


def read_table(path):
    raw = path.read_bytes() if hasattr(path, "read_bytes") else Path(path).read_bytes()
    for enc in ("utf-8-sig", "cp932", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            pass
    else:
        raise ValueError("Cannot decode database")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames:
        reader.fieldnames = [x.strip().removeprefix("//") for x in reader.fieldnames]
    return list(reader)


def directory(path_or_bytes):
    if isinstance(path_or_bytes, bytes):
        raw = path_or_bytes
        size = len(raw)
        head = raw
    else:
        path = Path(path_or_bytes)
        size = path.stat().st_size
        with path.open("rb") as f:
            first = f.read(4)
            if len(first) != 4:
                raise ValueError("Truncated DAT header")
            count, reserved = struct.unpack("<HH", first)
            head = first + f.read(max(0, count - 1) * 36)
    if len(head) < 4:
        raise ValueError("Truncated DAT header")
    count, reserved = struct.unpack_from("<HH", head)
    end = 4 + (count - 1) * 36
    if count < 2 or reserved or end > len(head) or end > size:
        raise ValueError("Invalid DAT table")
    entries = []
    for i in range(count - 1):
        p = 4 + 36 * i
        start = struct.unpack_from("<I", head, p)[0]
        stop = struct.unpack_from("<I", head, p + 36)[0] if i + 1 < count - 1 else size
        name = head[p+4:p+36].split(b"\0", 1)[0].decode("cp949", "replace")
        if not name or not end <= start <= stop <= size:
            raise ValueError("Invalid DAT entry")
        entries.append((name, start, stop))
    return entries


@dataclass(frozen=True)
class DatabaseMember:
    archive: Path
    member: str

    def read_bytes(self):
        with zipfile.ZipFile(self.archive) as z:
            return z.read(self.member)


def database_sources(path):
    """Locate user-owned Bifrost definitions in an extracted folder or ZIP."""
    path = Path(path)
    names = {"itemdb.txt": "itemdb", "mobdb.txt": "mobdb", "npclist.txt": "npcdb",
             "skilldb.txt": "skilldb", "skillvisualdb.txt": "skillvisual", "skillicons.txt": "skillicons"}
    result = {key: [] for key in names.values()}
    if path.is_dir():
        candidates = [p for filename in ("ItemDB.txt", "MobDB.txt", "NpcList.txt", "SkillDB.txt", "SkillVisualDB.txt", "SkillIcons.txt") for p in path.rglob(filename)]
        for p in sorted(candidates, key=lambda p: ("/worlds/main/" not in p.as_posix().lower(), str(p))):
            result[names[p.name.lower()]].append(p)
    elif path.is_file() and path.suffix.lower() == ".zip":
        # Some Bifrost releases use Windows separators in ZIP member names.
        # Normalize for matching/sorting only; ZipFile.read needs the exact member.
        def normalized(name):
            return name.replace("\\", "/").lower()
        with zipfile.ZipFile(path) as z:
            members = sorted(z.namelist(), key=lambda n: ("/worlds/main/" not in normalized(n), normalized(n), n))
        for name in members:
            logical = normalized(name)
            base = logical.rsplit("/", 1)[-1]
            if base in names and "/data/definitions/" in logical:
                result[names[base]].append(DatabaseMember(path, name))
    else:
        raise ValueError("BifrostフォルダまたはZIPを指定してください。")
    return result


def search_key(text):
    text = unicodedata.normalize("NFKC", str(text)).casefold()
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


@dataclass(frozen=True)
class Entry:
    label: str
    key: str
    path: Path
    member: str = ""
    entry: str = ""
    start: int = 0
    stop: int = 0
    index: int = 0
    tint: tuple = (255, 0, 255)


def discover(root, include_bifrost=True):
    root = Path(root)
    if not root.is_dir():
        raise ValueError("Asgard folder does not exist")
    found = {"icons": [], "monsters": [], "effects": [], "itemdb": [], "mobdb": [], "graphs": [], "bifrost": [], "npcdb": [], "skilldb": [], "skillvisual": [], "skillicons": [], "sounds": [], "humans": [], "heads": []}
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.lower() not in ("asgardexports", "local_data"))
        for name in sorted(files):
            p, n = Path(folder) / name, name.lower()
            if re.fullmatch(r"sound\d+\.dat", n):
                found["sounds"].append(p)
            elif re.fullmatch(r"[mw]b\d+\.dat", n):
                found["humans"].append(p)
            elif re.fullmatch(r"[mw]h\d+\.dat", n):
                found["heads"].append(p)
            elif n == "icon.dat":
                found["icons"].append(p)
            elif re.fullmatch(r"monster\d+(?:\s*\(\d+\))?\.dat", n):
                found["monsters"].append(p)
            elif re.fullmatch(r"effect\d+\.dat", n) or n == "effectdat.zip":
                found["effects"].append(p)
            elif include_bifrost and re.fullmatch(r"bifrost.*\.zip", n):
                found["bifrost"].append(p)
            elif n == "itemdb.txt":
                found["itemdb"].append(p)
            elif n == "npclist.txt":
                found["npcdb"].append(p)
            elif n == "skilldb.txt":
                found["skilldb"].append(p)
            elif n == "skillvisualdb.txt":
                found["skillvisual"].append(p)
            elif n == "skillicons.txt":
                found["skillicons"].append(p)
            elif n == "mobdb.txt":
                found["mobdb"].append(p)
            elif n in ("effect_graphs.json", "effect_graphs_reference.json"):
                found["graphs"].append(p)
    # Also check adjacent Bifrost installations and archives by their names.
    try:
        for p in sorted(root.parent.iterdir()):
            if include_bifrost and p.name.lower().startswith("bifrost") and (p.is_dir() or p.suffix.lower() == ".zip"):
                if p not in found["bifrost"]:
                    found["bifrost"].append(p)
    except OSError:
        pass
    for p in found["bifrost"]:
        try:
            databases = database_sources(p)
            for key in databases:
                found[key].extend(databases[key])
        except (OSError, ValueError, zipfile.BadZipFile):
            continue
    return found


def monster_entries(paths, mobdb=None, warnings=None, npc_graphics=()):
    by_graphic = {}
    if mobdb:
        for row in read_table(mobdb):
            try:
                graphic = int(row["GraphicID"])
                by_graphic.setdefault(graphic, []).append(row)
            except (ValueError, KeyError, TypeError):
                continue
    result = []
    for path in paths:
        try:
            entries = directory(path)
        except (OSError, ValueError, struct.error) as exc:
            if warnings is None:
                raise
            warnings.append(f"{path}: {exc}")
            continue
        for name, start, stop in entries:
            if not name.lower().endswith(".ypf"):
                continue
            m = re.match(r"M_(\d+)_(\d+)(?:_|\.)", name, re.I)
            # This mapping is a candidate based on observed M_bank_slot naming.
            graphic = 0x4000 + int(m[1]) * 10 + int(m[2]) if m and int(m[2]) < 10 else None
            rows = by_graphic.get(graphic, [])
            if not rows and graphic in npc_graphics:
                continue
            if not rows:
                result.append(Entry(f"未命名 MOB [{graphic if graphic is not None else (m[0] if m else Path(name).stem.split('_')[0])}]", str(graphic) if graphic is not None else name, path,
                                    entry=name, start=start, stop=stop))
            for row in rows:
                label = row.get("Name") or ""
                key = row.get("MobKey") or str(graphic)
                try:
                    tint = tuple(int(row.get("Color" + c, default)) for c, default in zip("RGB", (255, 0, 255)))
                    if not all(0 <= v <= 255 for v in tint):
                        tint = (255, 0, 255)
                except (ValueError, TypeError):
                    tint = (255, 0, 255)
                if not label or re.search(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]", label):
                    label = "未命名 MOB"
                result.append(Entry(f"{label}  [{graphic}]", key, path, entry=name, start=start, stop=stop, tint=tint))
    return result


def npc_entries(paths, npcdb):
    if not npcdb:
        return []
    by_graphic = {}
    for row in read_table(npcdb):
        try:
            graphic = int(row["グラフィックID"])
            key = row.get("NpcKey") or f"npc_{graphic}_{len(by_graphic.get(graphic, []))}"
            name = row.get("NPC名") or "未命名 NPC"
            by_graphic.setdefault(graphic, {})[key] = (name, row.get("マップ名", ""))
        except (KeyError, ValueError, TypeError):
            continue
    result = []
    for path in paths:
        try:
            entries = directory(path)
        except (OSError, ValueError, struct.error):
            continue
        for filename, start, stop in entries:
            m = re.match(r"M_(\d+)_(\d+)(?:_|\.)", filename, re.I)
            if not m or int(m[2]) >= 10 or not filename.lower().endswith(".ypf"):
                continue
            graphic = 0x4000 + int(m[1])*10 + int(m[2])
            for key, (name, map_name) in by_graphic.get(graphic, {}).items():
                label = f"{name} [{graphic}]" + (f" / {map_name}" if map_name else "")
                result.append(Entry(label, key, path, entry=filename, start=start, stop=stop))
    return result


def npc_graphic_ids(npcdb):
    result = set()
    if npcdb:
        for row in read_table(npcdb):
            try:
                result.add(int(row["グラフィックID"]))
            except (KeyError, ValueError, TypeError):
                pass
    return result


@dataclass(frozen=True)
class MobGroup:
    label: str
    variants: tuple


def group_monsters(entries):
    """Group byte-identical YPFs; retain each DB row and its tint for export."""
    hashes, groups = {}, {}
    for entry in entries:
        location = (entry.path, entry.start, entry.stop)
        if location not in hashes:
            with entry.path.open("rb") as stream:
                stream.seek(entry.start)
                remaining = entry.stop - entry.start
                digest = hashlib.sha256()
                while remaining:
                    chunk = stream.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ValueError("MOBデータが途中で終了しています。")
                    digest.update(chunk)
                    remaining -= len(chunk)
            hashes[location] = digest.digest()
        groups.setdefault(hashes[location], []).append(entry)
    result = []
    for variants in groups.values():
        first = next((e for e in variants if not e.label.startswith("未命名")), variants[0])
        variants = [first] + [e for e in variants if e is not first]
        result.append(MobGroup(first.label + (f" ほか{len(variants)-1}件" if len(variants) > 1 else ""),
                               tuple(variants)))
    return result


def group_items(entries):
    groups = {}
    for entry in entries:
        groups.setdefault((entry.path, entry.index), []).append(entry)
    return [MobGroup(v[0].label + (f" ほか{len(v)-1}件" if len(v)>1 else ""), tuple(v))
            for v in groups.values()]


def variant_labels(group):
    labels = []
    for i, entry in enumerate(group.variants):
        key = entry.key
        if re.search(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]", key):
            key = f"候補 {i+1}"
        labels.append(f"{entry.label}  /  {key}")
    return labels


def export_mob_actions(entry, folder, fmt, scale=1, tint=None):
    """Write each available action into a new local directory without overwriting."""
    from export_equipment_pngs import safe_component, truncate_units
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    prefix = truncate_units(safe_component(entry.key), 48) or "mob"
    output = Path(tempfile.mkdtemp(prefix=prefix + "_", dir=folder))
    results = []
    for action in available_actions(entry):
        try:
            images, durations = preview_motion(entry, action)
            if tint:
                images = reference_tint(images, tint)
            target = output / f"action_{action:03d}.{fmt.lower()}"
            save_selection(images, durations, target, scale, fmt=fmt)
            results.append({"action": action, "file": target.name, "duration_ms": sum(durations), "status": "ok"})
        except Exception as exc:
            results.append({"action": action, "status": "error", "error": str(exc)})
    (output / "actions.json").write_text(json.dumps({"mob_key": entry.key, "source": entry.entry,
        "format": fmt, "actions": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    return output, results


def item_entries(icon, itemdb=None):
    if itemdb:
        result = []
        for row in read_items(itemdb if hasattr(itemdb, "read_bytes") else Path(itemdb)):
            try:
                index = int(row["IconTile"]) & 0x7fff
                tint = tuple(int(row[k]) for k in ("ColorR", "ColorG", "ColorB"))
                if not all(0 <= x <= 255 for x in tint):
                    continue
                key = row["MetaKey"]
                result.append(Entry(row["Name"], key, Path(icon), index=index, tint=tint))
            except (KeyError, ValueError, TypeError):
                continue
        return result
    bank = IconBank(Path(icon).read_bytes())
    sets = bank.entries.get("pitem.ko.ypf", (None, [], None, None))[1]
    return [Entry(f"装備欄 #{i}", str(i), Path(icon), index=i) for i, (frames, _) in enumerate(sets) if frames]


def effect_banks(paths):
    result = []
    for path in paths:
        path = Path(path)
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as z:
                for name in z.namelist():
                    m = re.fullmatch(r"(?:.*/)?Effect(\d+)\.dat", name, re.I)
                    if m:
                        n = int(m[1])
                        result.append(Entry(f"Effect{n}.dat", str(n), path, member=name, index=n))
        else:
            m = re.fullmatch(r"Effect(\d+)\.dat", path.name, re.I)
            if m:
                n = int(m[1])
                result.append(Entry(path.name, str(n), path, index=n))
    return sorted(result, key=lambda e: (e.index, str(e.path)))


@lru_cache(maxsize=2)
def load_ypf(entry):
    if entry.member:
        with zipfile.ZipFile(entry.path) as z:
            raw = z.read(entry.member)
    else:
        with entry.path.open("rb") as f:
            if entry.stop:
                f.seek(entry.start)
                raw = f.read(entry.stop - entry.start)
            else:
                raw = f.read()
    if entry.member or not entry.stop:
        entries = directory(raw)
        expected = f"effect{entry.index:02d}.ypf"
        match = next(((n, s, e) for n, s, e in entries if n.lower() == expected), None)
        if match is None:
            raise ValueError("Effect bank YPF not found")
        _, start, stop = match
        raw = raw[start:stop]
    sets, pos, palette = parse_ypf(raw)
    return raw, sets, pos, palette


def visual_ids(bank):
    _, sets, _, _ = load_ypf(bank)
    return [bank.index * 1000 + i for i, (frames, actions) in enumerate(sets) if frames or any(actions)]


def preferred_action(actions, category):
    if not actions:
        return None
    return 34 if 34 in actions else actions[0]


def available_actions(entry, visual=None):
    _, sets, _, _ = load_ypf(entry)
    if visual is not None:
        index = visual - entry.index * 1000
        if not 0 <= index < len(sets):
            raise ValueError("Visual ID outside bank")
        sets = [sets[index]]
    from export_equipment_pngs import action_bounds
    active = [(frames, actions) for frames, actions in sets if frames]
    result = []
    for i in range(max((len(a) for _, a in active), default=0)):
        if any(i >= len(a) or not a[i] for _, a in active):
            continue
        timeline = active[0][1][i]
        if any(a[i] != timeline for _, a in active[1:]):
            continue
        if any(f >= len(frames) for f, _ in timeline for frames, _ in active):
            continue
        if action_bounds([(frames, []) for frames, _ in active], [f for f, _ in timeline]):
            result.append(i)
    return result


@lru_cache(maxsize=1)
def icon_bank(path):
    return IconBank(Path(path).read_bytes())


def preview_item(entry, view="equip", mask=True, tint=None):
    return [icon_bank(entry.path).render(view, entry.index, (tint or entry.tint) if mask else (255, 0, 255))], [100]


def preview_motion(entry, action, visual=None):
    raw, sets, pos, palette = load_ypf(entry)
    if visual is not None:
        i = visual - entry.index * 1000
        if not 0 <= i < len(sets):
            raise ValueError("Visual ID outside bank")
        sets = [sets[i]]
    images, durations, _, _ = render_action(raw, sets, pos, palette, action, "layers", 100)
    if not images:
        raise ValueError("No frames for action")
    return images, durations


@lru_cache(maxsize=1)
def reference_graphs():
    path = Path(__file__).with_name("effect_reference_index.json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def simple_effect_graph(raw):
    """Decode the observed v9 root/visual pairs followed by one sound node."""
    if len(raw) < 1984 or (len(raw) - 11) % 1973:
        return None
    pairs = (len(raw) - 11) // 1973
    if not 1 <= pairs <= 100:
        return None
    version, count = struct.unpack_from("<IH", raw)
    if version != 9 or count != pairs * 2 + 1:
        return None
    elements = []
    for i in range(pairs):
        root = 6 + i * 1973
        visual = root + 6
        kind, links, target, weight = struct.unpack_from("<BHHB", raw, root)
        if (kind != 0 or links != 1 or target >= count or raw[visual] not in (0, 1)
                or raw[visual+1:visual+5] != bytes.fromhex("01000100")
                or raw[visual+1958:visual+1967] != bytes(9)):
            return None
        elements.extend([
            {"index": i*2, "type": 0, "linked": [{"target": target, "weight": weight}], "creates": i*2+1},
            {"index": i*2+1, "type": 2, "data_id": struct.unpack_from("<H", raw, visual+54)[0],
             "duration_ms": struct.unpack_from("<H", raw, visual+57)[0], "created": []}])
    end = 6 + pairs * 1973
    if raw[end:end+3] != bytes.fromhex("070000"):
        return None
    elements.append({"index": pairs*2, "type": 7, "linked": [],
                     "sound_id": struct.unpack_from("<H", raw, end+3)[0]})
    return {"version": 9, "start": 0, "elements": elements}


def effect_raw(paths, effect_id):
    """Read one unambiguous .eff payload from DAT or ZIP."""
    from contextlib import ExitStack
    target = f"effect{effect_id:05d}.eff"
    matches = []
    for path in map(Path, paths):
        with ExitStack() as stack:
            if path.suffix.lower() == ".zip":
                archive = stack.enter_context(zipfile.ZipFile(path))
                members = [n for n in archive.namelist() if re.fullmatch(r"(?:.*/)?Effect\d+\.dat", n, re.I)]
                streams = ((lambda n=n: archive.open(n)) for n in members)
            else:
                streams = [lambda: path.open("rb")]
            for opener in streams:
                with opener() as stream:
                    head = stream.read(4)
                    if len(head) != 4:
                        continue
                    count, reserved = struct.unpack("<HH", head)
                    if count < 2 or reserved:
                        continue
                    table = stream.read((count - 1) * 36)
                    for i in range(count - 1):
                        pos = i * 36
                        name = table[pos+4:pos+36].split(b"\0", 1)[0].decode("ascii", "ignore")
                        if name.lower() != target:
                            continue
                        start = struct.unpack_from("<I", table, pos)[0]
                        stop = struct.unpack_from("<I", table, pos+36)[0] if i+1 < count-1 else None
                        stream.seek(start)
                        raw = stream.read(stop-start if stop is not None else -1)
                        matches.append(raw)
                        break
    if not matches:
        raise ValueError("このEffect IDの定義が選択フォルダにありません。")
    if any(raw != matches[0] for raw in matches[1:]):
        raise ValueError("同じEffect IDに異なる定義があります。DATの重複を確認してください。")
    return matches[0]


def effect_definition(paths, effect_id):
    """Read the requested .eff from a DAT or ZIP and verify reference metadata."""
    raw = effect_raw(paths, effect_id)
    # Version 7 sound-only records contain a type byte, link count and sound ID.
    if len(raw) == 11 and struct.unpack_from("<IH", raw) == (7, 1) and raw[6:9] == b"\x07\x00\x00":
        return None, "音声のみのEffectです。表示する画像はありません。"
    simple = simple_effect_graph(raw)
    if simple is not None:
        return simple, ""
    record = reference_graphs().get(str(effect_id))
    if record and hashlib.sha256(raw).hexdigest() == record["sha256"]:
        return record["graph"], ""
    return None, "この定義の合成情報は未確認です。Visual IDから個別の画像を確認できます。"


def effect_graph_preview(effect_sources, graphs, effect_id, with_bounds=False):
    with tempfile.TemporaryDirectory() as temp:
        graph_data = graphs
        report = export_graphs(effect_sources, graph_data, [effect_id], Path(temp),
                               {"apng"}, False, 100)
        item = report["effects"][0]
        if item["status"] != "preview":
            raise ValueError(item.get("error", "Effect preview failed"))
        with Image.open(Path(temp) / f"effect_{effect_id:05d}" / "preview.png") as im:
            images, durations = [], []
            for i in range(getattr(im, "n_frames", 1)):
                im.seek(i)
                images.append(im.convert("RGBA"))
                durations.append(max(1, round(im.info.get("duration", 100))))
        return (images, durations, tuple(item["bounds"])) if with_bounds else (images, durations)


def save_selection(images, durations, target, scale=1, upscale=None, fmt=None):
    from export_dat_animations import scale_animation, save_video, gif_frame
    if upscale is None:
        from pixel_upscale import preferred_method
        upscale = preferred_method() if scale > 1 else "nearest"
    target = Path(target)
    if not images or len(images) != len(durations):
        raise ValueError("画像と再生時間が必要です。")
    if fmt is not None:
        fmt = fmt.lower()
        if fmt not in ("png", "gif", "mp4") or target.suffix.lower() != "." + fmt:
            raise ValueError("選択形式と保存拡張子を一致させてください。")
        if fmt == "png":
            scale_animation([images[0]], scale, upscale)[0].save(target, format="PNG")
            return
        frames = scale_animation(images, scale, upscale)
        if fmt == "mp4":
            save_video(frames, durations, target)
        else:
            palette_frames = [gif_frame(im) for im in frames]
            palette_frames[0].save(target, format="GIF", save_all=True, append_images=palette_frames[1:],
                duration=[max(10, round(t / 10) * 10) for t in durations], loop=0,
                transparency=255, disposal=2, optimize=False)
        return
    # Backward-compatible PNG/APNG mode for existing callers.
    if target.suffix.lower() != ".png":
        raise ValueError("Choose a .png file (animated selections use APNG)")
    frames = scale_animation(images, scale, upscale)
    if len(frames) == 1:
        frames[0].save(target, format="PNG")
    else:
        frames[0].save(target, format="PNG", save_all=True, append_images=frames[1:],
                       duration=durations, loop=0, disposal=0, blend=0)


def reference_tint(images, rgb):
    """Optional whole-image preview tint, explicitly approximate for mobs/effects."""
    overlay = Image.new("RGB", (1, 1), rgb)
    result = []
    for image in images:
        rgb_image = ImageChops.multiply(image.convert("RGB"), overlay.resize(image.size))
        rgb_image.putalpha(image.getchannel("A"))
        result.append(rgb_image)
    return result


def effect_ids(paths):
    """Read only DAT tables to discover Effect IDs; graph decoding is separate."""
    ids = set()
    def read_names(stream):
        head = stream.read(4)
        if len(head) != 4:
            return
        count, reserved = struct.unpack("<HH", head)
        if count < 2 or reserved:
            return
        table = stream.read((count - 1) * 36)
        for offset in range(0, len(table) - 35, 36):
            name = table[offset+4:offset+36].split(b"\0", 1)[0].decode("ascii", "ignore")
            match = re.fullmatch(r"Effect(\d+)\.eff", name, re.I)
            if match:
                ids.add(int(match[1]))
    for path in map(Path, paths):
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as z:
                for name in z.namelist():
                    if re.fullmatch(r"(?:.*/)?Effect\d+\.dat", name, re.I):
                        with z.open(name) as stream:
                            read_names(stream)
        else:
            with path.open("rb") as stream:
                read_names(stream)
    return sorted(ids)
