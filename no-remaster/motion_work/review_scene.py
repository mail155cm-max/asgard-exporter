"""Optional read-only PR53 review manifest rendering, separate from game timing."""
import hashlib
import json
from pathlib import Path

from PIL import Image

ROLES = ("CastEffect", "CasterEffect", "AttackEffect", "TargetEffect")
MAX_TIME = 10000
MAX_OFFSET = 1000


def _integer(value, minimum, maximum, label, optional=False):
    if optional and value is None:
        return None
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"レビューJSON: {label} が範囲外です")
    return value


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_review(path, skill, files):
    """Require both current DB selectors to use the exact same source ZIP."""
    db = [next(iter(files.get(key, [])), None) for key in ("skilldb", "skillvisual")]
    archives = [getattr(item, "archive", None) for item in db]
    if not all(archives) or Path(archives[0]).resolve() != Path(archives[1]).resolve():
        raise ValueError("レビューJSONは元のBifrost ZIPと同時に指定してください")
    with Path(path).open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("レビューJSONが大きすぎます")
    value = json.loads(raw)
    return validate_review(value, skill, _sha256(archives[0]))


def validate_review(value, skill, source_sha256):
    if not isinstance(value, dict) or value.get("schema") != "bifrost-effect-review-v1":
        raise ValueError("対応するレビューJSON形式ではありません")
    if value.get("source_sha256") != source_sha256:
        raise ValueError("レビューJSONとBifrost ZIPのSHA256が一致しません")
    if value.get("skill_key") != skill.key or value.get("db_edits_applied") is not False:
        raise ValueError("レビューJSONのスキルまたは未適用状態が一致しません")
    rows = value.get("manual_preview_events")
    if not isinstance(rows, list) or len(rows) > len(ROLES):
        raise ValueError("レビューJSON: 演出一覧が不正です")
    expected = {role: int(skill.values.get(role) or 0) for role in ROLES if int(skill.values.get(role) or 0) > 0}
    events = {}
    omitted = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("レビューJSON: 演出行が不正です")
        role = row.get("role")
        if not isinstance(role, str) or role not in expected or role in events or role in omitted or type(row.get("effect_id")) is not int or row["effect_id"] != expected[role]:
            raise ValueError("レビューJSON: 演出役割・ID不一致/重複")
        start = _integer(row.get("start_ms"), 0, MAX_TIME, "開始ms", True)
        depth = _integer(row.get("depth"), -1000, 1000, "深度", True)
        x = _integer(row.get("offset_x"), -MAX_OFFSET, MAX_OFFSET, "X", True)
        y = _integer(row.get("offset_y"), -MAX_OFFSET, MAX_OFFSET, "Y", True)
        duration = _integer(row.get("duration_ms"), 0, 600000, "DB duration", True)
        if row.get("end_ms") != (start + duration if start is not None and duration is not None else None):
            raise ValueError("レビューJSON: 開始・終了・durationが不整合")
        if start is None or depth is None:
            omitted.append(role)
            continue
        if row.get("start_source") != "manual_preview_only" or row.get("placement_source") != "manual_preview_only":
            raise ValueError("レビューJSON: 手動指定ではありません")
        events[role] = {"start_ms": start, "depth": depth, "offset_x": x or 0,
                        "offset_y": y or 0, "duration_ms": duration}
    if set(expected) != set(events) | set(omitted):
        raise ValueError("レビューJSON: 現在の演出一覧が不一致")
    if not events:
        raise ValueError("レビューJSON: 開始msと深度を両方指定した演出がありません")
    markers = [_integer(value.get(k), 0, 610000, k, True) for k in (
        "around_hit_resolution_marker_ms", "candidate_around_hit_resolution_marker_ms")]
    # Markers are display-only, never used for target sprites/actors/sounds.
    info = ["レビュー専用・DB未適用",
            "深度<0は人体の背面、>=0は人体の前面（手動）",
            "音声と飛翔は無効・人体の発動/着弾は手入力"]
    if omitted:
        info.append("開始又は深度未指定のため描画しない: " + ", ".join(omitted))
    if markers[0] is not None:
        info.append(f"DB着弾解決マーカー {markers[0]}→{markers[1]}ms（JSON記載の参考値、表示時刻ではない）")
    return events, info


