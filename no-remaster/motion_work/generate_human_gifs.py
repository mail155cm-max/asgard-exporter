"""Generate transparent action GIFs from one Human DAT, without modifying it.

Implements the frame/action subset of Bifrost 0.3.3 YpfFile/YpfRenderer.
Requires Pillow. The image origin and clockwise rotation remain review hypotheses.
"""
import argparse
import hashlib
import json
import struct
from pathlib import Path


class Reader:
    def __init__(self, raw, offset=0):
        self.raw, self.pos = raw, offset

    def read(self, fmt):
        size = struct.calcsize("<" + fmt)
        if self.pos + size > len(self.raw):
            raise ValueError("Truncated metadata")
        value = struct.unpack_from("<" + fmt, self.raw, self.pos)
        self.pos += size
        return value[0] if len(value) == 1 else value

    def skip(self, size):
        self.pos += size
        if self.pos > len(self.raw):
            raise ValueError("Truncated metadata")


def dat_ypf(raw):
    r = Reader(raw)
    count, reserved = r.read("HH")
    if count < 2 or reserved:
        raise ValueError("Invalid DAT table")
    for i in range(count - 1):
        start = r.read("I")
        name = raw[r.pos:r.pos + 32].split(b"\0", 1)[0].decode("cp949")
        r.skip(32)
        end = struct.unpack_from("<I", raw, r.pos)[0]
        if name.lower().endswith(".ypf"):
            if not 0 <= start <= end <= len(raw):
                raise ValueError("Invalid DAT entry")
            return raw[start:end], name
    raise ValueError("No YPF in DAT")


def parse_ypf(raw):
    r = Reader(raw)
    unknown, width, height, depth, palette_flag = r.read("HHHII")
    if palette_flag not in (0, 1):
        raise ValueError("Invalid palette flag")
    palette = [r.read("H") for _ in range(256)] if palette_flag else None
    data_pos, image_count = r.read("IH")
    if data_pos > len(raw) or image_count < 1:
        raise ValueError("Invalid YPF header")
    image_sets = []
    for _ in range(image_count):
        unknown1 = r.read("I")
        if unknown1:
            r.read("I")
        frames = []
        for _ in range(r.read("H")):
            top, left, bottom, right, flags = r.read("hhhhI")
            alpha_raw = (r.read("II") if not flags & 8 else None)
            alpha = (alpha_raw[1], alpha_raw[0]) if alpha_raw else None
            base = (r.read("II") if flags & 4 else None)
            if flags & 1:
                r.skip(1 + 2 + 2 + 4 + 4)
            unknown_length = r.read("I")
            if unknown_length:
                r.skip(4)
            frames.append(dict(top=top, left=left, bottom=bottom, right=right,
                               flags=flags, alpha=alpha, base=base))
        actions = []
        for _ in range(r.read("H")):
            length = r.read("I")
            if length:
                r.skip(4)
            r.skip(12)
            elements = []
            for _ in range(r.read("H")):
                frame, time, data_length = r.read("HII")
                if data_length:
                    r.skip(4)
                elements.append((frame, time))
            actions.append(elements)
        for _ in range(r.read("H")):
            length = r.read("I")
            if length:
                r.skip(4)
            for _ in range(r.read("H")):
                is_frame = r.read("B")
                r.skip(1 + 1 + 2)
                if is_frame:
                    r.skip(4)
                data_length = r.read("I")
                if data_length:
                    r.skip(4)
        for _ in range(r.read("H")):
            r.skip(2 + 2 + 2)
            length = r.read("I")
            if length:
                r.skip(4)
        image_sets.append((frames, actions))
    if r.pos > data_pos:
        raise ValueError("YPF metadata exceeds image data")
    return image_sets, data_pos, palette


def block(raw, data_pos, pair):
    offset, length = pair
    start = data_pos + offset
    if start < 0 or start + length > len(raw):
        raise ValueError("Invalid frame block bounds")
    return raw[start:start + length]


