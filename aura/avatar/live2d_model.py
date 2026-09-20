from __future__ import annotations

import json
import logging
import urllib.request
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)

# Official Live2D sample characters (Live2D Free Material License: personal use).
# They are downloaded into the user's data folder on demand, never bundled.
SAMPLE_BASE = "https://raw.githubusercontent.com/Live2D/CubismWebSamples/develop/Samples/Resources"
SAMPLE_MODELS = ("Haru", "Hiyori", "Mao", "Natori", "Mark", "Rice", "Wanko")


def model_json_path(models_dir: Path, name: str) -> Path:
    return models_dir / "live2d" / name / f"{name}.model3.json"


def _referenced_files(model_json: dict) -> list[str]:
    refs = model_json.get("FileReferences", {})
    files: list[str] = []
    for key in ("Moc", "Physics", "Pose", "DisplayInfo", "UserData"):
        if refs.get(key):
            files.append(refs[key])
    files += list(refs.get("Textures", []))
    files += [e["File"] for e in refs.get("Expressions", []) if e.get("File")]
    for group in refs.get("Motions", {}).values():
        for motion in group:
            if motion.get("File"):
                files.append(motion["File"])
            if motion.get("Sound"):
                files.append(motion["Sound"])
    return files


def ensure_sample_model(models_dir: Path, name: str = "Haru",
                        on_status: Callable[[str], None] | None = None) -> Path | None:
    """Return the model3.json for *name*, downloading the character on first use."""
    target = model_json_path(models_dir, name)
    if target.exists():
        return target
    if name not in SAMPLE_MODELS:
        logger.warning("Unknown Live2D sample model %r", name)
        return None
    try:
        if on_status:
            on_status(f"Downloading the {name} character (a few MB)…")
        base = f"{SAMPLE_BASE}/{name}"
        root = target.parent
        root.mkdir(parents=True, exist_ok=True)
        model_json = json.loads(urllib.request.urlopen(f"{base}/{name}.model3.json", timeout=60).read())
        target.write_text(json.dumps(model_json, indent=2), encoding="utf-8")
        for relative in _referenced_files(model_json):
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(f"{base}/{relative}", timeout=120) as response:
                destination.write_bytes(response.read())
        logger.info("Live2D model %s installed at %s", name, root)
        return target
    except Exception as exc:
        logger.warning("Could not download the %s model: %s", name, exc)
        if on_status:
            on_status(f"Couldn't download the {name} character; using the orb avatar.")
        return None


def read_model(model_json: Path) -> dict:
    return json.loads(model_json.read_text(encoding="utf-8"))


def expression_names(model_json: Path) -> list[str]:
    try:
        return [e["Name"] for e in read_model(model_json)["FileReferences"].get("Expressions", [])]
    except (OSError, KeyError, ValueError):
        return []


def motion_groups(model_json: Path) -> dict[str, int]:
    try:
        return {k: len(v) for k, v in read_model(model_json)["FileReferences"].get("Motions", {}).items()}
    except (OSError, KeyError, ValueError):
        return {}
