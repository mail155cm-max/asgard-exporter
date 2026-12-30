"""Human motion and approximate skill scene previews.

Motion IDs are mapped to groups of eight DAT actions as a working hypothesis.
Scene placement and timing are user-adjustable estimates.
"""
from dataclasses import dataclass
from PIL import Image
from asset_browser import load_ypf
from export_dat_animations import render_action


@dataclass
class Track:
    frames: list
    durations: list
    bounds: tuple

    def at(self, ms, loop=False):
        total = sum(self.durations)
        if not self.frames or total <= 0:
            return None
        if loop:
            ms %= total
        elif ms >= total:
            return None
        for image, duration in zip(self.frames, self.durations):
            if ms < duration:
                return image
            ms -= duration
        return None


def motion_action(motion, direction):
    if motion < 0 or direction not in range(8):
        raise ValueError("Motionまたは方向が範囲外です。")
    return motion * 8 + direction


def render_track(entry, action):
    raw, sets, pos, palette = load_ypf(entry)
    frames, times, _, bounds = render_action(raw, sets, pos, palette, action, "layers", 100)
    if not frames or not bounds:
        raise ValueError(f"DAT action {action} に描画データがありません。")
    return Track(frames, times, bounds)


def human_track(body, head, action):
    base = render_track(body, action)
    if not head:
        return base
    top = render_track(head, action)
    l = min(base.bounds[0], top.bounds[0])
    t = min(base.bounds[1], top.bounds[1])
    r = max(base.bounds[2], top.bounds[2])
    b = max(base.bounds[3], top.bounds[3])
    if (r-l)*(b-t)*len(base.frames) > 100_000_000:
        raise ValueError("人体合成がメモリ上限を超えます。")
    frames = []
    for index, image in enumerate(base.frames):
        canvas = Image.new("RGBA", (r-l, b-t))
        canvas.alpha_composite(image, (base.bounds[0]-l, base.bounds[1]-t))
        # Body and head have independent duration values. The client asset
        # pairs action elements by ordinal, as in generate_human_gifs.
        h = top.frames[index] if index < len(top.frames) else None
        if h:
            canvas.alpha_composite(h, (top.bounds[0]-l, top.bounds[1]-t))
        frames.append(canvas)
    return Track(frames, base.durations, (l, t, r, b))


def scene_tracks(caster_idle, caster_action, target_idle, target_action, effects,
                 cast_ms, hit_ms, distance=160, flight=False, caster_cast=None):
    """Compose estimated screen-space tracks. Effects are (phase, Track)."""
    if not 0 <= cast_ms <= 10000 or not 0 <= hit_ms <= 10000 or not -1000 <= distance <= 1000:
        raise ValueError("時間または距離が範囲外です。")
    hit = cast_ms + hit_ms
    active = max([sum(caster_action.durations) if caster_action else 0,
                  sum(target_action.durations) if target_action else 0,
                  *[sum(t.durations) for _, t in effects], 800])
    end = min(30000, max(cast_ms, hit) + active)
    schedule = {"CastEffect": 0, "CasterEffect": cast_ms, "AttackEffect": cast_ms, "TargetEffect": hit}
    tracks = [caster_idle, caster_action, caster_cast, target_idle, target_action] + [t for _, t in effects]
    boxes = [t.bounds for t in tracks if t]
    l = min(b[0] for b in boxes) + min(0, distance) - 8
    t = min(b[1] for b in boxes) - 8
    r = max(b[2] for b in boxes) + max(0, distance) + 8
    b = max(b[3] for b in boxes) + 8
    ticks = set(range(0, end, 100)) | {end, cast_ms, hit}
    for phase, track in effects:
        start = schedule[phase]
        for duration in track.durations:
            start += duration
            if start < end:
                ticks.add(start)
    for track, start in ((caster_cast, 0), (caster_action, cast_ms), (target_action, hit)):
        if track:
            for duration in track.durations:
                start += duration
                if start < end:
                    ticks.add(start)
    ticks = sorted(x for x in ticks if 0 <= x <= end)
    if len(ticks) > 401 or (r-l)*(b-t)*(len(ticks)-1) > 100_000_000:
        raise ValueError("合成時間または画像サイズが上限を超えます。")
    frames, times = [], []
    def paste(canvas, track, ms, x=0, loop=False):
        if not track or ms < 0:
            return
        image = track.at(ms, loop)
        if image:
            canvas.alpha_composite(image, (track.bounds[0]+x-l, track.bounds[1]-t))
    for start, stop in zip(ticks, ticks[1:]):
        canvas = Image.new("RGBA", (r-l, b-t))
        # Draw actors in a fixed order for this reference preview only.
        caster_ms, target_ms = start-cast_ms, start-hit
        if caster_cast and start < cast_ms:
            paste(canvas, caster_cast, start, loop=True)
        elif caster_action and 0 <= caster_ms < sum(caster_action.durations):
            paste(canvas, caster_action, caster_ms)
        else:
            paste(canvas, caster_idle, start, loop=True)
        if target_action and 0 <= target_ms < sum(target_action.durations):
            paste(canvas, target_action, target_ms, distance)
        else:
            paste(canvas, target_idle, start, distance, True)
        for phase, track in effects:
            age = start - schedule[phase]
            x = distance if phase == "TargetEffect" else 0
            if phase == "AttackEffect" and flight and hit_ms:
                x = round(distance * max(0, min(1, age / hit_ms)))
            paste(canvas, track, age, x)
        frames.append(canvas)
        times.append(stop-start)
    return frames, times

def build_skill_scene(skill, files, body, head, direction, cast_ms, hit_ms, distance, flight=False, target_body=None, target_head=None, review=None):
    from skill_assets import visual_number
    from asset_browser import effect_definition, effect_graph_preview
    if not body:
        raise ValueError("人体DATを選択してください。")
    cache = {}
    if target_body is None:
        target_body, target_head = body, head
    def actor(motion, facing, target=False):
        action = motion_action(motion, facing)
        key = (action, target)
        if key not in cache:
            cache[key] = human_track(target_body if target else body, target_head if target else head, action)
        return cache[key]
    caster_idle = actor(0, direction)
    target_idle = actor(0, (direction+4) % 8, True)
    warnings = []
    def optional_actor(field, facing):
        number = visual_number(skill, field)
        if number is None:
            return None
        try:
            return actor(number, facing, field == "TargetMotion")
        except ValueError as exc:
            warnings.append(f"{field}: {exc}")
            return None
    cast = optional_actor("CastMotion", direction)
    caster = optional_actor("CasterMotion", direction)
    target = optional_actor("TargetMotion", (direction+4) % 8)
    effects = []
    for field in ("CastEffect", "CasterEffect", "AttackEffect", "TargetEffect"):
        number = visual_number(skill, field)
        if number is None:
            continue
        try:
            graph, reason = effect_definition(files.get("effects", []), number)
            if graph is None:
                raise ValueError(reason)
            frames, times, bounds = effect_graph_preview(files["effects"], {str(number): graph}, number, True)
            effects.append((field, Track(frames, times, bounds)))
        except (ValueError, OSError, KeyError, IndexError) as exc:
            warnings.append(f"{field} {number}: {exc}")
    if review is not None:
        from review_scene import compose_review
        frames, times, notes = compose_review(caster_idle, caster, target_idle, target, effects,
                                              cast_ms, hit_ms, distance, cast, review)
        return frames, times, warnings + notes
    frames, times = scene_tracks(caster_idle, caster, target_idle, target, effects,
                                 cast_ms, hit_ms, distance, flight, cast)
    return frames, times, warnings
