"""Review renderer regressions (synthetic pixel tracks, no game data)."""
import sys
from pathlib import Path
import unittest
from types import SimpleNamespace

from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from human_scene import Track, scene_tracks
from review_scene import validate_review, compose_review


def track(color, duration=100):
    return Track([Image.new("RGBA",(2,2),color)], [duration], (0,0,2,2))


def fixture():
    skill = SimpleNamespace(key="aTest",values={"AttackEffect":"20","TargetEffect":"30"})
    def event(role,eid,start,depth,x=0,y=0,duration=100):
        return {"role":role, "effect_id":eid, "start_ms":start, "depth":depth,
                "offset_x":x,"offset_y":y,"duration_ms":duration,
                "end_ms":start+duration if start is not None else None,
                "start_source":"manual_preview_only","placement_source":"manual_preview_only"}
    value = {"schema":"bifrost-effect-review-v1","source_sha256":"source",
             "skill_key":"aTest","db_edits_applied":False,
             "manual_preview_events":[event("AttackEffect",20,150,-1),event("TargetEffect",30,350,1)],
             "around_hit_resolution_marker_ms":225,"candidate_around_hit_resolution_marker_ms":300}
    return skill,value


class ReviewSceneTests(unittest.TestCase):
    def setUp(self):
        self.skill,self.value = fixture()

    def review(self):
        return validate_review(self.value,self.skill,"source")

    def compose(self,distance=0):
        return compose_review(track("red"),None,track("blue"),None,
                              [("AttackEffect",track("green")),("TargetEffect",track("yellow"))],
                              0,0,distance,None,self.review())

    @staticmethod
    def at(frames,times,ms):
        for f,t in zip(frames,times):
            if ms < t: return f
            ms -= t
        raise AssertionError("out of bounds")

    def test_z_onset_and_marker_independence(self):
        frames,times,notes=self.compose()
        self.assertEqual(self.at(frames,times,149).getpixel((8,8)),(0,0,255,255))
        self.assertEqual(self.at(frames,times,150).getpixel((8,8)),(0,0,255,255))
        self.assertEqual(self.at(frames,times,349).getpixel((8,8)),(0,0,255,255))
        self.assertEqual(self.at(frames,times,350).getpixel((8,8)),(255,255,0,255))
        self.assertEqual(self.at(frames,times,450).getpixel((8,8)),(0,0,255,255))
        self.assertIn("225→300", " ".join(notes))

    def test_offset_expands_canvas_and_negative_distance(self):
        self.value["manual_preview_events"][1].update(offset_x=-5,offset_y=-7)
        frames,times,notes=self.compose(-10)
        f=self.at(frames,times,350)
        self.assertEqual(f.size,(33,25))
        self.assertEqual(f.getpixel((8,8)),(255,255,0,255))

    def test_unknown_start_omitted(self):
        self.value["manual_preview_events"][0].update(start_ms=None,end_ms=None)
        events,notes=self.review()
        self.assertNotIn("AttackEffect",events)
        self.assertIn("AttackEffect"," ".join(notes))

    def test_duration_mismatch_does_not_retime(self):
        self.value["manual_preview_events"][1].update(duration_ms=500,end_ms=850)
        frames,times,notes=self.compose()
        self.assertEqual(self.at(frames,times,450).getpixel((8,8)),(0,0,255,255))
        self.assertIn("500ms / 素材 100ms"," ".join(notes))

    def test_stale_source_or_wrong_skill(self):
        with self.assertRaises(ValueError): validate_review(self.value,self.skill,"other")
        self.value["skill_key"]="other"
        with self.assertRaises(ValueError): self.review()

    def test_stale_id_and_duplicate(self):
        self.value["manual_preview_events"][0]["effect_id"]=999
        with self.assertRaises(ValueError): self.review()
        self.skill,self.value=fixture()
        self.value["manual_preview_events"].append(self.value["manual_preview_events"][0])
        with self.assertRaises(ValueError): self.review()

    def test_bad_offset_and_bool(self):
        for offset in (1001,True):
            self.value["manual_preview_events"][0]["offset_x"]=offset
            with self.assertRaises(ValueError): self.review()

    def test_inconsistent_end(self):
        self.value["manual_preview_events"][0]["end_ms"]+=1
        with self.assertRaises(ValueError): self.review()

    def test_missing_material_not_silent(self):
        with self.assertRaises(ValueError):
            compose_review(track("red"),None,track("blue"),None,[],0,0,0,None,self.review())

    def test_legacy_scene_unchanged(self):
        frames,times=scene_tracks(track("red"),None,track("blue"),None,
                                  [("TargetEffect",track("yellow"))],100,200,10)
        self.assertEqual(sum(times),1100)
        self.assertTrue(all(t>0 for t in times))


if __name__ == "__main__":
    unittest.main()
