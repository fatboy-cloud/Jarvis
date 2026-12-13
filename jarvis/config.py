"""Load config.toml on top of config.example.toml (the defaults)."""
import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "config.example.toml"


def _merge(base, over):
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load(path=None):
    with open(EXAMPLE, "rb") as f:
        cfg = tomllib.load(f)
    path = Path(path or os.environ.get("JARVIS_CONFIG") or ROOT / "config.toml")
    if path.exists():
        with open(path, "rb") as f:
            cfg = _merge(cfg, tomllib.load(f))
        cfg["_file"] = str(path)
    else:
        cfg["_file"] = str(EXAMPLE)
    return cfg


def resolve(p):
    """Resolve a path from the config relative to the repo root."""
    p = Path(p)
    return p if p.is_absolute() else ROOT / p
