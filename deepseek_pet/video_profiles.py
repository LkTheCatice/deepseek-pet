"""Video extraction profiles: network quality and analysis budget."""

from __future__ import annotations

PROFILES: dict[str, dict[str, object]] = {
    "economy": {"label": "极省", "cells": 4, "scan_height": 480, "token_budget": 400},
    "saver": {"label": "省流", "cells": 6, "scan_height": 480, "token_budget": 800},
    "standard": {"label": "标准", "cells": 9, "scan_height": 480, "token_budget": 1300},
    "deep": {"label": "深入", "cells": 9, "scan_height": 720, "token_budget": 2200},
}
DEFAULT = "standard"
AUTO_DEFAULT = "saver"


def normalize(value: str | None) -> str:
    return value if value in PROFILES else DEFAULT


def get(value: str | None) -> dict[str, object]:
    return PROFILES[normalize(value)]


def labels() -> list[str]:
    return [str(item["label"]) for item in PROFILES.values()]


def key_for_label(label: str) -> str:
    for key, item in PROFILES.items():
        if item["label"] == label:
            return key
    return DEFAULT
