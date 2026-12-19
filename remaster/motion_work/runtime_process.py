"""Launch the bundled worker when frozen, Python scripts in development."""
import os
import sys
from pathlib import Path


def quiet_process_options():
    return {"creationflags": subprocess_no_window()} if os.name == "nt" else {}


def subprocess_no_window():
    import subprocess
    return subprocess.CREATE_NO_WINDOW


def worker_command(module, script, *args):
    if getattr(sys, "frozen", False):
        worker = Path(sys.executable).with_name("AsgardExporterWorker" + (".exe" if os.name == "nt" else ""))
        return [str(worker), "--worker", module, *map(str, args)]
    return [sys.executable, str(script), *map(str, args)]


def gui_command(mode, script):
    if getattr(sys, "frozen", False):
        gui = Path(sys.executable).with_name("AsgardExporter" + (".exe" if os.name == "nt" else ""))
        return [str(gui), "--ui", mode]
    return [sys.executable, str(script)]
