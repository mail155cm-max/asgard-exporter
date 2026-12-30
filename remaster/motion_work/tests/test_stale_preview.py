"""Composite preview UI regressions; only synthetic frames, no game data."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, main, mock
import tkinter as tk
from tkinter import ttk

from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import skill_browser_gui as gui


class Browser:
    def __init__(self):
        self.pending = []
    def submit(self, job, ready, _):
        self.pending.append((job, ready))
    def finish(self):
        job, ready = self.pending.pop(0)
        ready(job())


class StalePreviewTests(TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.browser = Browser()
        self.panel = gui.SkillPanel(self.root, self.browser)
        self.addCleanup(self.panel.temp.cleanup)
        self.panel.current = SimpleNamespace(name="synthetic", casting_time_ms=0)
        self.panel.human = object()
        original = tk.Toplevel
        def hidden(*args, **kwargs):
            w = original(*args, **kwargs)
            w.withdraw()
            return w
        self.stack = __import__('contextlib').ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(gui.tk, "Toplevel", side_effect=hidden))
        self.stack.enter_context(mock.patch.object(gui, "build_skill_scene", return_value=(
            [Image.new("RGBA", (2,2), "red")], [100], [])))
        self.stack.enter_context(mock.patch.object(gui, "mix_scene_audio", return_value=(None, [])))
        self.stack.enter_context(mock.patch("review_scene.load_review", return_value=({}, [])))
        if os.name == "nt":
            self.stack.enter_context(mock.patch("winsound.PlaySound"))
        self.choose = self.stack.enter_context(mock.patch.object(gui.filedialog, "askopenfilename", return_value="new.json"))
        self.save = self.stack.enter_context(mock.patch.object(gui.filedialog, "asksaveasfilename", return_value=""))
        self.panel.scene_dialog()
        self.win = next(w for w in self.root.winfo_children() if isinstance(w, original))
        self.addCleanup(self.win.destroy)
        self.time = next(w for w in self.desc(self.win) if isinstance(w, ttk.Entry) and int(w.cget("width")) == 6)

    @staticmethod
    def desc(w):
        for c in w.winfo_children():
            yield c
            yield from StalePreviewTests.desc(c)

    def button(self, label):
        return next(w for w in self.desc(self.win) if isinstance(w, ttk.Button) and w.cget("text") == label)

    def set_time(self, text):
        self.time.delete(0, tk.END)
        self.time.insert(0, text)

    def test_invalid_new_manifest_disables_old_save_until_valid_rebuild(self):
        self.browser.finish()
        self.button("合成画像を保存").invoke()
        self.assertEqual(self.save.call_count, 1)
        self.set_time("invalid")
        self.button("読み込む").invoke()
        self.button("合成画像を保存").invoke()
        self.assertEqual(self.save.call_count, 1)
        self.assertFalse(self.browser.pending)
        self.set_time("0")
        self.button("合成し直す").invoke()
        self.browser.finish()
        self.button("合成画像を保存").invoke()
        self.assertEqual(self.save.call_count, 2)

    def test_pending_old_build_cannot_reenable_save_after_invalid_input(self):
        self.assertEqual(len(self.browser.pending), 1)
        self.set_time("invalid")
        self.button("読み込む").invoke()
        self.browser.finish()
        self.button("合成画像を保存").invoke()
        self.save.assert_not_called()


if __name__ == "__main__":
    main()
