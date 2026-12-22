from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "notcher_config.json"


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {}
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(updates: dict[str, Any]) -> dict[str, Any]:
    data = load_config()
    data.update(updates)
    try:
        # Swap in a finished file, so a crash mid-save can never lose the settings
        temp = CONFIG_PATH.with_suffix(".json.tmp")
        temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        temp.replace(CONFIG_PATH)
    except Exception:
        pass
    return data
