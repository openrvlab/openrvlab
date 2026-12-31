"""Safe subprocess execution helpers using argument arrays only."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

DEFAULT_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class CommandResult:
    """Captured result from an external tool invocation."""

    command: list[str]
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool = False
    error: str | None = None

    @property
    def ok(self) -> bool:
        return not self.timed_out and self.error is None and self.returncode == 0


def run_tool(
    args: Sequence[str],
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    env: Mapping[str, str] | None = None,
) -> CommandResult:
    """Execute an external tool safely without a shell.

    Parameters
    ----------
    args:
        Sequence of command and argument strings. Passing a bare string is
        rejected to prevent accidental shell-style invocation.
    timeout:
        Maximum runtime in seconds before terminating the subprocess.
    env:
        Optional replacement environment mapping for the subprocess.
    """
    if isinstance(args, (str, bytes)):
        raise TypeError("args must be a sequence of strings, not a bare string")

    argv = list(args)
    if not argv:
        raise ValueError("args must not be empty")
    if not all(isinstance(part, str) for part in argv):
        raise TypeError("all command arguments must be strings")

    effective_env: dict[str, str] | None
    if env is None:
        effective_env = os.environ.copy()
        effective_env["LC_ALL"] = "C"
        effective_env["LANG"] = "C"
    else:
        effective_env = dict(env)

    try:
        completed = subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=effective_env,
        )
        return CommandResult(
            command=argv,
            returncode=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else (exc.stdout or b"").decode("utf-8", errors="replace")
        stderr = exc.stderr if isinstance(exc.stderr, str) else (exc.stderr or b"").decode("utf-8", errors="replace")
        return CommandResult(
            command=argv,
            returncode=None,
            stdout=stdout,
            stderr=stderr,
            timed_out=True,
            error=f"command timed out after {timeout}s",
        )
    except FileNotFoundError:
        return CommandResult(
            command=argv,
            returncode=None,
            stdout="",
            stderr="",
            error=f"executable not found: {argv[0]}",
        )
    except PermissionError:
        return CommandResult(
            command=argv,
            returncode=None,
            stdout="",
            stderr="",
            error=f"permission denied executing: {argv[0]}",
        )
    except OSError as exc:
        return CommandResult(
            command=argv,
            returncode=None,
            stdout="",
            stderr="",
            error=f"failed to execute {argv[0]}: {exc.strerror or exc}",
        )
