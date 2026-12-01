#!/usr/bin/env python3
"""Claude Code's status line, which also keeps the plan's usage for the factory's board.

The figures `/usage` shows (how much of the 5-hour session and of the week is used, and when each starts again) reach
a script in one documented way only: the status line's input, `rate_limits` (`five_hour`, `seven_day`, each with
`used_percentage` and `resets_at`, Unix seconds; code.claude.com/docs/en/statusline). So this is the status line
(~/.claude/settings.json `statusLine`), and it writes what it is given to ~/.factory-floor/usage.json (one plan, so one
record for every project on this computer; FACTORY_FLOOR_HOME names another folder), which the board's server hands to
the board and the floor.

Only a session with someone at it has a status line: the board's sessions with nobody at it (`claude -p`) don't, so
the figures are as fresh as the last answer in a terminal, and the board says how old they are. A window may be
missing (none yet in this session, or it has started again); nothing is ever written over with less than was known.
It prints one line for the terminal and never fails: a status line that errors shows nothing.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

OUT = Path(os.environ.get('FACTORY_FLOOR_HOME') or Path.home() / '.factory-floor') / 'usage.json'


def windows(given) -> dict:
    out = {}
    for name, w in (given or {}).items() if isinstance(given, dict) else ():
        try:
            out[name] = {'used': round(float(w['used_percentage']), 1), 'resets': int(w['resets_at'])}
        except (KeyError, TypeError, ValueError):
            continue
    return out


def keep(found: dict) -> None:
    """Writes the figures when they changed, or once a minute so the board knows they are fresh."""
    try:
        was = json.loads(OUT.read_text())
    except (OSError, ValueError):
        was = {}
    now = time.time()
    for name, w in (was.get('windows') or {}).items():      # a window not given this time is kept as it was: after
        if name not in found and isinstance(w, dict):       # the 5-hour session starts again, Claude Code may pass only
            found[name] = w                                 # the week for a while; the board says when
    if was.get('windows') == found and now - float(was.get('at') or 0) < 60:
        return
    OUT.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = OUT.with_name(f'.usage.{os.getpid()}.tmp')
    tmp.write_text(json.dumps({'at': round(now), 'windows': found}))
    os.replace(tmp, OUT)


def when(t: int) -> str:
    at = time.localtime(t)
    clock = time.strftime('%-I:%M%p', at).lower().replace(':00', '')
    return clock if time.strftime('%Y%m%d', at) == time.strftime('%Y%m%d') else time.strftime('%a ', at) + clock


def main() -> None:
    try:
        given = json.loads(sys.stdin.read() or '{}')
    except ValueError:
        given = {}
    found = windows(given.get('rate_limits') if isinstance(given, dict) else None)
    if found:
        try:
            keep(found)
        except OSError:
            pass
    model = ((given.get('model') or {}).get('display_name') or '') if isinstance(given, dict) else ''
    said = [model] if model else []
    for name, label in (('five_hour', 'session'), ('seven_day', 'week')):
        w = found.get(name)
        if w:
            said.append(f"{label} {w['used']:.0f}% · resets {when(w['resets'])}")
    print('  ·  '.join(said))


if __name__ == '__main__':
    try:
        main()
    except Exception:
        print('')
