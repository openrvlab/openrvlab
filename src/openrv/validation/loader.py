"""Target profile loader for built-in and custom JSON profiles."""

from __future__ import annotations

import importlib.resources as resources
import json
from pathlib import Path
from typing import Any

from openrv.core.models import Diagnostic

_ALLOWED_EXPECTATION_KEYS = frozenset(
    {
        "elf_class",
        "machine",
        "endianness",
        "abi",
        "required_base_isa",
        "required_extensions",
        "disallowed_extensions",
        "disallowed_observed_extensions",
        "required_tools",
    }
)


def list_builtin_profiles() -> list[str]:
    """Return sorted names of bundled target profiles."""
    pkg = resources.files("openrv.validation").joinpath("profiles")
    names: list[str] = []
    for entry in pkg.iterdir():
        if entry.name.endswith(".json"):
            names.append(entry.name[:-5])
    return sorted(names)


def list_builtin_profile_details() -> list[dict[str, Any]]:
    """Return sorted metadata summaries for all bundled target profiles."""
    details: list[dict[str, Any]] = []
    for name in list_builtin_profiles():
        profile, source, err = load_profile(name)
        if err is not None or profile is None:
            continue
        details.append(
            {
                "name": profile["name"],
                "description": profile.get("description"),
                "source": source,
                "schema_version": profile.get("schema_version"),
                "notes": profile.get("notes"),
            }
        )
    return details


def validate_profile_schema(profile: Any, source: str) -> Diagnostic | None:
    """Validate basic structure and field types of a loaded profile dictionary."""
    if not isinstance(profile, dict):
        return Diagnostic(
            level="error",
            code="invalid_profile",
            message=f"Target profile '{source}' must be a JSON object.",
        )

    name = profile.get("name")
    if not isinstance(name, str) or not name.strip():
        return Diagnostic(
            level="error",
            code="invalid_profile",
            message=f"Target profile '{source}' is missing a non-empty string 'name' field.",
        )

    expectations = profile.get("expectations")
    if not isinstance(expectations, dict):
        return Diagnostic(
            level="error",
            code="invalid_profile",
            message=f"Target profile '{source}' must contain an 'expectations' object.",
        )

    unknown_keys = sorted(set(expectations.keys()) - _ALLOWED_EXPECTATION_KEYS)
    if unknown_keys:
        return Diagnostic(
            level="error",
            code="invalid_profile",
            message=(
                f"Target profile '{source}' contains unsupported expectation key(s): "
                f"{', '.join(unknown_keys)}."
            ),
            hint=f"Supported keys: {', '.join(sorted(_ALLOWED_EXPECTATION_KEYS))}.",
        )

    for list_key in (
        "required_extensions",
        "disallowed_extensions",
        "disallowed_observed_extensions",
        "required_tools",
    ):
        if list_key in expectations:
            val = expectations[list_key]
            if not isinstance(val, list) or not all(isinstance(item, str) and item.strip() for item in val):
                return Diagnostic(
                    level="error",
                    code="invalid_profile",
                    message=f"Profile field 'expectations.{list_key}' must be a list of non-empty strings.",
                )

    for str_key in ("elf_class", "machine", "endianness", "required_base_isa"):
        if str_key in expectations and not (
            isinstance(expectations[str_key], str) and expectations[str_key].strip()
        ):
            return Diagnostic(
                level="error",
                code="invalid_profile",
                message=f"Profile field 'expectations.{str_key}' must be a non-empty string.",
            )

    if "abi" in expectations:
        abi_val = expectations["abi"]
        valid_str = isinstance(abi_val, str) and bool(abi_val.strip())
        valid_list = (
            isinstance(abi_val, list)
            and len(abi_val) > 0
            and all(isinstance(item, str) and item.strip() for item in abi_val)
        )
        if not (valid_str or valid_list):
            return Diagnostic(
                level="error",
                code="invalid_profile",
                message="Profile field 'expectations.abi' must be a non-empty string or list of strings.",
            )

    return None


_MAX_PROFILE_BYTES = 1 * 1024 * 1024  # 1 MiB ceiling for JSON target profiles


def load_profile(profile_ref: str) -> tuple[dict[str, Any] | None, str | None, Diagnostic | None]:
    """Load a target profile by built-in name or JSON file path.

    Returns ``(profile_dict, source_label, error_diagnostic)``.
    """
    builtins = list_builtin_profiles()
    ref_path = Path(profile_ref)

    if profile_ref in builtins and not ref_path.is_file():
        resource = resources.files("openrv.validation").joinpath("profiles", f"{profile_ref}.json")
        try:
            raw_text = resource.read_text(encoding="utf-8")
            profile = json.loads(raw_text)
        except (OSError, json.JSONDecodeError) as exc:
            return None, None, Diagnostic(
                level="error",
                code="invalid_profile",
                message=f"Failed to load built-in profile '{profile_ref}': {exc}",
            )
        source = f"builtin:{profile_ref}"
        err = validate_profile_schema(profile, source)
        if err is not None:
            return None, source, err
        return profile, source, None

    if not ref_path.exists():
        hint = f"Available built-in profiles: {', '.join(builtins)}." if builtins else None
        return None, None, Diagnostic(
            level="error",
            code="profile_not_found",
            message=f"Target profile '{profile_ref}' was not found as a built-in profile or file path.",
            hint=hint,
        )

    if not ref_path.is_file():
        return None, None, Diagnostic(
            level="error",
            code="invalid_profile",
            message=f"Target profile path is not a regular file: {profile_ref}",
        )

    try:
        file_size = ref_path.stat().st_size
        if file_size > _MAX_PROFILE_BYTES:
            return None, str(ref_path), Diagnostic(
                level="error",
                code="invalid_profile",
                message=(
                    f"Target profile '{ref_path}' exceeds maximum supported size "
                    f"({file_size} bytes > {_MAX_PROFILE_BYTES} bytes)."
                ),
            )
        raw_text = ref_path.read_text(encoding="utf-8")
        profile = json.loads(raw_text)
    except UnicodeDecodeError as exc:
        return None, str(ref_path), Diagnostic(
            level="error",
            code="invalid_profile",
            message=f"Target profile '{ref_path}' is not valid UTF-8 text: {exc}",
        )
    except (json.JSONDecodeError, RecursionError) as exc:
        return None, str(ref_path), Diagnostic(
            level="error",
            code="invalid_profile",
            message=f"Target profile '{ref_path}' is not valid JSON: {exc}",
        )
    except OSError as exc:
        return None, str(ref_path), Diagnostic(
            level="error",
            code="io_error",
            message=f"Failed to read target profile '{ref_path}': {exc.strerror or exc}",
        )

    err = validate_profile_schema(profile, str(ref_path))
    if err is not None:
        return None, str(ref_path), err

    return profile, str(ref_path), None