def decode_alpha_mask(raw, data_pos, f):
    """Return the YPF alpha plane, including for colorless mask layers."""
    w, h = f["right"] - f["left"], f["bottom"] - f["top"]
    if w <= 0 or h <= 0:
        raise ValueError("Empty alpha bounds")
    if w > 4096 or h > 4096 or w * h > 16_777_216:
        raise ValueError("Alpha bounds too large")
    if f["flags"] & 8:
        alpha = bytearray([255] * (w * h))
    else:
        data = block(raw, data_pos, f["alpha"])
        head = h * 4
        if len(data) < head:
            raise ValueError("Truncated alpha table")
        alpha = bytearray(w * h)
        starts = struct.unpack_from("<" + "I" * h, data)
        for y in range(h):
            end = starts[y + 1] if y + 1 < h else len(data) - head
            if end < starts[y] or end > len(data) - head or (end - starts[y]) % 2:
                raise ValueError("Invalid alpha runs")
            x = 0
            for j in range(head + starts[y], head + end, 2):
                first, second = data[j:j + 2]
                count = ((first & 7) << 8) | second
                if count == 0:
                    raise ValueError("Zero alpha run")
                for k in range(max(0, x), min(w, x + count)):
                    # Matches Bifrost 0.3.3 YpfRenderer.DecodeAlpha (SHA-256
                    # 85f2256a0d98d230b4028d5dc2c6560f27f80297a6a80dfd7840ab4c5ee9087e).
                    # The RLE path uses the high five bits directly (max 248).
                    alpha[y * w + k] = first & 0xf8
                x += count
    return alpha


def decode_frame(raw, data_pos, palette, f):
    from PIL import Image
    w, h = f["right"] - f["left"], f["bottom"] - f["top"]
    if w <= 0 or h <= 0:
        return Image.new("RGBA", (1, 1))
    alpha = decode_alpha_mask(raw, data_pos, f)
    colors = block(raw, data_pos, f["base"]) if f["base"] else b""
    pos = 0
    pixels = bytearray(w * h * 4)
    for i, a in enumerate(alpha):
        if not a or f["base"] is None:
            continue
        if palette is not None:
            if pos >= len(colors):
                raise ValueError("Truncated palette data")
            color = palette[colors[pos]]
            pos += 1
        else:
            if pos + 2 > len(colors):
                raise ValueError("Truncated RGB555 data")
            color = int.from_bytes(colors[pos:pos + 2], "little")
            pos += 2
        expand = lambda v: ((v & 31) << 3) | ((v & 31) >> 2)
        pixels[4 * i:4 * i + 4] = bytes((expand(color >> 11), expand(color >> 6), expand(color), a))
    if pos != len(colors):
        raise ValueError(f"Unused color bytes: {len(colors)-pos}")
    return Image.frombytes("RGBA", (w, h), bytes(pixels))


