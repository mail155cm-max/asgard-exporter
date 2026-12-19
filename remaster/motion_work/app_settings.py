"""Local folder preferences for the desktop application."""
import json
import os
import tempfile
import zipfile
from pathlib import Path


def settings_path():
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "AsgardExporter" / "settings.json"


def load_settings(path=None):
    path = Path(path) if path else settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        return {k: v for k in ("asgard", "bifrost") if isinstance((v := data.get(k)), str)}
    except (OSError, ValueError):
        return {}


def validate_folders(asgard, bifrost):
    if not str(asgard).strip() or not str(bifrost).strip():
        raise ValueError("AsgardとBifrostの場所を指定してください。")
    a, b = Path(asgard).expanduser().resolve(), Path(bifrost).expanduser().resolve()
    if not a.is_dir():
        raise ValueError("Asgardフォルダが見つかりません。")
    if not b.is_dir() and not (b.is_file() and b.suffix.lower() == ".zip" and zipfile.is_zipfile(b)):
        raise ValueError("BifrostフォルダまたはZIPを指定してください。")
    return {"asgard": str(a), "bifrost": str(b)}


def save_settings(data, path=None):
    path = Path(path) if path else settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        if tmp and tmp.exists():
            tmp.unlink()
