"""Approximate skill-scene audio placement and PCM WAV mixing."""
import io
import shutil
import subprocess
from runtime_process import quiet_process_options
import tempfile
import wave
from array import array
from pathlib import Path

from skill_assets import skill_sound_candidates, sound_wave

RATE = 22050
PHASE_ORDER = ("CastEffect", "CasterEffect", "AttackEffect", "TargetEffect", "TargetSound")


def sound_events(skill, files, cast_ms, hit_ms):
    """Place embedded sounds at phase start as an explicit preview assumption."""
    if not 0 <= cast_ms <= 10000 or not 0 <= hit_ms <= 10000:
        raise ValueError("時間が範囲外です。")
    starts = dict(zip(PHASE_ORDER, (0, cast_ms, cast_ms, cast_ms+hit_ms, cast_ms+hit_ms)))
    events = set()
    for sound_id, fields in skill_sound_candidates(skill, files).items():
        for field in fields:
            if field in starts:
                events.add((starts[field], sound_id))
    return sorted(events)


def pcm_samples(raw):
    """Decode uncompressed mono/stereo PCM into signed stereo at RATE."""
    try:
        with wave.open(io.BytesIO(raw), "rb") as w:
            channels, width, rate, count = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            if channels not in (1, 2) or width not in (1, 2, 3, 4) or not 8000 <= rate <= 192000:
                raise ValueError("対応形式は8〜32bit PCMのモノラル・ステレオWAVです。")
            if count / rate > 30:
                raise ValueError("音声が30秒を超えています。")
            data = w.readframes(count)
    except (wave.Error, EOFError) as exc:
        raise ValueError("PCM WAVを読み取れません。") from exc
    stride = width * channels
    if len(data) % stride:
        raise ValueError("WAVのサンプルが途中で切れています。")
    def sample(i, c):
        pos = i*stride + min(c, channels-1)*width
        part = data[pos:pos+width]
        return (part[0]-128)*256 if width == 1 else int.from_bytes(part, "little", signed=True) >> (8*(width-2))
    n = len(data)//stride
    if not n:
        return array("h")
    out = array("h")
    for i in range(round(n*RATE/rate)):
        x = i*rate/RATE
        a = min(int(x), n-1)
        b = min(a+1, n-1)
        frac = x-a
        for c in (0, 1):
            out.append(max(-32768, min(32767, round(sample(a,c)*(1-frac)+sample(b,c)*frac))))
    return out


def mix_scene_audio(skill, files, cast_ms, hit_ms, duration_ms):
    events = sound_events(skill, files, cast_ms, hit_ms)
    clips, warnings = [], []
    for ms, sound_id in events:
        try:
            samples = pcm_samples(sound_wave(files.get("sounds", []), sound_id))
            clips.append((round(ms*RATE/1000)*2, samples))
        except (ValueError, OSError) as exc:
            warnings.append(f"Sound {sound_id}: {exc}")
    if not clips:
        return None, warnings
    size = max([round(min(30000, duration_ms)*RATE/1000)*2] + [start+len(s) for start,s in clips])
    size = min(size, RATE*2*30)
    mix = [0]*size
    for start, samples in clips:
        for i in range(min(len(samples), max(0, size-start))):
            mix[start+i] += samples[i]
    peak = max((abs(x) for x in mix), default=0)
    gain = min(1.0, 32767/peak) if peak else 1.0
    samples = array("h", (max(-32768, min(32767, round(x*gain))) for x in mix))
    import sys
    if sys.byteorder != "little":
        samples.byteswap()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())
    return buf.getvalue(), warnings


def mux_audio(video, wav_bytes, output):
    from ffmpeg_runtime import require_ffmpeg
    ffmpeg = require_ffmpeg()
    with tempfile.TemporaryDirectory() as d:
        wav = Path(d)/"audio.wav"
        wav.write_bytes(wav_bytes)
        result = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(video), "-i", str(wav), "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-shortest", "-movflags", "+faststart", str(output)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", **quiet_process_options())
        if result.returncode:
            raise ValueError("音声合成に失敗しました: " + result.stderr[-800:])


def wav_duration_ms(raw):
    if not raw:
        return 0
    with wave.open(io.BytesIO(raw), "rb") as w:
        return round(w.getnframes() * 1000 / w.getframerate())