def generate(dat_path, output, action_ids=None, canvas=180, scale=2, head_path=None):
    from PIL import Image
    raw = dat_path.read_bytes()
    ypf, name = dat_ypf(raw)
    image_sets, data_pos, palette = parse_ypf(ypf)
    frames, actions = image_sets[0]
    head_source = None
    if head_path is not None:
        head_raw = head_path.read_bytes()
        head_ypf, head_name = dat_ypf(head_raw)
        head_sets, head_data_pos, head_palette = parse_ypf(head_ypf)
        head_source = (head_ypf, head_sets, head_data_pos, head_palette)
    output.mkdir(parents=True, exist_ok=True)
    available = [i for i, action in enumerate(actions) if action]
    requested = available if action_ids is None else action_ids
    missing = [i for i in requested if i >= len(actions) or i < 0 or not actions[i]]
    action_ids = [i for i in requested if i not in missing]
    used = {frame for action in action_ids for frame, _ in actions[action]}
    rendered = {}
    invalid_frames = {}
    for i in used:
        try:
            rendered[i] = [decode_frame(ypf, data_pos, palette, set_frames[i])
                           if i < len(set_frames) else None for set_frames, _ in image_sets]
        except ValueError as exc:
            invalid_frames[i] = str(exc)
    head_rendered = {}
    if head_source:
        head_ypf, head_sets, head_data_pos, head_palette = head_source
        head_used = {frame for action in action_ids for frame, _ in head_sets[0][1][action]}
        for i in head_used:
            head_rendered[i] = [decode_frame(head_ypf, head_data_pos, head_palette, set_frames[i])
                                if i < len(set_frames) else None for set_frames, _ in head_sets]
    for action_id in action_ids:
        images, durations = [], []
        head_elements = head_source[1][0][1][action_id] if head_source else []
        for element_index, (frame_id, time) in enumerate(actions[action_id]):
            # Fixed common origin. Source has top/left coordinates relative to character.
            scene = Image.new("RGBA", (canvas, canvas))
            if frame_id not in rendered:
                continue
            for (set_frames, _), picture in zip(image_sets, rendered[frame_id]):
                if picture is None:
                    continue
                f = set_frames[frame_id]
                scene.alpha_composite(picture, (canvas // 2 + f["left"], canvas // 2 + 20 + f["top"]))
            if head_source and element_index < len(head_elements):
                head_frame_id = head_elements[element_index][0]
                for (set_frames, _), picture in zip(head_source[1], head_rendered[head_frame_id]):
                    if picture is None:
                        continue
                    f = set_frames[head_frame_id]
                    scene.alpha_composite(picture, (canvas // 2 + f["left"], canvas // 2 + 20 + f["top"]))
            if scale != 1:
                scene = scene.resize((canvas * scale, canvas * scale), Image.Resampling.NEAREST)
            images.append(scene)
            durations.append(max(20, min(1000, int(time) // 1 if time else 120)))
        if not images:
            continue
        # DAT coordinates share an origin, but the eight facing directions have
        # visibly different horizontal bounds. Keep every frame of one action at
        # the same offset so the animation does not jump between frames.
        bounds = [im.getbbox() for im in images]
        bounds = [b for b in bounds if b]
        if bounds:
            left, top = min(b[0] for b in bounds), min(b[1] for b in bounds)
            right, bottom = max(b[2] for b in bounds), max(b[3] for b in bounds)
            dx = (images[0].width - left - right) // 2
            dy = (images[0].height - top - bottom) // 2
            centered = []
            for im in images:
                stage = Image.new('RGBA', im.size)
                stage.paste(im, (dx, dy))
                centered.append(stage)
            images = centered
        images[0].save(output / f"action_{action_id:03d}.gif", save_all=True,
                       append_images=images[1:], duration=durations, loop=0,
                       disposal=2, transparency=0, optimize=False)
    manifest = dict(source=dat_path.name, sha256=hashlib.sha256(raw).hexdigest(),
                    ypf=name, ypf_sha256=hashlib.sha256(ypf).hexdigest(),
                    frame_count=len(frames), action_count=len(actions),
                    head_source=head_path.name if head_path else None,
                    head_sha256=hashlib.sha256(head_path.read_bytes()).hexdigest() if head_path else None,
                    available=available, generated=action_ids, empty_or_absent=missing,
                    skipped_frames=invalid_frames,
                    canvas=canvas, scale=scale,
                    orientation="source pixels upright; compared with mb005 action_000 v44",
                    origin="common top/left coordinates, centered by each action's all-frame visible bounds; client alignment unverified",
                    head_alignment="action element order; client compositing not independently verified")
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dat", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--actions", nargs="+", type=int, default=None,
                   help="Default: all actions with frame data")
    p.add_argument("--head", type=Path, help="Optional matching head DAT")
    args = p.parse_args()
    if args.dat.suffix.lower() == ".zip":
        raise SystemExit("Extract mb005.dat from ZIP first")
    print(generate(args.dat, args.output, args.actions, head_path=args.head))


if __name__ == "__main__":
    main()