def compose_review(caster_idle, caster_action, target_idle, target_action, effects,
                   cast_ms, hit_ms, distance, caster_cast, review):
    """Use original effect frames/durations. Explicit offsets, onset and z-order only."""
    if not 0 <= cast_ms <= MAX_TIME or not 0 <= hit_ms <= MAX_TIME or not -MAX_OFFSET <= distance <= MAX_OFFSET:
        raise ValueError("時間または距離が範囲外です")
    events, info = review
    info = list(info)
    hit = cast_ms + hit_ms
    layers = []
    boxes = []
    def box(track, x=0, y=0):
        if track:
            l,t,r,b = track.bounds
            boxes.append((l+x,t+y,r+x,b+y))
    for track in (caster_idle, caster_action, caster_cast):
        box(track)
    for track in (target_idle,target_action):
        box(track,distance)
    for role, track in effects:
        if role not in events:
            continue
        e = events[role]
        x = e["offset_x"] + (distance if role == "TargetEffect" else 0)
        y = e["offset_y"]
        box(track,x,y)
        duration = sum(track.durations)
        layers.append((role, track, e, x, y))
        if e["duration_ms"] is None:
            info.append(f"{role}: DB duration未確認・素材{duration}ms")
        elif e["duration_ms"] != duration:
            info.append(f"{role}: DB {e['duration_ms']}ms / 素材 {duration}ms（リタイムなし）")
    missing = set(events) - {role for role, *_ in layers}
    if missing:
        info.append("実素材未解決: " + ", ".join(sorted(missing)))
    if not layers:
        raise ValueError("レビューJSONに一致する描画可能な実素材がありません")
    layers.sort(key=lambda item:(item[2]["depth"],ROLES.index(item[0])))
    l,t,r,b = min(x[0] for x in boxes)-8,min(x[1] for x in boxes)-8,max(x[2] for x in boxes)+8,max(x[3] for x in boxes)+8
    end = max(800, cast_ms + (sum(caster_action.durations) if caster_action else 0),
              hit + (sum(target_action.durations) if target_action else 0),
              *[e["start_ms"] + sum(track.durations) for _, track, e, _, _ in layers])
    if end > 30000:
        raise ValueError("合成時間が上限を超えます")
    ticks = set(range(0,end,100)) | {end,cast_ms,hit}
    for track, start in [(caster_cast,0),(caster_action,cast_ms),(target_action,hit)] + [(tr,e["start_ms"]) for _,tr,e,_,_ in layers]:
        if track:
            ticks.add(start)
            for duration in track.durations:
                start += duration
                if start <= end:
                    ticks.add(start)
    ticks = sorted(x for x in ticks if 0 <= x <= end)
    if len(ticks) > 401 or (r-l)*(b-t)*(len(ticks)-1) > 16_000_000:
        raise ValueError("合成時間または画像サイズがレビュー用メモリ上限を超えます")
    def paste(canvas, track, age, x=0, y=0, loop=False):
        if track and age >= 0:
            image = track.at(age,loop)
            if image is not None:
                canvas.alpha_composite(image,(track.bounds[0]+x-l,track.bounds[1]+y-t))
    def draw_layers(canvas, start, behind):
        for role, track, e, x, y in layers:
            if (e["depth"] < 0) == behind:
                paste(canvas,track,start-e["start_ms"],x,y)
    frames,times = [],[]
    for start,stop in zip(ticks,ticks[1:]):
        canvas = Image.new("RGBA",(r-l,b-t))
        draw_layers(canvas,start,True)
        if caster_cast and start < cast_ms:
            paste(canvas,caster_cast,start,loop=True)
        elif caster_action and 0 <= start-cast_ms < sum(caster_action.durations):
            paste(canvas,caster_action,start-cast_ms)
        else:
            paste(canvas,caster_idle,start,loop=True)
        if target_action and 0 <= start-hit < sum(target_action.durations):
            paste(canvas,target_action,start-hit,distance)
        else:
            paste(canvas,target_idle,start,distance,loop=True)
        draw_layers(canvas,start,False)
        frames.append(canvas)
        times.append(stop-start)
    return frames,times,info
