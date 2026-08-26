"""Secret-safe formatting for deployment process commands.

The real argv must still reach ``subprocess.Popen`` so vLLM can authenticate
requests.  Anything human-visible, including a ``CalledProcessError``, gets a
copy with sensitive option values replaced first.
"""

from __future__ import annotations

import shlex
from collections.abc import Iterable


REDACTED = "[REDACTED]"
SENSITIVE_OPTIONS = frozenset({"--api-key"})


def redact_command(argv: Iterable[object]) -> list[str]:
    """Return a printable argv with sensitive option values removed."""
    redacted: list[str] = []
    redact_next = False

    for value in argv:
        argument = str(value)
        if redact_next:
            redacted.append(REDACTED)
            redact_next = False
            continue

        option, separator, _option_value = argument.partition("=")
        if option not in SENSITIVE_OPTIONS:
            redacted.append(argument)
            continue

        if separator:
            redacted.append(f"{option}={REDACTED}")
        else:
            redacted.append(option)
            redact_next = True

    return redacted


def format_command(argv: Iterable[object]) -> str:
    """Format an argv for logs without exposing sensitive option values."""
    return shlex.join(redact_command(argv))
