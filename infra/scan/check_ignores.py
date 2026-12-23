# Author: Animesh Kumar Dubey
"""Fails when an accepted finding in grype.yaml has no reason, no last day, or is out of date."""

from __future__ import annotations

import re
import sys
from datetime import UTC, date, datetime
from pathlib import Path


def problems(text: str, today: date) -> list[str]:
    found = []
    reason = until = None
    for number, line in enumerate(text.splitlines(), 1):
        if match := re.match(r"\s*# reason: (.+)", line):
            reason = match.group(1)
        elif match := re.match(r"\s*# until: (\d{4}-\d{2}-\d{2})", line):
            until = date.fromisoformat(match.group(1))
        elif match := re.match(r"\s*- vulnerability: (\S+)", line):
            name = f"line {number}: {match.group(1)}"
            if not reason or not until:
                found.append(f"{name} needs a '# reason:' and an '# until:' line above it")
            elif until < today:
                found.append(f"{name} was accepted only until {until}")
            reason = until = None
    return found


if __name__ == "__main__":
    # The example in the file's header is commented out twice, so it never matches.
    result = problems(Path(sys.argv[1]).read_text(), datetime.now(UTC).date())
    print("\n".join(result) or "Accepted findings are in order.")
    raise SystemExit(1 if result else 0)
