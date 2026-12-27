"""Local skill visual definitions and client sound resources."""
from dataclasses import dataclass
from pathlib import Path
import re

from asset_browser import Entry, directory, read_table

PHASES = (("詠唱モーション", "CastMotion"), ("詠唱エフェクト", "CastEffect"),
          ("使用者モーション", "CasterMotion"), ("使用者エフェクト", "CasterEffect"),
          ("攻撃エフェクト", "AttackEffect"), ("対象モーション", "TargetMotion"),
          ("命中エフェクト", "TargetEffect"), ("命中サウンド", "TargetSound"))



@dataclass(frozen=True)
class Skill:
    key: str
    name: str
    values: dict
    casting_time_ms: int | None = None


def skill_records(skilldb, visualdb):
    if not skilldb or not visualdb:
        return []
    visuals = {r.get("SkillKey"): r for r in read_table(visualdb) if r.get("SkillKey")}
    result = []
    for row in read_table(skilldb):
        key = row.get("SkillKey")
        if key and key in visuals:
            # SkillDB stores CastingTime in milliseconds. Keep it separate from
            # SkillVisualDB's EffectApplicationDelayMilliseconds (server effect timing).
            try:
                cast = int(row.get("CastingTime", ""))
                if not 0 <= cast <= 10000:
                    cast = None
            except (TypeError, ValueError):
                cast = None
            result.append(Skill(key, row.get("Name") or key, visuals[key], cast))
    return result


def preview_cast_default(skill):
    """Return the bounded DB-based preview default and its visible provenance."""
    if skill.casting_time_ms is None:
        return 0, "SkillDBの詠唱時間が未取得・範囲外のため仮0ms"
    return skill.casting_time_ms, f"SkillDB.CastingTime {skill.casting_time_ms}ms（初期値）"


def visual_number(skill, field):
    try:
        n = int(skill.values.get(field) or 0)
        return n if n > 0 else None
    except (ValueError, TypeError):
        return None


def human_entry(path):
    path = Path(path)
    entries = directory(path)
    match = next(((n, s, e) for n, s, e in entries if n.lower().endswith(".ypf")), None)
    if not match:
        raise ValueError("人体DATにYPFがありません。")
    n, start, stop = match
    return Entry(path.name, path.stem, path, entry=n, start=start, stop=stop)


def sound_wave(paths, sound_id):
    """Sound ID uses bank*1000 + zero-based DAT directory index."""
    bank, index = divmod(int(sound_id), 1000)
    if index == 0:
        raise ValueError("音声なし、または無効なSound IDです。")
    candidates = [Path(p) for p in paths if (m := re.fullmatch(r"sound(\d+)\.dat", Path(p).name, re.I))
                  and int(m[1]) == bank]
    if not candidates:
        raise ValueError(f"Sound{bank}.dat がAsgardフォルダにありません。")
    if len(candidates) > 1:
        raise ValueError(f"Sound{bank}.dat が複数あります。重複を確認してください。")
    path = candidates[0]
    entries = directory(path)
    if index >= len(entries):
        raise ValueError("Sound IDがDATの範囲外です。")
    _, start, stop = entries[index]
    with path.open("rb") as stream:
        stream.seek(start)
        raw = stream.read(stop-start)
    if len(raw) < 12 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError("この音声エントリは対応するWAV形式ではありません。")
    return raw


