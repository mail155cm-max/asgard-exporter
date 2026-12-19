"""Join a Bifrost ItemDB and a local Human DAT inventory without copying assets.

Usage: python build_equipment_catalog.py ItemDB.txt human_dat_inventory.csv output.csv
File-name matches are candidates, not verified client selection rules.
"""

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path


# EquipPart classes are inferred from ItemDB names and available Human families.
# The part 17, tile 20000 headwear case has also been decoded as an image sample.
PARTS = {
    1: ("weapon", "w"), 18: ("weapon_cosmetic", "w"),
    3: ("shield", "s"), 19: ("shield_cosmetic", "s"),
    2: ("body", None), 20: ("body_cosmetic", None),
    4: ("head", None), 17: ("head_cosmetic", None),
}
SEX_PREFIX = {"body": {"1": "mb", "2": "wb"},
              "head": {"1": "mh", "2": "wh"}}
FIELDS = ["MetaKey", "Name", "EquipPart", "EquipTile", "AllowedUserType", "AllowedClassIds",
          "BodyIncludesHead", "HeadUsesHair", "category", "sex", "dat_candidate",
          "dat_sha256", "dat_size", "action_count", "nonempty", "inventory_status",
          "mapping_evidence"]


def candidates(part, user_type, tile):
    category, prefix = PARTS[part]
    if prefix:
        return [("common", f"{prefix}{tile:03d}.dat")]
    family = "body" if category.startswith("body") else "head"
    prefixes = SEX_PREFIX[family]
    # 0 is unspecified in the DB; retain both possibilities for local lookup.
    if user_type == "0":
        return [(sex, f"{pre}{tile:03d}.dat") for sex, pre in prefixes.items()]
    if user_type not in prefixes:
        return [("unresolved", "")]
    return [(user_type, f"{prefixes[user_type]}{tile:03d}.dat")]


def build(item_db, inventory_csv, output_csv):
    item_db, inventory_csv, output_csv = map(Path, (item_db, inventory_csv, output_csv))
    with item_db.open(encoding="utf-8-sig", newline="") as f:
        items = list(csv.DictReader(f))
    with inventory_csv.open(encoding="utf-8-sig", newline="") as f:
        inventory_rows = list(csv.DictReader(f))
    inventory = {row["file"].lower(): row for row in inventory_rows}
    if len(inventory) != len(inventory_rows):
        raise ValueError("duplicate DAT filename in inventory")
    required = {"//MetaKey", "Name", "EquipPart", "EquipTile", "AllowedUserType", "AllowedClassIds",
                "BodyIncludesHead", "HeadUsesHair"}
    if not items or not required.issubset(items[0]):
        raise ValueError("ItemDB lacks required columns")
    if not inventory_rows or not {"file", "sha256", "error"}.issubset(inventory_rows[0]):
        raise ValueError("inventory lacks required columns")

    records = []
    excluded_nonhuman = 0
    for item in items:
        try:
            part, tile = int(item["EquipPart"]), int(item["EquipTile"])
        except ValueError:
            continue
        if part not in PARTS:
            continue
        transparent_hair = part == 17 and tile == 0 and item["HeadUsesHair"] == "1"
        if tile <= 0 and not transparent_hair:
            continue
        if item["AllowedUserType"] == "4":
            excluded_nonhuman += 1
            continue
        category = PARTS[part][0]
        matches = ([(item["AllowedUserType"], "")] if transparent_hair
                   else candidates(part, item["AllowedUserType"], tile))
        for sex, filename in matches:
            row = inventory.get(filename.lower()) if filename else None
            status = ("no_dat_hair_visible" if transparent_hair
                      else "unresolved_gender" if not filename else "not_in_inventory" if row is None
                      else "inventory_parse_error" if row["error"] else "inventory_present")
            records.append({
                "MetaKey": item["//MetaKey"],
                **{k: item[k] for k in ("Name", "EquipPart", "EquipTile", "AllowedUserType",
                                      "AllowedClassIds", "BodyIncludesHead", "HeadUsesHair")},
                "category": category, "sex": sex, "dat_candidate": filename,
                "dat_sha256": row["sha256"] if row else "",
                "dat_size": row["size"] if row else "",
                "action_count": row["action_count"] if row else "",
                "nonempty": row["nonempty"] if row else "",
                "inventory_status": status,
                "mapping_evidence": ("ItemDB_transparent_hair_item_no_DAT" if transparent_hair
                                     else "filename_tile_candidate_unverified_client"),
            })
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, FIELDS)
        writer.writeheader()
        writer.writerows(records)
    summary = {
        "status": "candidate_mapping_not_verified_client_selection",
        "item_db_sha256": hashlib.sha256(item_db.read_bytes()).hexdigest(),
        "inventory_sha256": hashlib.sha256(inventory_csv.read_bytes()).hexdigest(),
        "item_rows": len(items), "candidate_rows": len(records),
        "excluded_allowed_user_type_4": excluded_nonhuman,
        "unique_item_keys": len({r["MetaKey"] for r in records}),
        "statuses": dict(Counter(r["inventory_status"] for r in records)),
        "categories": dict(Counter(r["category"] for r in records)),
        "output": output_csv.name,
    }
    output_csv.with_suffix(".summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("item_db", type=Path)
    parser.add_argument("inventory_csv", type=Path)
    parser.add_argument("output_csv", type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.item_db, args.inventory_csv, args.output_csv),
                     ensure_ascii=False, indent=2))
