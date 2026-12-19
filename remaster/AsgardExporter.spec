# Windows onedir bundle. HQx code is included; FFmpeg is external.
from pathlib import Path

root = Path(SPECPATH)
motion = root / "motion_work"
a = Analysis(
    [str(root / "packaged_entry.py")],
    pathex=[str(motion), str(root)],
    binaries=[],
    datas=[(str(motion / "effect_reference_index.json"), ".")]
          if (motion / "effect_reference_index.json").is_file() else [],
    hiddenimports=["export_asgard_assets", "export_item_icons", "application", "launcher",
                   "item_icons_gui", "PIL.ImageTk"],
    hookspath=[], runtime_hooks=[], excludes=["imageio_ffmpeg"],
)
pyz = PYZ(a.pure)
gui = EXE(pyz, a.scripts, [], exclude_binaries=True, name="AsgardExporter",
          debug=False, strip=False, upx=False, console=False)
worker = EXE(pyz, a.scripts, [], exclude_binaries=True, name="AsgardExporterWorker",
             debug=False, strip=False, upx=False, console=True)
bundle = COLLECT(gui, worker, a.binaries, a.datas, strip=False, upx=False, name="AsgardExporter")