def export_skill_set(skill, files, human, folder, fmt="GIF", head=None, direction=None):
    """Export independently resolved phases; never invent server timing or positions."""
    import json
    import tempfile
    from asset_browser import (available_actions, effect_definition, effect_graph_preview,
                               preview_motion, save_selection)
    from export_equipment_pngs import safe_component, truncate_units
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix=truncate_units(safe_component(skill.key), 48) + "_", dir=folder))
    records = []
    for label, field in PHASES:
        number = visual_number(skill, field)
        if number is None:
            continue
        try:
            if field == "TargetSound":
                raw = sound_wave(files.get("sounds", []), number)
                target = output / f"{field}_{number}.wav"
                target.write_bytes(raw)
            else:
                if field.endswith("Motion"):
                    if not human:
                        raise ValueError("人体DATがありません。")
                    if direction is None:
                        if number not in available_actions(human):
                            raise ValueError("選択した人体DATに対応actionがありません。")
                        frames, times = preview_motion(human, number)
                    else:
                        from human_scene import human_track, motion_action
                        track = human_track(human, head, motion_action(number, direction))
                        frames, times = track.frames, track.durations
                else:
                    graph, reason = effect_definition(files.get("effects", []), number)
                    if graph is None:
                        raise ValueError(reason)
                    frames, times = effect_graph_preview(files.get("effects", []), {str(number): graph}, number)
                target = output / f"{field}_{number}.{fmt.lower()}"
                save_selection(frames, times, target, fmt=fmt)
            records.append({"field": field, "id": number, "file": target.name, "status": "ok"})
        except (ValueError, OSError, RuntimeError, KeyError, IndexError) as exc:
            records.append({"field": field, "id": number, "status": "error", "error": str(exc)})
    for sound_id, sources in skill_sound_candidates(skill, files).items():
        if any(r["field"] == "TargetSound" and r["id"] == sound_id for r in records):
            continue
        try:
            target = output / f"EffectSound_{sound_id}.wav"
            target.write_bytes(sound_wave(files.get("sounds", []), sound_id))
            records.append({"field": "EffectSound", "id": sound_id, "sources": sources,
                            "file": target.name, "status": "ok"})
        except (ValueError, OSError) as exc:
            records.append({"field": "EffectSound", "id": sound_id, "sources": sources,
                            "status": "error", "error": str(exc)})
    (output / "skill.json").write_text(json.dumps({"key": skill.key, "name": skill.name,
        "definition": skill.values, "phases": records,
        "note": "各演出は独立出力。位置・同期は未検証。"}, ensure_ascii=False, indent=2), encoding="utf-8")
    return output, records


def skill_sound_candidates(skill, files):
    """Include explicit TargetSound and sound nodes in supported effect graphs."""
    from asset_browser import effect_definition, effect_raw
    import struct
    found = {}
    direct = visual_number(skill, "TargetSound")
    if direct:
        found.setdefault(direct, []).append("TargetSound")
    for field in ("CastEffect", "CasterEffect", "AttackEffect", "TargetEffect"):
        number = visual_number(skill, field)
        if not number:
            continue
        try:
            graph, _ = effect_definition(files.get("effects", []), number)
            if graph is None:
                raw = effect_raw(files.get("effects", []), number)
                if len(raw) == 11 and struct.unpack_from("<IH", raw) == (7, 1) and raw[6:9] == b"\x07\x00\x00":
                    sound = struct.unpack_from("<H", raw, 9)[0]
                    if sound > 0:
                        found.setdefault(sound, []).append(field)
            if graph:
                for element in graph.get("elements", []):
                    sound = element.get("sound_id")
                    if isinstance(sound, int) and sound > 0:
                        labels = found.setdefault(sound, [])
                        if field not in labels:
                            labels.append(field)
        except (ValueError, OSError):
            continue
    return found


def equipment_index(itemdb):
    """Index candidate equipment names by Human DAT filename."""
    from build_equipment_catalog import candidates
    by_file = {}
    if not itemdb:
        return by_file
    for row in read_table(itemdb):
        try:
            part, tile = int(row["EquipPart"]), int(row["EquipTile"])
            if part not in (2, 4, 17, 20) or tile <= 0:
                continue
            name = (row.get("Name") or row.get("//MetaKey") or row.get("MetaKey") or "").strip()
            key = (row.get("//MetaKey") or row.get("MetaKey") or "").strip()
            if not name:
                continue
            for _, filename in candidates(part, row.get("AllowedUserType", ""), tile):
                if filename:
                    by_file.setdefault(filename.lower(), set()).add((name, key))
        except (KeyError, ValueError, TypeError):
            continue
    return {filename: sorted(items, key=lambda item: (not any(c.isalnum() for c in item[0]), item))
            for filename, items in by_file.items()}


def equipment_choices(paths, itemdb=None, *, index=None):
    """Map readable labels to local DAT paths. Names are candidates."""
    if index is None:
        index = equipment_index(itemdb)
    choices = {}
    for path in paths:
        path = Path(path)
        names = list(dict.fromkeys(name for name, _ in index.get(path.name.lower(), [])))
        stem = path.name.lower()
        fallback = {"mb000.dat": "男性・標準素体", "wb000.dat": "女性・標準素体",
                    "mh000.dat": "男性・標準Head", "wh000.dat": "女性・標準Head"}.get(stem, path.name)
        label = (names[0] + (f" ほか{len(names)-1}件" if len(names)>1 else "")) if names else fallback
        label += f" / {path.name}"
        base = label
        number = 2
        while label in choices and choices[label] != str(path):
            label = f"{base} ({number})"
            number += 1
        choices[label] = str(path)
    return choices
