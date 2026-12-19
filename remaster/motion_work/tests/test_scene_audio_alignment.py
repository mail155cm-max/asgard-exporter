import io
import sys
import tempfile
import unittest
import wave
from array import array
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from human_scene import Track, human_track
from scene_audio import RATE, pcm_samples, mix_scene_audio, sound_events
from skill_assets import Skill, equipment_choices
from test_item_icons import archive
from test_browser_v14 import simple_eff


def wav(value=1000, rate=22050, count=220):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(int(value).to_bytes(2, "little", signed=True)*count)
    return b.getvalue()


class SceneAudioAlignmentTests(unittest.TestCase):
    def test_head_uses_element_order_with_different_durations(self):
        def img(color):
            return Image.new("RGBA", (1, 1), color)
        body = Track([img("red"), img("red")], [300, 100], (0, 1, 1, 2))
        head = Track([img("blue"), img("green")], [100, 100], (0, 0, 1, 1))
        with patch("human_scene.render_track", side_effect=[body, head]):
            result = human_track("body", "head", 98)
        self.assertEqual(result.frames[0].getpixel((0,0)), (0,0,255,255))
        self.assertEqual(result.frames[1].getpixel((0,0)), (0,128,0,255))
        self.assertEqual(result.durations, [300,100])

    def test_pcm_resampling_and_scheduled_mix(self):
        self.assertEqual(len(pcm_samples(wav(rate=11025, count=110))), 440)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            eff, sound = root/"Effect0.dat", root/"Sound0.dat"
            eff.write_bytes(archive([("Effect00001.eff", simple_eff())]))
            sound.write_bytes(archive([(str(i), wav()) for i in range(63)]))
            skill = Skill("aTest", "試験", {"AttackEffect":"1", "TargetSound":"62"})
            files = {"effects":[eff], "sounds":[sound]}
            self.assertEqual(sound_events(skill, files, 100, 200), [(100,62),(300,62)])
            raw, warnings = mix_scene_audio(skill, files, 100, 200, 500)
            self.assertFalse(warnings)
            with wave.open(io.BytesIO(raw), "rb") as w:
                self.assertEqual((w.getnchannels(), w.getframerate()), (2,RATE))
                frames = w.readframes(w.getnframes())
            self.assertEqual(frames[:20], bytes(20))
            self.assertNotEqual(frames[100*RATE//1000*4:][:4], bytes(4))
            raw, warnings = mix_scene_audio(skill, {"effects":[eff]}, 100, 200, 500)
            self.assertIsNone(raw)
            self.assertTrue(warnings)

    def test_equipment_name_candidates(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d)/"ItemDB.txt"
            db.write_text("//MetaKey,Name,EquipPart,EquipTile,AllowedUserType\n"
                          "coat,青い服,2,1,1\nhood,青い帽子,4,2,2\n", encoding="utf-8")
            choices = equipment_choices([Path(d)/"mb001.dat", Path(d)/"wh002.dat"], db)
            self.assertTrue(any("青い服" in x for x in choices))
            self.assertTrue(any("青い帽子" in x for x in choices))
