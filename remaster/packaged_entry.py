"""Entry point for the Windows bundle and its console worker."""
import logging
import os
import runpy
import sys
import tempfile
from pathlib import Path

WORKERS = {"export_asgard_assets", "export_item_icons"}


def self_test():
    """Exercise bundled resources and the real export/FFmpeg paths without game data."""
    import json
    import subprocess
    import wave
    import io
    from PIL import Image
    import tkinter
    from asset_browser import reference_graphs
    from export_dat_animations import save_video
    from scene_audio import mux_audio
    from ffmpeg_runtime import require_ffmpeg

    assert isinstance(reference_graphs(), dict)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "sample.png"
        Image.new("RGBA", (8, 8), (30, 80, 120, 128)).save(source)
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--worker", "export_asgard_assets"]
        else:
            command = [sys.executable, str(Path(__file__).parent / "motion_work" / "export_asgard_assets.py")]
        subprocess.run([*command, str(source), str(root / "out"), "--kind", "static",
                        "--scale", "1", "--upscale", "nearest", "--flat"], check=True)
        manifest = json.loads((root / "out" / "run_manifest.json").read_text(encoding="utf-8"))
        assert manifest["finished"] and not manifest["files"][0]["errors"], manifest
        if os.environ.get("ASGARD_TEST_HQX") == "1":
            from pixel_upscale import upscale_images
            scaled = upscale_images([Image.new("RGBA", (4, 4), (100, 200, 240, 128))], 4)
            assert scaled[0].size == (16, 16)
        if os.environ.get("ASGARD_TEST_VIDEO") == "1":
            require_ffmpeg()
            video = root / "test.mp4"
            save_video([Image.new("RGBA", (8, 8), "red"), Image.new("RGBA", (8, 8), "blue")], [100, 100], video)
            wav = io.BytesIO()
            with wave.open(wav, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(22050)
                w.writeframes(b"\0\0" * 4410)
            mux_audio(video, wav.getvalue(), root / "audio.mp4")
            assert (root / "audio.mp4").stat().st_size > 0
    print("SELF-TEST OK: resources and PNG export; optional video test controlled by ASGARD_TEST_VIDEO", flush=True)


def main():
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, str(Path(__file__).resolve().parent / "motion_work"))
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.stderr is not None and hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:]
    if args == ["--self-test"]:
        self_test()
        return
    if args[:1] == ["--worker"]:
        if len(args) < 2 or args[1] not in WORKERS:
            raise SystemExit("Unknown worker")
        sys.argv = [args[1], *args[2:]]
        runpy.run_module(args[1], run_name="__main__", alter_sys=True)
        return
    mode = "main"
    if args[:1] == ["--ui"]:
        if len(args) != 2 or args[1] not in {"main", "icons"}:
            raise SystemExit("Unknown UI")
        mode = args[1]
    if mode == "icons":
        from item_icons_gui import main as icons_main
        icons_main()
    else:
        from application import main as application_main
        application_main(initial_asgard=args[0] if args and args[0] != "--ui" else None)


if __name__ == "__main__":
    if getattr(sys, "frozen", False) and sys.stdout is None:
        logdir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AsgardExporter"
        try:
            logdir.mkdir(parents=True, exist_ok=True)
            logging.basicConfig(filename=logdir / "application.log", encoding="utf-8", level=logging.ERROR)
        except OSError:
            pass
        def report_error(kind, value, trace):
            logging.error("Unhandled exception", exc_info=(kind, value, trace))
            try:
                from tkinter import messagebox
                messagebox.showerror("AsgardExporter", f"起動または処理に失敗しました。\n{value}\nログ: {logdir}")
            except Exception:
                pass
        sys.excepthook = report_error
    main()
