"""Strict JSON report formatter with no terminal/ANSI formatting."""

from __future__ import annotations

import json
from typing import Any


def format_json(envelope: dict[str, Any]) -> str:
    """Serialize a v1.0 OpenRV Lab envelope dictionary as clean indented JSON."""
    return json.dumps(envelope, indent=2, ensure_ascii=False, allow_nan=False)
