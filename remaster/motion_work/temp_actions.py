"""Compare local Midgard temp records with a Bifrost SkillVisualDB.

The observed format is zlib, a big-endian record count, length-prefixed CP932
strings, a NUL after each key, and a little-endian field count. Empty field
counts can occupy one byte. Unsupported streams are reported and skipped.
Field 0 is the display name. Value7 is tested as field index 7, a hypothesis.
"""
import argparse
import hashlib
import json
import re
import zipfile
import zlib
from collections import Counter, defaultdict
from pathlib import Path

from asset_browser import read_table

FIELDS = ("CasterMotion", "CasterEffect", "AttackEffect", "TargetEffect")
LIMIT = 64 * 1024 * 1024


def parse_temp(data):
    decoder = zlib.decompressobj()
    try:
        raw = decoder.decompress(data, LIMIT + 1)
    except zlib.error as exc:
        raise ValueError("Invalid zlib stream") from exc
    if len(raw) > LIMIT or not decoder.eof or decoder.unused_data:
        raise ValueError("Unsupported or oversized zlib stream")
    if len(raw) < 2:
        raise ValueError("Missing count")
    count, p = int.from_bytes(raw[:2], "big"), 2

    def string():
        nonlocal p
        n = shift = 0
        while True:
            if p >= len(raw) or shift > 28:
                raise ValueError("Invalid string length")
            v = raw[p]
            p += 1
            n |= (v & 127) << shift
            if v < 128:
                break
            shift += 7
        if p + n > len(raw):
            raise ValueError("Truncated string")
        try:
            value = raw[p:p+n].decode("cp932")
        except UnicodeDecodeError as exc:
            raise ValueError("Invalid CP932") from exc
        p += n
        return value

    def nul():
        nonlocal p
        if p >= len(raw) or raw[p] != 0:
            raise ValueError("Missing NUL separator")
        p += 1

    records = []
    for _ in range(count):
        key = string()
        nul()
        if p >= len(raw):
            raise ValueError("Missing field count")
        if raw[p] == 0:
            size = 0
            p += 1
        else:
            if p + 2 > len(raw):
                raise ValueError("Truncated field count")
            size = int.from_bytes(raw[p:p+2], "little")
            p += 2
        fields = []
        for i in range(size):
            fields.append(string())
            if i + 1 < size:
                nul()
        records.append({"key": key, "field_count": size, "fields": fields})
    if p != len(raw):
        raise ValueError("Trailing data")
    return records


def temp_sources(path):
    """Yield name and compressed bytes without extracting archives."""
    path = Path(path)
    pattern = re.compile(r"(?:^|/)temp[^/]*$", re.I)
    if path.is_dir():
        for p in sorted(path.rglob("*")):
            if p.is_file() and pattern.search(p.name):
                yield str(p.relative_to(path)), p.read_bytes()
    elif zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                name = info.filename.replace("\\", "/")
                if not info.is_dir() and pattern.search(name) and info.file_size <= LIMIT:
                    yield name, archive.read(info)
    else:
        yield path.name, path.read_bytes()


def compare(source, visualdb):
    visuals = {r["SkillKey"]: r for r in read_table(visualdb) if r.get("SkillKey")}
    counts = {f: {"numeric": 0, "equal": 0, "different": 0} for f in FIELDS}
    matched, exact, errors, details = set(), set(), [], []
    files = parsed = records = matched_rows = full_rows = 0
    other_matching_rows = 0
    for name, data in temp_sources(source):
        files += 1
        try:
            rows = parse_temp(data)
        except ValueError as exc:
            errors.append({"file": name, "error": str(exc)})
            continue
        parsed += 1
        records += len(rows)
        for row in rows:
            key, values = row["key"], row["fields"]
            if key not in visuals or len(values) < 11:
                continue
            # Restrict comparison to the observed 159-field skill layout.
            if row["field_count"] != 159:
                other_matching_rows += 1
                continue
            try:
                actual = [int(values[i]) for i in range(7, 11)]
                expected = [int(visuals[key].get(f) or 0) for f in FIELDS]
            except (ValueError, TypeError):
                continue
            matched_rows += 1
            matched.add(key)
            if actual == expected:
                full_rows += 1
                exact.add(key)
            for f, a, b in zip(FIELDS, actual, expected):
                counts[f]["numeric"] += 1
                counts[f]["equal" if a == b else "different"] += 1
            if actual != expected:
                details.append({"key": key, "file": name, "temp": actual, "bifrost": expected})
    return {"files": files, "parsed_files": parsed, "failed_files": len(errors),
            "records": records, "visual_keys": len(visuals), "matched_keys": len(matched),
            "matched_rows": matched_rows, "other_matching_rows": other_matching_rows,
            "all_four_equal_rows": full_rows,
            "keys_with_exact_row": len(exact), "fields": counts,
            "parse_errors": errors, "differences": details,
            "note": "Field indices 7–10 are a hypothesis; duplicates count as separate rows."}


def main():
    p = argparse.ArgumentParser(description="Compare a temp file, directory or MidgardData ZIP locally.")
    p.add_argument("temp", type=Path)
    p.add_argument("visualdb", type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--details", action="store_true", help="Include local file names and differing values")
    args = p.parse_args()
    result = compare(args.temp, args.visualdb)
    if not args.details:
        result.pop("differences")
        result.pop("parse_errors")
    if args.temp.is_file():
        result["source_sha256"] = hashlib.sha256(args.temp.read_bytes()).hexdigest()
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
