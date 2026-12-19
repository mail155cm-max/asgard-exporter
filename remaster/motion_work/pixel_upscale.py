"""Alpha-aware FFmpeg HQx scaling for sprites and animation frames."""
import math
import shutil
import subprocess
from runtime_process import quiet_process_options
from functools import lru_cache

from PIL import Image


@lru_cache(maxsize=1)
def hqx_executable():
    candidates = [shutil.which("ffmpeg")]
    for exe in dict.fromkeys(x for x in candidates if x):
        try:
            result = subprocess.run([exe, "-hide_banner", "-filters"], capture_output=True, **quiet_process_options(),
                                    text=True, encoding="utf-8", errors="replace")
            if result.returncode == 0 and any(
                len(parts := line.split()) > 1 and parts[1] == "hqx"
                for line in result.stdout.splitlines()
            ):
                return exe
        except OSError:
            pass
    raise ValueError("HQxにはhqxフィルター対応の外部FFmpegが必要です。ffmpegをPATHに設定するか、拡大方式でnearestを選んでください。")


def _hqx_group(images, factor):
    # Leave a transparent border around each sprite so neighboring sprites never influence it.
    pad = 2
    sizes = [(im.width + pad * 2, im.height + pad * 2) for im in images]
    area = sum(w * h for w, h in sizes)
    width = max(max(w for w, _ in sizes), min(2048, math.ceil(math.sqrt(area))))
    positions = []
    x = y = row_height = 0
    for w, h in sizes:
        if x and x + w > width:
            y += row_height
            x = row_height = 0
        positions.append((x + pad, y + pad))
        x += w
        row_height = max(row_height, h)
    height = y + row_height
    if width * height * factor * factor > 100_000_000:
        raise ValueError("HQx atlas exceeds memory budget; reduce scale")
    atlas = Image.new("RGBA", (width, height))
    for im, xy in zip(images, positions):
        # Feed premultiplied color to HQx to avoid dark fringes at transparent edges.
        premultiplied = im.convert("RGBA").convert("RGBa")
        packed = Image.frombytes("RGBA", premultiplied.size, premultiplied.tobytes())
        atlas.paste(packed, xy)
    command = [hqx_executable(), "-hide_banner", "-loglevel", "error", "-f", "rawvideo",
               "-pix_fmt", "rgba", "-s", f"{width}x{height}", "-i", "pipe:0",
               "-vf", f"format=bgra,hqx=n={factor},format=rgba", "-frames:v", "1",
               "-threads", "1", "-f", "rawvideo", "-pix_fmt", "rgba", "pipe:1"]
    try:
        result = subprocess.run(command, input=atlas.tobytes(), capture_output=True, **quiet_process_options())
    except OSError as exc:
        raise ValueError("Could not start FFmpeg: " + str(exc)) from exc
    expected = (width * factor, height * factor)
    if result.returncode or len(result.stdout) != expected[0] * expected[1] * 4:
        raise ValueError("HQx failed: " + result.stderr.decode("utf-8", "replace")[-1000:])
    scaled = Image.frombytes("RGBa", expected, result.stdout).convert("RGBA")
    return [scaled.crop((x * factor, y * factor, (x + im.width) * factor, (y + im.height) * factor))
            for im, (x, y) in zip(images, positions)]


def upscale_images(images, scale):
    if scale not in (1, 2, 3, 4, 8):
        raise ValueError("Unsupported HQx scale")
    if not images or scale == 1:
        return images
    if sum(im.width * im.height for im in images) * scale * scale > 100_000_000:
        raise ValueError("HQx output exceeds memory budget; reduce scale")
    if scale == 8:
        return upscale_images(upscale_images(images, 4), 2)
    output, group, area = [], [], 0
    for image in images:
        padded = (image.width + 4) * (image.height + 4)
        if group and (len(group) >= 128 or area + padded > 262_144):
            output.extend(_hqx_group(group, scale))
            group, area = [], 0
        group.append(image)
        area += padded
    if group:
        output.extend(_hqx_group(group, scale))
    return output


class HqxWriter:
    """Batch stills to avoid launching FFmpeg for every icon."""
    def __init__(self, scale):
        self.scale = scale
        self.pending = []
        self.area = 0

    def add(self, image, target):
        area = (image.width + 4) * (image.height + 4)
        if self.pending and self.area + area > 262_144:
            self.flush()
        self.pending.append((image.convert("RGBA"), target))
        self.area += area
        if len(self.pending) >= 128:
            self.flush()

    def flush(self):
        if not self.pending:
            return
        pending, self.pending = self.pending, []
        self.area = 0
        images = upscale_images([im for im, _ in pending], self.scale)
        for image, (_, target) in zip(images, pending):
            target.parent.mkdir(parents=True, exist_ok=True)
            image.save(target, format="PNG")


@lru_cache(maxsize=1)
def preferred_method():
    """Use HQx when the user's FFmpeg supports it, otherwise preserve pixels."""
    try:
        hqx_executable()
        return "hqx"
    except ValueError:
        return "nearest"
