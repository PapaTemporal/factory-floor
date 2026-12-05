#!/usr/bin/env python3
"""The factory's spine: it keeps the state, moves each job from stage to stage, runs the checks and the merge,
and says what to do next. The orchestrator (the session running /factory) is its hands for the two things only
a session can do: spawn agents, and talk to the person.

  F="python3 <main checkout>/factory/factory.py"
  (the base branch, below: the branch everything merges into, config.json's `base`, "main" unless it says another)

  The loop
    $F open <words> <title>     a new job, the request on stdin; prints its id, then its first step
    $F step <id> [<station>]    move the job as far as it goes by itself and print what to do next. Name the
                                station whose agent just came back (builder, review-ux, …). --resume: none of
                                this job's agents is running any more (a new session); ask again for what's missing
    $F gate <id> [--full]       run factory/checks.sh on the job's branch → round-<n>/checks.md
    $F queue                    every unfinished job and what it waits for; how much room there is
    $F take                     tick the first waiting line of backlog.md (one told to run first) and print it
    $F backlog                  the list of requests waiting (backlog.md; the board's To do)
    $F add                      one more request on that list, the words on stdin

  A person's answers (the words on stdin)
    $F answer <id>              a job with questions goes back to intake with the answer
    $F rework <id>              a job that waits for a person goes back to its builder with the note
    $F answer <id> --quinn      the same, answered by Quinn for the person (the board's server, standin.py)
    $F overrule <id>            the person's own answer over Quinn's: back to intake if nothing is built on it yet
    $F agree <id>               the person would have answered as Quinn did
    $F approve <id>             a job that waits for a person goes to the merge queue: a person's yes
    $F drop <id>                a job is given up, at any stage before its merge (its branch is kept)
    $F hold <id> / go <id>      a person puts a job on hold where it is (nothing steps it), and carries it on
    $F release [<id>]           jobs on hold whose other job is merged go back to intake, and their first step
                                is printed; naming one takes it off hold now: a person's "don't wait"
    $F retry <id>               a job that waits only because a reviewer didn't deliver: ask that reviewer again
    $F report <id> <station|unsure> [--label <l>]   a problem found in a merged job (the words on stdin): a lesson
                                for the station that should have caught it, or for every one that passed it

  What the factory learnt (lessons/, from every review, decision, failed check and report)
    $F lessons [--backfill]     each station's lessons, the hints given lately; --backfill reads lessons-seed.json, if any
    $F lessons dismiss|keep|restore|use <station> <label>    the person's choice on one lesson (keep: permanent)
    $F lessons for <id> <station>    the labels:, lessons: and hints: lines that station's prompt would get now

  This session, this computer
    $F models <alias …>         the models this session can spawn, as its Agent tool offers them
    $F estimates [--backfill]   the ledger's levels (points, and areas split off): how long jobs like each took
    $F refused <alias>          a model the Agent tool refused to spawn: not used until its next test passes
    $F probe [<alias>]          ask a model config.json watches for one word, to see the plan still has it
    $F builder <id> <agent>     what reaches the job's builder again (its agent id)
    $F machine [--again]        how many jobs and heavy commands at once (measured once, kept in machine.json)
    $F heavy <command …>        run a compile or a whole suite when this computer has room for one
    $F checks [--full]          a builder's own run of factory/checks.sh, from its worktree; nothing is recorded
    $F await <pid>              wait, up to nine minutes, for a background command to end (say it again if it hasn't)
    $F turn <who> / give <who>  the merge turn (step takes and gives it for jobs; `rebuild` for a rebuild)
    $F rebuild                  run config.json's `rebuild` commands, if it has any, when no job is merging
    $F land <branch> [--keep]   a change made by hand, onto the base branch the way a job goes: waits for the merge turn,
                                brings the branch up to date, merges it, tidies up; the board starts again by itself
    $F rebuilt                  it has been rebuilt by hand (`rebuild` says so itself)
    $F show                     the board in a few lines
    $F doctor                   whether everything the factory needs is in place, and how to put right what isn't
    $F url                      the board's address on this computer
    $F --version                this factory's version

What `step` prints, one instruction a line (indented lines under it are the agent's prompt, word for word):
    SPAWN <agent> model=<m> effort=<e> description="…"     spawn it (<agent> is config.json's `agent_prefix` and the station;
                                                           a station may be named with or without it everywhere)
    SEND <builder>                                         SendMessage the prompt to the job's builder
    RUN <command>                                          run it in the background; when it exits, step the job again
    WAIT <why>                                             nothing to do for this job now
    TELL <what>                                            say this to the person

The board is served by factory/serve.py, where a person's decisions can also be made on the page.

Only Python's standard library, and git. The stages and the moves between them are MOVES, below; what is
routed where, how many rounds, and what a branch may not touch are in factory/config.json.
"""
from __future__ import annotations

import fnmatch
import json
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

# every move a job can make; anything else is refused
MOVES = {
    'intake':      {'needs-info', 'on-hold', 'spec', 'dropped'},
    'needs-info':  {'intake', 'dropped'},
    'on-hold':     {'intake', 'dropped'},                    # it builds on a job that isn't merged yet
    'spec':        {'build', 'dropped', 'intake'},            # back to intake only when the person overrules Quinn's answer for them
    'build':       {'gate', 'needs-human', 'dropped'},
    'gate':        {'review', 'build', 'needs-human', 'dropped'},
    'review':      {'approve', 'build', 'needs-human', 'dropped'},
    'approve':     {'merge', 'needs-human', 'dropped'},
    'merge':       {'merged', 'gate', 'needs-human'},
    'needs-human': {'build', 'merge', 'review', 'dropped'},
}
RUNNING = ['intake', 'spec', 'build', 'gate', 'review', 'approve', 'merge']
WAITING = ['needs-info', 'needs-human']
HELD = ['on-hold']                                           # waits for another job, not for a person
EFFORT = ['low', 'medium', 'high', 'xhigh', 'max']
TIERS = ['standard', 'strong', 'top']                        # each stands for a model on config.json's ladder


# ── where things are ─────────────────────────────────────────────────────────────────────────────────────────
def home() -> Path:
    """The main checkout's factory/ folder, also when this copy of the script is in a job's worktree. FACTORY_HOME
    names another (serve.py --test: a board of its own, in the folder the test runs from)."""
    if os.environ.get('FACTORY_HOME'):
        return Path(os.environ['FACTORY_HOME']).resolve()
    here = Path(__file__).resolve().parent
    try:
        common = subprocess.run(['git', '-C', str(here), 'rev-parse', '--git-common-dir'],
                                capture_output=True, text=True, check=True).stdout.strip()
        main = (here / common).resolve().parent / 'factory'
        if main.is_dir():
            return main
    except (OSError, subprocess.CalledProcessError):
        pass
    return here


HOME = home()
MAIN = HOME.parent
BOARD = HOME / 'board.json'
SELF = f'python3 "{HOME / "factory.py"}"'


def version() -> str:
    try:
        return (HOME / 'VERSION').read_text().strip()
    except OSError:
        return ''


# ── config.json, and what holds where it says nothing ────────────────────────────────────────────────────────
DEFAULT_ROUTING = {
    'intake':          {'small': 'top medium',      'standard': 'top medium',      'hard': 'top medium'},
    'spec-writer':     {'small': 'top high',        'standard': 'top high',        'hard': 'top high'},
    'builder':         {'small': 'standard medium', 'standard': 'strong high',     'hard': 'strong xhigh'},
    'review-security': {'small': 'strong high',     'standard': 'strong high',     'hard': 'strong high'},
    'review-code':     {'small': 'standard high',   'standard': 'standard high',   'hard': 'strong high'},
    'review-ux':       {'small': 'standard medium', 'standard': 'standard medium', 'hard': 'standard high'},
    'review-ui':       {'small': 'standard medium', 'standard': 'standard medium', 'hard': 'standard high'},
    'approver':        {'small': 'strong high',     'standard': 'strong high',     'hard': 'strong high'},
}
DEFAULT_REVIEWER = {'small': 'standard high', 'standard': 'standard high', 'hard': 'strong high'}     # one config.json adds
DEFAULTS = {
    'base': 'main',                                           # the branch everything merges into
    'agent_prefix': 'factory-',                               # what .claude/agents/ files are called by, before the station
    'port': 8765,                                             # the board's (the paired devices' encrypted one is the next)
    'share': False,                                           # true: other devices on a trusted network may sign in
    'rounds': 5,
    'ladder': ['opus', 'sonnet'],                             # the models, most capable first
    'tiers': {},                                              # which of them top, strong and standard are: worked out below
    'escalate_up_to': 'strong',
    'watch': {},
    'routing': DEFAULT_ROUTING,
    'needs_strong': ['intake', 'spec-writer', 'review-security', 'approver', 'builder:hard'],
    'reviewers': {'security': 'always', 'code': 'always', 'ux': 'ui', 'ui': 'ui'},
    'surfaces': {'ui': ['*.html', '*.css', '*.scss', '*.sass', '*.less', '*.jsx', '*.tsx', '*.vue', '*.svelte', '*.astro']},
    'links': [],                                              # what a worktree is linked to in the main checkout
    'notes': ['*.md', '*.txt', 'docs/*'],                     # not code: never a reason to wake a builder to catch up
    'app_paths': [],                                          # where a change means the thing has to be rebuilt ([]: any code)
    'rebuild': [],                                            # the commands that rebuild it; none: nothing is ever rebuilt
    'rebuild_name': 'the app',
    'talk': {'model': 'opus', 'effort': 'medium'},
    'standin': {'on': True, 'model': 'opus', 'effort': 'medium'},
    'lessons': {},
    'runner': ['claude', '-p', '{prompt}', '--permission-mode', 'auto', '--model', 'sonnet', '--effort', 'medium'],
    'runner_env': {'CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS': '10800000'},
    'prices_usd_per_mtok': {},
}
CONFIG_ERROR = ''                                             # why config.json can't be used; `doctor` says it, nothing else runs


def load_config() -> dict:
    """config.json over the defaults above. A key it leaves out, or gives as another kind of thing than it is, has its
    default: a missing setting is never an error. A file that doesn't parse is one, said by `doctor` and by whatever runs."""
    global CONFIG_ERROR
    given: dict = {}
    try:
        given = json.loads((HOME / 'config.json').read_text()) if (HOME / 'config.json').exists() else {}
        if not isinstance(given, dict):
            given, CONFIG_ERROR = {}, f"{HOME / 'config.json'} is not a JSON object ({{…}})"
    except (OSError, ValueError) as e:
        CONFIG_ERROR = f"{HOME / 'config.json'} can't be read: {e}"
    c = dict(given)
    for k, v in DEFAULTS.items():
        x = given.get(k)
        c[k] = x if k in given and isinstance(x, type(v)) and not (isinstance(x, bool) and not isinstance(v, bool)) else v
    if isinstance(given.get('rebuild'), str):                 # one command is as good as a list of one
        c['rebuild'] = [given['rebuild']]
    for k in ('ladder', 'rebuild', 'links', 'notes', 'app_paths', 'needs_strong', 'runner'):
        c[k] = [x for x in c[k] if isinstance(x, str) and x]
    c['protected'] = [x for x in given['protected'] if isinstance(x, str)] if isinstance(given.get('protected'), list) else None
    c['ladder'] = c['ladder'] or list(DEFAULTS['ladder'])
    c['reviewers'] = {k: v for k, v in c['reviewers'].items() if re.fullmatch(r'[a-z0-9][a-z0-9-]*', k) and isinstance(v, str)}
    c['surfaces'] = {k: [g for g in v if isinstance(g, str)] for k, v in c['surfaces'].items() if isinstance(v, list)}
    for when in c['reviewers'].values():                      # a surface only a reviewer names: intake's word decides
        if when != 'always':
            c['surfaces'].setdefault(when, [])
    ladder, t = c['ladder'], c['tiers']
    strong = 'opus' if 'opus' in ladder else ladder[1] if len(ladder) > 2 else ladder[0]
    c['tiers'] = {k: t[k] if t.get(k) in ladder else d for k, d in (('top', ladder[0]), ('strong', strong), ('standard', ladder[-1]))}
    if c['escalate_up_to'] not in TIERS:
        c['escalate_up_to'] = DEFAULTS['escalate_up_to']
    c['watch'] = {k: v for k, v in c['watch'].items() if isinstance(v, dict)}
    for k in ('base', 'agent_prefix'):                        # these reach git and file names
        if not re.fullmatch(r'(?!-)[A-Za-z0-9._/-]+' if k == 'base' else r'[A-Za-z0-9_-]*', c[k]) or '..' in c[k]:
            CONFIG_ERROR = CONFIG_ERROR or f"config.json's `{k}` can't be {c[k]!r}"
            c[k] = DEFAULTS[k]
    if not 1024 <= c['port'] <= 65534:
        CONFIG_ERROR = CONFIG_ERROR or f"config.json's `port` has to be between 1024 and 65534, not {c['port']}"
        c['port'] = DEFAULTS['port']
    if c['protected'] is None:
        c['protected'] = ['factory/*', f".claude/agents/{c['agent_prefix']}*", '.claude/skills/factory*/*']
    words = lambda x, n: re.sub(r'[\x00-\x1f\x7f]+', ' ', x).strip()[:n].strip() if isinstance(x, str) else ''
    c['name'] = words(given.get('name'), 60) or MAIN.name
    c['rebuild_name'] = words(c['rebuild_name'], 60) or DEFAULTS['rebuild_name']
    return c


CONFIG = load_config()
BASE = CONFIG['base']                                         # the branch everything merges into
PREFIX = CONFIG['agent_prefix']
NAME = CONFIG['name']                                         # the project, as a person reads it
THING = re.sub(r'^The ', 'the ', CONFIG['rebuild_name'])      # what is rebuilt, as a person reads it in a sentence
IDENT = hashlib.sha256(str(MAIN).encode()).hexdigest()[:10]   # this project among the others on this computer
now = lambda: datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
folder = lambda id: HOME / 'jobs' / id
tree = lambda id: MAIN / '.claude' / 'worktrees' / f'factory-{id}'


class Refused(Exception):
    pass


def stop(why: str, code: int = 1):
    print(why, file=sys.stderr)
    sys.exit(code)


def git(where, *args, check=True) -> subprocess.CompletedProcess:
    r = subprocess.run(['git', '-C', str(where), *args], capture_output=True, text=True)
    if check and r.returncode:
        raise Refused(f"git {' '.join(args)}: {(r.stderr or r.stdout).strip()}")
    return r


# ── one at a time ────────────────────────────────────────────────────────────────────────────────────────────
@contextmanager
def lock(name: str, wait: bool = True, where: Path | None = None):
    import fcntl                                              # macOS and Linux: `unsupported` says so anywhere else
    f = open((where or HOME) / name, 'a+')
    try:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            got = True
        except OSError:
            got = False
        yield got
    finally:
        f.close()


def unsupported() -> str:
    """Why the factory can't run on this computer, or ''."""
    if os.name != 'posix':
        return 'The factory runs on macOS and Linux. On Windows, use it inside WSL.'
    if sys.version_info < (3, 9):
        return f'The factory needs Python 3.9 or newer; this is {sys.version.split()[0]}.'
    return ''


def floor_home() -> Path:
    """What every project's factory on this computer shares, per person: the heavy commands' turns and the plan's usage.
    ~/.factory-floor, only its owner's; FACTORY_FLOOR_HOME names another. A home that can't be written: this factory's own."""
    d = Path(os.environ.get('FACTORY_FLOOR_HOME') or Path.home() / '.factory-floor')
    try:
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.access(d, os.W_OK | os.X_OK):
            return d
    except OSError:
        pass
    return HOME


# ── this computer ────────────────────────────────────────────────────────────────────────────────────────────
def memory_gb() -> float | None:
    try:
        return os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 2 ** 30
    except (AttributeError, ValueError, OSError):
        pass
    try:                                                     # macOS, where sysconf doesn't say
        return int(subprocess.run(['sysctl', '-n', 'hw.memsize'], capture_output=True, text=True, timeout=5).stdout) / 2 ** 30
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    try:                                                     # Linux, where sysconf doesn't say
        m = re.search(r'^MemTotal:\s+(\d+) kB', Path('/proc/meminfo').read_text(), re.M)
        return int(m[1]) / 2 ** 20 if m else None
    except OSError:
        return None


def machine(again: bool = False) -> dict:
    """What this computer can take. A job is a builder running its tests; a heavy command is a compile or a
    whole suite. Worked out once and kept: change the numbers in machine.json if they turn out wrong."""
    path = HOME / 'machine.json'
    if path.exists() and not again:
        try:
            return json.loads(path.read_text())
        except ValueError:
            pass
    cores, mem = os.cpu_count() or 2, memory_gb()
    m = {
        'jobs': max(1, min(cores // 2, int((mem or 8) // 8), 6)),       # two cores and 8 GB a job
        'heavy': max(1, min(cores // 8, int((mem or 8) // 32))),        # eight cores and 32 GB a compile
        'cores': cores, 'memory_gb': round(mem) if mem else None, 'measured': now(),
    }
    path.write_text(json.dumps(m, indent=2) + '\n')
    return m


def run_command(command: list[str]) -> int:
    try:
        return subprocess.call(command, env={**os.environ, 'FACTORY_HEAVY': '1'})
    except OSError as e:
        print(f'factory: {command[0]}: {e.strerror}', file=sys.stderr)
        return 127


def heavy(command: list[str]) -> int:
    if not command:
        stop('heavy: which command?')
    if os.environ.get('FACTORY_HEAVY'):                       # inside another heavy command already: its turn covers this one
        return run_command(command)
    slots, said, where = int(machine().get('heavy') or 1), False, floor_home()
    while True:
        for i in range(slots):                                # taken in turns by every project on this computer
            with lock(f'.heavy-{i}.lock', wait=False, where=where) as mine:
                if mine:
                    return run_command(command)
        if not said:
            print('factory: waiting for room to run a heavy command…', file=sys.stderr, flush=True)
            said = True
        time.sleep(3)


# ── the board ────────────────────────────────────────────────────────────────────────────────────────────────
def read() -> dict:
    try:
        b = json.loads(BOARD.read_text())
    except (OSError, ValueError):
        b = {}
    b.setdefault('jobs', [])
    return b


@contextmanager
def board():
    """Read the board, change it, write it back whole: under the lock, and swapped in, never half-written.
    Left as it was if what's inside gives up. Nothing slow happens inside: checks run between two of these."""
    with lock('.board.lock'):
        b = read()
        yield b
        tmp = HOME / 'board.tmp'
        tmp.write_text(json.dumps(b, indent=2, ensure_ascii=False) + '\n')
        os.replace(tmp, BOARD)


def job(b: dict, id: str) -> dict:
    for j in b['jobs']:
        if j['id'] == id or j['id'].split('-')[0] == id:
            return j
    stop(f'no job {id} on the board')


def header(path: Path) -> dict:
    """The KEY: value lines a file opens with, up to its first blank line."""
    out = {}
    try:
        for l in path.read_text().splitlines():
            if not l.strip():
                break
            k, _, v = l.partition(':')
            out[k.strip().upper()] = v.strip()
    except OSError:
        pass
    return out


def line(path: Path, n: int = 1) -> str | None:
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return None
    return lines[n - 1].strip() if len(lines) >= n else ''


def again(d: Path) -> str:
    """A job's intake read again (after an answer, a hold, or a HOLD refused) starts from its last reading, not from
    nothing: reading the code and the board afresh each time takes minutes where the answer needs one."""
    old = sorted(d.glob('intake-*.md'), key=lambda f: int(re.sub(r'\D', '', f.stem) or 0))
    if not old:
        return ''
    return (f'again: {old[-1]} is your last reading of this job, and {d / "answers.md"} what came since. Start from it: '
            f'keep what still stands (size, points, area, risk, surfaces, where it lands) and check only what the new '
            f'answer or note changes. Read code again only for that, and of the board only the jobs that moved since.')


def aside(d: Path, name: str):
    """An earlier intake or decision is history: intake.md → intake-1.md."""
    f = d / f'{name}.md'
    if f.exists():
        f.rename(d / f"{name}-{len(list(d.glob(f'{name}-*.md'))) + 1}.md")


def move(j: dict, stage: str, note: str | None = None):
    if stage not in MOVES.get(j['stage'], ()):
        raise Refused(f"{j['id']}: {j['stage']} → {stage} is not a move the factory makes")
    j['stage'] = stage
    if note is not None:
        j['note'] = note
    j['ended'] = now() if stage not in RUNNING else None
    j['updated'] = now()


def waits_for(b: dict, j: dict, named: str) -> list[str]:
    """The jobs a HOLD names that are still being made: on the board, not this one, not merged or given up, and
    not themselves on hold for this one."""
    out = []
    for word in re.findall(r'\d{3,}(?:-[a-z0-9-]+)?', named.lower()):
        other = next((x for x in b['jobs'] if x['id'] == word or x['id'].split('-')[0] == word.split('-')[0]), None)
        if not other or other is j or other['stage'] in ('merged', 'dropped') or other['id'] in out:
            continue
        todo, seen, circle = [other], set(), False
        while todo:
            x = todo.pop()
            if x['id'] in seen or x['stage'] != 'on-hold':
                continue
            seen.add(x['id'])
            circle = circle or j['id'] in x.get('after', [])
            todo += [y for y in b['jobs'] if y['id'] in x.get('after', [])]
        if not circle:
            out.append(other['id'])
    return out


def held(b: dict) -> list[dict]:
    """The jobs on hold that have nothing left to wait for, and that a person hasn't put on hold themselves: one they
    held stays where it is when what it waited for merges, until they say go."""
    stage = {x['id']: x['stage'] for x in b['jobs']}
    return [j for j in b['jobs'] if j['stage'] == 'on-hold' and not j.get('paused')
            and all(stage.get(d) in ('merged', 'dropped', None) for d in j.get('after', []))]


def release(only: str | None = None, room: int | None = None) -> list[str]:
    """A job on hold goes back to intake when what it waited for is merged (or given up), to be read again
    against what the base branch has now. Naming one takes it off hold whatever it waits for: a person's "don't wait".
    Whoever is handed an id here is the one to step it: the move is made once."""
    out = []
    with board() as b:
        stage = {x['id']: x['stage'] for x in b['jobs']}
        if only:
            j = job(b, only)
            if j['stage'] != 'on-hold':
                stop(f"{j['id']} isn't on hold")
            if j.get('paused'):
                stop(f"{j['id']} was put on hold by a person: {SELF} go {j['id']} first")
        for j in ([j] if only else held(b)):
            if room is not None and len(out) >= room:
                break
            d, after = folder(j['id']), j.get('after', [])
            how = {x: f'is merged: {BASE} has it now' if stage.get(x) == 'merged' else 'is not merged yet' if stage.get(x) not in ('dropped', None)
                   else f'was given up: {BASE} will not have it' for x in after}
            hurry = any(v == 'is not merged yet' for v in how.values())
            with (d / 'answers.md').open('a') as f:
                f.write(f"## {now()[:10]}, from the factory\n\nThis job was on hold. " + ' '.join(f'{x} {v}.' for x, v in how.items())
                        + (f" The person doesn't want to wait any longer: go on with what {BASE} has now, and don't hold for that again."
                           if hurry else '') + '\n\n')
            aside(d, 'intake')
            move(j, 'intake', '')
            j['asked'] = {}
            j.pop('after', None)
            out.append(j['id'])
    return out


def rounds_left(j: dict) -> int:
    return CONFIG['rounds'] - (len(j['rounds']) - j.get('base', 0))


def new_round(j: dict, brief: str = ''):
    j['rounds'].append({'gate': None, 'reviews': {}})
    j['round'] = len(j['rounds'])
    j['brief'] = brief
    (folder(j['id']) / f"round-{j['round']}").mkdir(parents=True, exist_ok=True)


def back_to_build(j: dict, b: dict, brief: str, why: str):
    """Another round if the build has one left, else a person. After two rounds that didn't get through, the
    fix goes to a new, stronger builder."""
    if rounds_left(j) <= 0:
        return move(j, 'needs-human', why)
    move(j, 'build', '')
    new_round(j, brief)
    if j['round'] - j.get('base', 0) == 3 and not j.get('stronger'):
        j['stronger'], j['builder'] = True, ''
        route(j, b)


# ── the right model, and how hard it thinks ──────────────────────────────────────────────────────────────────
up = lambda steps, x, n=1: steps[min(len(steps) - 1, steps.index(x) + n)]


def pick(have: list[str], tier: str, effort: str) -> tuple[str, str, bool]:
    """The model under a tier, or the nearest one this session can spawn: a more capable one first, else a
    less capable one thinking a step harder for each rung lost. Says whether it fell below `strong`."""
    ladder = CONFIG['ladder']
    want = ladder.index(CONFIG['tiers'][tier])
    got = next((k for k in range(want, -1, -1) if ladder[k] in have), None)
    if got is None:
        got = next((k for k in range(want + 1, len(ladder)) if ladder[k] in have), None)
        if got is None:
            raise Refused(f'none of the models in config.json is one this session can spawn: {SELF} models <alias …>')
        effort = up(EFFORT, effort, got - want)
    return ladder[got], effort, got > ladder.index(CONFIG['tiers']['strong'])


def table(s: str, size: str) -> tuple[str, str]:
    """A station's tier and effort for a job of this size: config.json's, else the default for it, else for any reviewer."""
    for rows in (CONFIG['routing'].get(s), DEFAULT_ROUTING.get(s), DEFAULT_REVIEWER):
        for k in (size, 'standard'):
            said = str((rows if isinstance(rows, dict) else {}).get(k) or '').split()
            if len(said) == 2 and said[0] in TIERS and said[1] in EFFORT:
                return said[0], said[1]
    return 'strong', 'high'


def route(j: dict, b: dict):
    """config.json's table → who reviews this job, and each station's model and effort."""
    j['reviewers'] = [r for r, when in CONFIG['reviewers'].items() if when == 'always' or when in j.get('surfaces', [])]
    j['agents'], j['short'] = {}, []
    have = usable(b)
    for s in ['intake', 'spec-writer', 'builder', 'approver'] + [f'review-{r}' for r in j['reviewers']]:
        choose(j, s, have)


def choose(j: dict, s: str, have: list[str]):
    """One station's model and effort, from config.json's table and the models usable now. Asked again when the
    station is spawned, so a model that went away meanwhile (a trial over, its cap reached) isn't asked for."""
    size = j.get('size') or 'standard'
    tier, effort = table(s, size)
    ceiling = TIERS[:TIERS.index(CONFIG['escalate_up_to']) + 1]         # what a step up may reach
    if s.startswith('review-') and s[7:] in j.get('risk', []):          # the review this job's risk sits in
        tier, effort = up(ceiling, tier) if tier in ceiling else tier, max(effort, 'high', key=EFFORT.index)
    if s == 'builder' and j.get('stronger'):                            # sent back twice
        tier, effort = up(ceiling, tier) if tier in ceiling else tier, up(EFFORT, effort)
    model, effort, low = pick(have, tier, effort)
    j.setdefault('agents', {})[s] = f'{model} {effort}'
    short = [x for x in j.get('short', []) if x != s]
    if low and (s in CONFIG['needs_strong'] or f'{s}:{size}' in CONFIG['needs_strong']):
        short.append(s)
    j['short'] = short
    return model, effort


# ── the models config.json watches (one on a trial, one that costs a lot): usable only while the plan has it,
#    its date hasn't passed and what the factory spent on it in the last 7 days is under its cap ─────────────
SEEN = HOME / 'models.json'                                   # what the last test of each said (not in git)


def seen() -> dict:
    try:
        return json.loads(SEEN.read_text())
    except (OSError, ValueError):
        return {}


def saw(alias: str, ok: bool, why: str):
    with lock('.models.lock'):
        s = seen()
        s[alias] = {'ok': ok, 'why': why, 'at': now()}
        SEEN.write_text(json.dumps(s, indent=1) + '\n')
    _why.pop(alias, None)


def model_id(alias: str) -> str:
    full = alias if alias.startswith('claude-') else f'claude-{alias}'
    return next((k for k in CONFIG['prices_usd_per_mtok'] if k.startswith(f'{full}-')), full)


_why: dict[str, tuple[float, str]] = {}                       # a watched model → when it was last judged, and why not


def why_not(alias: str) -> str:
    """Why a watched model isn't to be used now, or '' when it may be (judged at most once a minute: the cap
    reads every agent's record)."""
    if alias in _why and time.time() - _why[alias][0] < 60:
        return _why[alias][1]
    _why[alias] = (time.time(), _why_not(alias))
    return _why[alias][1]


def _why_not(alias: str) -> str:
    w = CONFIG['watch'].get(alias)
    if w is None:
        return ''
    if w.get('until') and now()[:10] > w['until']:
        return f"its time ended on {w['until']}"
    t = seen().get(alias) or {}
    if t.get('ok') is False:
        return t.get('why') or 'the last test of it failed'
    cap = w.get('usd_per_7_days')
    if cap is not None:
        used = spent(model_id(alias), 7, w.get('counted_from', ''))
        if used >= cap:
            return f'the factory spent ${used:.0f} on it in the last 7 days (the cap is ${cap:.0f})'
    return ''


def usable(b: dict) -> list[str]:
    """The models a station may be spawned on now: what a session said it can spawn, and a watched model its last
    test found answering, even where a session didn't name it (one started before it was put back on the ladder names
    what its instructions said then, and the list is the board's, not the session's, so it would keep every job off it);
    less any watched model not to be used now."""
    have = b.get('models') or []
    if not have:
        raise Refused(f'say which models this session can spawn first: {SELF} models <alias …>')
    tested = [m for m in CONFIG['watch'] if (seen().get(m) or {}).get('ok') is True and m in CONFIG['ladder']]
    have = [m for m in CONFIG['ladder'] if m in have or m in tested]
    return [m for m in have if not why_not(m)] or have[-1:]


def probe(alias: str) -> tuple[bool | None, str]:
    """Ask the model for one word in a bare session (no tools, no settings, nothing kept: about a cent) and
    read which model answered. True: it did; False: it was refused, or another model answered; None: can't
    tell (the usage limit, no network), and the last answer stands."""
    import tempfile
    want = model_id(alias)
    with tempfile.TemporaryDirectory() as d:
        try:
            r = subprocess.run(['claude', '-p', 'Reply with the single word ok.', '--model', alias, '--tools', '',
                                '--strict-mcp-config', '--setting-sources', '', '--system-prompt', 'Reply with the single word ok.',
                                '--no-session-persistence', '--output-format', 'json'],
                               cwd=d, capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as e:
            return None, f'the test could not run: {e}'
    said = (r.stdout + r.stderr).strip()
    out = next((json.loads(l) for l in reversed(said.splitlines()) if l.startswith('{') and l.endswith('}')), {})
    answered = list(out.get('modelUsage') or {})
    if not out.get('is_error') and r.returncode == 0 and answered:
        if any(m.startswith(want) for m in answered):
            return True, f'{want} answered'
        return False, f"asked for {alias}, {' and '.join(answered)} answered"
    text = ' '.join(' '.join([l for l in said.splitlines() if not l.startswith('{')] + [str(out.get('result') or '')]).split())[:240] or said[:240]
    if re.search(r"limit|resets|overloaded|rate|network|ENOTFOUND|ECONN|timed? ?out|529|503|502|500", text, re.I) \
            and not re.search(r'unrecognized_model|not_found|not available|access|permission', text, re.I):
        return None, f'no answer to go by: {text}'
    return False, f'refused: {text}'


def test_watched(every: bool = False) -> list[str]:
    """Test each watched model whose last test is older than its `test_every_hours` (or all of them)."""
    done = []
    for alias, w in CONFIG['watch'].items():
        t = seen().get(alias) or {}
        age = time.time() - stamp(t['at']) if t.get('at') else None
        if every or age is None or age > float(w.get('test_every_hours', 6)) * 3600:
            ok, why = probe(alias)
            if ok is None and t:
                why = f"{t.get('why', '')} (then: {why})"
                ok = t.get('ok')
            saw(alias, ok, why)
            done.append(f"{alias}: {'usable' if ok else 'not usable' if ok is False else 'unknown'} — {why}")
    return done


def stamp(at: str) -> float:
    return datetime.strptime(at, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc).timestamp()


# ── what a job cost, from Claude Code's own records (not a documented format: a guess, never an error) ───────
_read: dict[str, tuple[float, int, tuple]] = {}               # an agent's record → its first message, when it began, what it used


def claude_records() -> list[Path]:
    """The records Claude Code keeps of this project's agents; none where it has kept none yet."""
    where = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude') / 'projects' / re.sub(r'[^A-Za-z0-9]', '-', str(MAIN))
    try:
        return list(where.glob('*/subagents/agent-*.jsonl')) if where.is_dir() else []
    except OSError:
        return []


def records() -> list[tuple[str, str, dict]]:
    """Every factory agent's record: its first message, when it began, and each answer's (model, usage, when),
    read again only when the file has changed."""
    out = []
    for path in claude_records():
        try:
            st = path.stat()
            k = str(path)
            if k not in _read or _read[k][:2] != (st.st_mtime, st.st_size):
                with path.open() as f:
                    head = json.loads(f.readline() or '{}')
                    first = (head.get('message') or {}).get('content', '')
                    if not isinstance(first, str):
                        first = ' '.join(x.get('text', '') for x in first if isinstance(x, dict))
                    used = {}
                    if 'folder: ' in first:
                        for l in f:
                            try:
                                d = json.loads(l)
                            except ValueError:
                                continue
                            m = d.get('message')
                            if isinstance(m, dict) and m.get('usage') and m.get('id'):
                                used[m['id']] = (m.get('model'), m['usage'], d.get('timestamp') or '')
                _read[k] = (st.st_mtime, st.st_size, (first, head.get('timestamp') or '', used))
            out.append(_read[k][2])
        except (OSError, ValueError):
            continue
    return out


def usd(model: str, u: dict) -> float:
    p = CONFIG['prices_usd_per_mtok'].get(model)
    if not isinstance(p, dict):
        return 0.0
    at = lambda k: float(p.get(k) or 0)
    hour = (u.get('cache_creation') or {}).get('ephemeral_1h_input_tokens', 0)
    return ((u.get('input_tokens') or 0) * at('input') + (u.get('output_tokens') or 0) * at('output')
            + ((u.get('cache_creation_input_tokens') or 0) - hour) * at('cache_write_5m') + hour * at('cache_write_1h')
            + (u.get('cache_read_input_tokens') or 0) * at('cache_read')) / 1e6


def cost_usd(id: str) -> float | None:
    if not CONFIG['prices_usd_per_mtok']:                     # nothing to work it out from: no guess, rather than $0
        return None
    try:
        mine = f'folder: {folder(id)}'
        return round(sum(usd(m, u) for first, _, used in records() if mine in first for m, u, _ in used.values()), 2)
    except Exception:
        return None


def spent(model: str, days: float, after: str = '') -> float:
    """What the factory's agents spent on a model in the last `days`, and not before `after` (the same guess as a
    job's cost)."""
    since = max(datetime.fromtimestamp(time.time() - days * 86400, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S'), after[:19])
    try:
        return sum(usd(m, u) for first, _, used in records() if 'factory/jobs/' in first
                   for m, u, at in used.values() if m == model and at >= since)
    except Exception:
        return 0.0


def ran_as_asked(b: dict) -> list[str]:
    """A watched model a station was spawned with whose record shows another model answering: the plan no longer
    has it (or quietly gave another), so it is marked not usable until a test says it is again."""
    found = []
    for alias in CONFIG['watch']:
        want, last = model_id(alias), (seen().get(alias) or {})
        for j in b.get('jobs', []):
            for station, ask in (j.get('asked') or {}).items():
                if not isinstance(ask, dict) or ask.get('model') != alias:      # `asked` also counts tries, by stage:round:station
                    continue
                since = max(ask['at'], last.get('at', ''))[:19]          # what a test or this check judged already
                writes = f'{folder(j["id"])}/' + {'intake': 'intake.md', 'spec-writer': 'spec.md', 'builder': 'build.md',
                                                  'approver': 'decision.md'}.get(station, f'round-')
                for first, began, used in records():
                    if f'folder: {folder(j["id"])}' not in first or f'write: {writes}' not in first or began[:19] < since:
                        continue
                    if station.startswith('review-') and f'{station}.md' not in first:
                        continue
                    models = {m for m, _, _ in used.values() if m and not m.startswith('<')}
                    if models and not any(m.startswith(want) for m in models):
                        why = f"{j['id'][:3]}'s {station} was spawned on {alias} and {' and '.join(sorted(models))} answered"
                        saw(alias, False, why)
                        found.append(why)
                        break
    return found


# ── about when a job will be done: what is left of it, each step as long as it took on the jobs before ────────
#    (worked out again as things change). A guess, and it says why: the steps it counts, how long each, and what
#    could make it longer.
DEFAULT_MIN = {'intake': 2, 'spec': 3, 'build-first': 20, 'build-again': 10, 'build-catchup': 3, 'review': 2, 'decision': 1}
STEP_GAP = 1.0                                                # minutes between steps: the session reads, steps, spawns
SAYS = {'intake': 'Intake reads it', 'spec': 'The spec is written', 'build-first': 'The builder builds it',
        'build-again': 'The builder answers the last round', 'build-catchup': f'The builder catches up with {BASE}',
        'gate': 'The checks', 'reviews': 'The reviews', 'decision': 'The approver', 'turn': 'Another job merges first',
        'full': 'The last checks, then the merge', 'limit': 'The usage limit ends', 'you': 'You answer',
        'rest': 'What jobs like it needed besides'}
AHEAD = {'intake': 1.0, 'needs-info': 1.0, 'on-hold': 1.0, 'spec': 1.0, 'build': 0.85, 'needs-human': 0.6, 'gate': 0.35,
         'review': 0.25, 'approve': 0.1, 'merge': 0.1}         # how much of a job's work is usually still ahead of it here
_hist: dict = {}
_git_seen: dict = {}


def _mins(a: str, b: str) -> float:
    return (stamp(b[:19] + 'Z') - stamp(a[:19] + 'Z')) / 60


def history() -> dict:
    """How long each step took before, in minutes: an agent's run from its record (one the usage limit cut short
    isn't counted: it never finished), the checks from their reports; and how often a round sent its job back.
    Read again every ten minutes."""
    if _hist.get('at', 0) > time.time() - 600:
        return _hist
    sizes = {j['id']: j.get('size') or 'standard' for j in read().get('jobs', [])}
    steps: dict = {}
    for first, began, used in records():
        m = re.search(r'^folder: \S*/jobs/([\w-]+)$', first, re.M)
        w = re.search(r'write:\s*\S*?/(intake|spec|build|round-\d+/review-[\w-]+|decision)\.md', first)
        ts = [at for _, _, at in used.values() if at]
        if not (m and w and ts and began) or any((x or '').startswith('<') for x, _, _ in used.values()):
            continue
        kind = re.sub(r'round-\d+/review-[\w-]+', 'review', w.group(1))
        if kind == 'build':
            lines = first.strip().splitlines()
            why = next((l.strip() for l in lines[7:] if not l.strip().startswith(('left:', 'stay:', 'labels:', 'lessons:', 'hints:'))), '')
            kind = 'build-first' if not why else 'build-catchup' if re.match(r'\S+ has moved\.', why) else 'build-again'
        steps.setdefault((kind, sizes.get(m.group(1), 'standard')), []).append(max(0.1, _mins(began, max(ts))))
    gate: dict = {}
    for f in (HOME / 'jobs').glob('*/round-*/checks.md'):
        s = re.search(r'in (\d+) s', f.read_text(errors='replace'))
        if s:
            gate.setdefault(sizes.get(f.parent.parent.name, 'standard'), []).append(int(s.group(1)) / 60)
    full = []                                                 # the whole suite before a merge: the newest runs only, so checks made faster are followed
    for f in sorted((HOME / 'jobs').glob('*/round-*/merge-checks.md'), key=lambda f: f.stat().st_mtime)[-FULL_RUNS:]:
        s = re.search(r'in (\d+) s', f.read_text(errors='replace'))
        if s:
            full.append(int(s.group(1)) / 60)
    done = [r for j in read().get('jobs', []) for r in j.get('rounds', [])[:-1] if r.get('gate')]
    back = sum(1 for r in done if r.get('gate') == 'FAIL' or 'CHANGES' in (r.get('reviews') or {}).values())
    _hist.update(at=time.time(), steps=steps, gate=gate, full=full, again=(back / len(done)) if len(done) >= 4 else 0.35)
    return _hist


def _typical(kind: str, size: str) -> list[float]:
    h = history()['steps']
    mine = h.get((kind, size), [])
    if len(mine) >= 3:
        return mine
    every = [x for (k, _), v in h.items() if k == kind for x in v]
    return every if len(every) >= 3 else [DEFAULT_MIN.get(kind, DEFAULT_MIN.get(kind.split('-')[0], 5))]


def _median(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[len(xs) // 2] if len(xs) % 2 else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2


FULL_RUNS = 10                                                # the last checks before a merge: timed by the newest this many


def _rest(kind: str, size: str, gone: float) -> tuple[float, bool]:
    """What is left of a step already `gone` minutes in: the middle of how long the runs that went past that took,
    less what's gone. Past every one before: a quarter as long again, and it says so."""
    return _left_of(_typical(kind, size), gone)


def _left_of(xs: list[float], gone: float) -> tuple[float, bool]:
    longer = [x for x in xs if x > gone]
    if longer:
        return max(1.0, _median(longer) - gone), False
    return max(5.0, gone * 0.25), True


def _branch(j: dict) -> tuple[str, str]:
    head = git(MAIN, 'rev-parse', '--verify', '-q', j.get('branch') or f"factory/{j['id']}", check=False).stdout.strip()
    base = git(MAIN, 'rev-parse', BASE, check=False).stdout.strip()
    return head, base


def _files(j: dict) -> list[str]:
    """What the job's branch changes, against the base branch."""
    head, base = _branch(j)
    if not head:
        return []
    key = ('files', head, base)
    if key not in _git_seen:
        if len(_git_seen) > 400:
            _git_seen.clear()
        _git_seen[key] = git(MAIN, 'diff', '--name-only', f'{base}...{head}', check=False).stdout.split()
    return _git_seen[key]


def _full_left(j: dict, b: dict) -> tuple[float, bool]:
    """What is left of the last checks of the job that has the merge turn: counted down from when they started
    (`merge_gate.started`; before that was kept, from when it took the turn)."""
    g, t = j.get('merge_gate') or {}, b.get('turn') or {}
    since = g.get('started') if g.get('started') and not g.get('verdict') else t.get('since') if t.get('job') == j['id'] else None
    gone = max(0.0, (time.time() - stamp(since[:19] + 'Z')) / 60) if since else 0.0
    return _left_of([max(x, _checks_min(j, False)) for x in history()['full']] or [_checks_min(j, True)], gone)


def _meets(j: dict, ahead: dict | None) -> list[str]:
    """The code files a job that merges first changes that this job changes too: its builder will catch up after it."""
    if not ahead or ahead['id'] == j['id']:
        return []
    return sorted(set(f for f in _files(j) if is_code(f)) & set(_files(ahead)))


def _behind(j: dict) -> bool:
    """The base branch has changed code the job changes too since its branch was cut: its builder will catch up before the
    merge (anything else the script replays by itself, in seconds)."""
    head, base = _branch(j)
    if not head:
        return False
    key = ('behind', head, base)
    if key not in _git_seen:
        if len(_git_seen) > 400:
            _git_seen.clear()
        _git_seen[key] = git(MAIN, 'merge-base', '--is-ancestor', base, head, check=False).returncode != 0 and bool(overlap(j))
    return _git_seen[key]


def _checks_min(j: dict, full: bool) -> float:
    """The checks: as long as this job's last ones took, else as long as they took for jobs of its size; before a merge,
    at least as long as the whole suite took before the last merges."""
    own = []
    for f in sorted((folder(j['id'])).glob('round-*/checks.md')):
        s = re.search(r'in (\d+) s', f.read_text(errors='replace'))
        if s:
            own.append(int(s.group(1)) / 60)
    xs = own[-1:] or history()['gate'].get(j.get('size') or 'standard') or [2.0]
    m = _median(xs)
    if full and history()['full']:
        m = max(m, _median(history()['full']))
    return max(0.5, m)


def eta(j: dict, b: dict, live: list[dict], stopped_until: float | None, idle: bool, others: dict | None = None,
        depth: int = 0) -> dict | None:
    """About when the job will be merged: the steps left and how long each, the moment if all goes through, and
    the moment if one more round is needed (with how often that has happened). None for a job that is done."""
    stage, size, now_t = j.get('stage'), j.get('size') or 'standard', time.time()
    if stage in ('merged', 'dropped'):
        return None
    left, why, over = [], [], False
    at_now = lambda: next((a for a in live if not a.get('done')), None)

    def step(kind: str, minutes: float):
        left.append([kind, round(minutes, 1)])

    def gone_since(iso: str | None) -> float:
        return max(0.0, (now_t - stamp(iso[:19] + 'Z')) / 60) if iso else 0.0

    def building() -> str:
        return 'build-first' if j.get('round', 1) <= 1 and not j.get('base') and not (j.get('rounds') or [{}])[0].get('gate') else 'build-again'

    def agent_step(kind: str, size_: str):
        nonlocal over
        a = at_now()
        if stopped_until:
            step('limit', max(0.0, (stopped_until - now_t) / 60) + 0.25)
            step(kind, _median(_typical(kind, size_)))
            why.append('The usage limit stopped it; a new agent starts this step again when it ends.')
        elif a:
            rest, past = _rest(kind, size_, gone_since(a.get('started')))
            over |= past
            step(kind, rest)
        else:
            step(kind, _median(_typical(kind, size_)))
            if idle:
                why.append('Nobody is at work on it right now: this counts from when someone picks it up.')

    round_mins = lambda: (_median(_typical('build-again', size)) + _checks_min(j, False) + _reviews_min(j, size) + 3 * STEP_GAP)
    rest_of = {'intake': ['spec', building(), 'gate', 'reviews', 'decision', 'merge'], 'spec': [building(), 'gate', 'reviews', 'decision', 'merge'],
               'build': ['gate', 'reviews', 'decision', 'merge'], 'gate': ['reviews', 'decision', 'merge'], 'review': ['decision', 'merge'],
               'approve': ['merge'], 'merge': []}
    waits = ''
    if stage in ('needs-info', 'needs-human'):
        waits = 'you'
        nxt = ['intake', 'spec', building(), 'gate', 'reviews', 'decision', 'merge'] if stage == 'needs-info' else ['build-again', 'gate', 'reviews', 'decision', 'merge']
        todo = nxt
    elif stage == 'on-hold':
        waits = 'hold'
        todo = ['intake', 'spec', 'build-first', 'gate', 'reviews', 'decision', 'merge']
    else:
        todo = rest_of.get(stage, [])
        if stage == 'intake':
            agent_step('intake', size)
        elif stage == 'spec':
            agent_step('spec', size)
        elif stage == 'build':
            agent_step(building(), size)
        elif stage == 'gate':
            g = _checks_min(j, False)
            step('gate', max(0.5, g - gone_since(j.get('updated'))))
        elif stage == 'review':
            pending = [r for r, v in ((j.get('rounds') or [{}])[-1].get('reviews') or {}).items() if v not in ('PASS', 'CHANGES')]
            longest = max([_median(_typical('review', size))] if pending else [0.0])
            step('reviews', max(0.5, longest - gone_since(j.get('updated'))) if pending else 0.5)
        elif stage == 'approve':
            agent_step('decision', size)
        elif stage == 'merge':
            turn = (b.get('turn') or {}).get('job')
            ahead = next((x for x in b.get('jobs', []) if x['id'] == turn), None) if turn and turn != j['id'] else None
            if turn and turn != j['id']:
                if ahead:                                     # the job merging first: what is left of its last checks
                    rest, _ = _full_left(ahead, b)
                    step('turn', rest + (_median(_typical('build-catchup', ahead.get('size') or 'standard')) if ahead.get('reviewed') and _behind(ahead) else 0))
                else:
                    step('turn', 5.0)                         # a change made by hand: a few minutes
            meets = _meets(j, ahead) if ahead else []
            if meets and not (j.get('reviewed') and at_now()):
                step('build-catchup', _median(_typical('build-catchup', size)))
                why.append(f"It catches up with what {ahead['id'][:3]} merges first: both change "
                           + (meets[0] if len(meets) == 1 else f'{len(meets)} of the same code files') + '.')
            if j.get('reviewed') and at_now():
                agent_step('build-catchup', size)
                todo = ['merge']
            elif turn == j['id']:                             # its own last checks are running: counted down
                rest, past = _full_left(j, b)
                over |= past
                step('full', rest)
                todo = []
            else:
                todo = ['merge']
            if meets:
                todo = ['full'] if todo else []
    for kind in todo:
        if kind == 'full':
            step('full', _checks_min(j, True))
        elif kind == 'merge':
            if _behind(j) and not (stage == 'merge' and j.get('reviewed') and at_now()):
                step('build-catchup', _median(_typical('build-catchup', size)))
            step('full', _checks_min(j, True))
        elif kind == 'gate':
            step('gate', _checks_min(j, False))
        elif kind == 'reviews':
            step('reviews', _reviews_min(j, size))
        else:
            step(kind, _median(_typical(kind, size)))
    total = sum(m for _, m in left) + STEP_GAP * max(0, len(left) - 1)
    # what jobs like it really took: the steps above count only what goes well, the ledger has every round sent back,
    # every catch-up and wait of the jobs before. What it expects beyond the work done so far, less what the steps
    # already count, is added, more of it the earlier the job is (most of a job's setbacks come in its build)
    d = ledger()
    exp = expect(points_of(j), j.get('area', ''), d)
    so_far = worked(j['id']) if stage not in ('on-hold', 'needs-info') else 0.0
    beyond = max(0.0, (exp['work'] - so_far) * AHEAD.get(stage, 1.0) - total)
    if beyond >= 1:
        left.append(['rest', beyond])
        total += beyond
    out = {'left': [[SAYS.get(k, k), m] for k, m in left], 'minutes': round(total), 'why': why, 'waits': waits,
           'points': points_of(j), 'area': j.get('area', ''), 'so_far': round(so_far),
           'level': {k: exp[k] for k in ('level', 'work', 'low', 'high', 'jobs', 'from') if k in exp},
           'first': (d['jobs'].get(j['id']) or {}).get('first')}
    if waits == 'hold':
        after = [x for x in b.get('jobs', []) if x['id'] in j.get('after', [])]
        theirs = [(others or {}).get(x['id']) for x in after]
        if depth > 3 or any(t is None or t.get('waits') == 'you' or t.get('likely') is None for t in theirs):
            out['likely'] = None
            out['why'].append(f"It starts when {' and '.join(x['id'][:3] for x in after) or 'the job it waits for'} has merged, "
                              'and that has no time yet.')
            return out
        start = max(stamp(t['likely']) for t in theirs)
        out['after'] = [x['id'] for x in after]
        out['likely'] = datetime.fromtimestamp(start + total * 60, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    elif waits == 'you':
        out['likely'] = None                                      # the time starts when you answer
    else:
        out['likely'] = datetime.fromtimestamp(now_t + total * 60, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    if over:
        out['why'].append('This step has taken longer than it ever did before, so the time left is a rougher guess.')
    if stage in ('intake', 'spec', 'build', 'gate', 'review', 'on-hold', 'needs-info', 'needs-human'):
        out['chance'] = round(history()['again'], 2)              # how often a round has sent a job back
        out['longer_minutes'] = round(round_mins())
        if out.get('likely'):
            out['longer'] = datetime.fromtimestamp(stamp(out['likely']) + round_mins() * 60, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    return out


def _reviews_min(j: dict, size: str) -> float:
    """The reviewers read at the same time: as long as the slowest of them usually takes."""
    return max(_median(_typical('review', size)), 0.5) * 1.6       # the slowest of several, not the middle one


# ── the factory's experience: how much work a job of each complexity took. It begins as a guess and is refined as
#    jobs are completed. Intake gives a job points (1 2 3 5 8 13) and an area; a level is a number of points, and a number of points in one area
#    once that area has shown it takes clearly longer or shorter than the rest. Each merged job adds its real work
#    time to its level, recent jobs counting more, and the estimate it started with is kept beside it.
LEDGER = HOME / 'estimates.json'                              # not in git: this computer's experience
POINTS = [1, 2, 3, 5, 8, 13]
SEED = {1: 10, 2: 20, 3: 40, 5: 75, 8: 150, 13: 300}          # minutes of work, until there is experience
SIZE_POINTS = {'small': 2, 'standard': 5, 'hard': 8}            # for a job intake gave no points
SPLIT, SPLIT_JOBS, KEEP = 1.6, 3, 20                          # an area splits off at 1.6× its level, from 3 jobs; 20 kept a level


def ledger() -> dict:
    try:
        d = json.loads(LEDGER.read_text())
    except (OSError, ValueError):
        d = {}
    d.setdefault('jobs', {}), d.setdefault('levels', {}), d.setdefault('accuracy', {})
    return d


def keep_ledger(d: dict):
    with lock('.estimates.lock'):
        tmp = LEDGER.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, indent=1) + '\n')
        tmp.replace(LEDGER)


def points_of(j: dict) -> int:
    p = j.get('points')
    return p if p in POINTS else SIZE_POINTS.get(j.get('size') or 'standard', 5)


def worked(id: str) -> float:
    """A job's work so far, in minutes: the time its agents were running (overlaps counted once), and its checks."""
    spans = []
    mine = f'folder: {folder(id)}\n'
    for first, began, used in records():
        ts = [at for _, _, at in used.values() if at]
        if (mine in first + '\n') and began and ts:
            spans.append((stamp(began[:19] + 'Z'), stamp(max(ts)[:19] + 'Z')))
    total, end = 0.0, 0.0
    for a, b in sorted(spans):
        if b > end:
            total += b - max(a, end)
            end = b
    for f in folder(id).glob('round-*/*checks.md'):
        s = re.search(r'in (\d+) s', f.read_text(errors='replace'))
        total += int(s.group(1)) if s else 0
    return total / 60


def _weighted(xs: list[float]) -> float:
    """The middle of a level's jobs (newest first), the newest counting more: half as much eight jobs back. A
    middle, not an average, so one odd job (a demo, a job that sat blocked) doesn't drag the level."""
    pairs = sorted((x, 0.5 ** (i / 8)) for i, x in enumerate(xs))
    half, run = sum(w for _, w in pairs) / 2, 0.0
    for x, w in pairs:
        run += w
        if run >= half:
            return x
    return pairs[-1][0]


def relevel(d: dict) -> dict:
    """Every level again from the jobs done: a level per number of points, and one per area within it where that
    area's jobs differ from the rest of the level by SPLIT or more (from SPLIT_JOBS of them)."""
    done = sorted(((k, v) for k, v in d['jobs'].items() if v.get('done')), key=lambda kv: kv[1]['done']['at'], reverse=True)
    by: dict = {}
    for k, v in done:
        by.setdefault(str(v['points']), []).append((v.get('area') or '', v['done']['work'], k))
    levels = {}

    def describe(rows: list) -> dict:                         # the middle, the middle half's ends, the latest jobs
        ws = sorted(w for _, w, _ in rows)
        return {'work': round(_weighted([w for _, w, _ in rows])), 'jobs': len(rows), 'low': round(ws[len(ws) // 4]),
                'high': round(ws[min(len(ws) - 1, (3 * len(ws)) // 4)]), 'like': [k for _, _, k in rows[:3]]}
    for p, rows in by.items():
        rows = rows[:KEEP]
        levels[p] = describe(rows)
        for area in {a for a, _, _ in rows if a}:
            mine, rest = [r for r in rows if r[0] == area], [r for r in rows if r[0] != area]
            if len(mine) >= SPLIT_JOBS and len(rest) >= 2:
                ratio = _weighted([w for _, w, _ in mine]) / _weighted([w for _, w, _ in rest])
                if ratio >= SPLIT or ratio <= 1 / SPLIT:
                    levels[f'{p}:{area}'] = describe(mine)
    d['levels'] = levels
    pairs = [v for _, v in done if v.get('first')][:10]
    ratios = [v['done']['work'] / max(1, v['first']['work']) for v in pairs]
    d['accuracy'] = {'last': len(ratios), 'within': sum(1 for r in ratios if 1 / 1.3 <= r <= 1.3),
                     'middle': round(sorted(ratios)[len(ratios) // 2], 2) if ratios else None}
    return d


def expect(points: int, area: str, d: dict | None = None) -> dict:
    """The work a job of these points in this area is expected to take, and from what: its area's level, else its
    points' level, else the nearest level with jobs scaled by points, else the seed."""
    d = d or ledger()
    lv = d['levels']
    for key in (f'{points}:{area}', str(points)):
        if key in lv and lv[key]['jobs'] >= (1 if ':' in key else 2):
            return {**lv[key], 'level': key, 'from': 'experience'}
    near = sorted((abs(POINTS.index(int(k)) - POINTS.index(points)), int(k)) for k, v in lv.items() if ':' not in k and v['jobs'] >= 2 and int(k) in POINTS)
    if near:
        q = near[0][1]
        f = SEED[points] / SEED[q]
        return {'work': round(lv[str(q)]['work'] * f), 'low': round(lv[str(q)]['low'] * f), 'high': round(lv[str(q)]['high'] * f),
                'jobs': 0, 'level': str(points), 'from': f'scaled from {q} points', 'like': lv[str(q)].get('like', [])}
    return {'work': SEED[points], 'low': round(SEED[points] * 0.6), 'high': round(SEED[points] * 1.8), 'jobs': 0, 'level': str(points), 'from': 'a first guess'}


def estimate_first(j: dict):
    """When intake has given the job its points: the estimate it starts with, kept to be compared with the real one."""
    d = ledger()
    e = expect(points_of(j), j.get('area', ''), d)
    row = d['jobs'].setdefault(j['id'], {})
    row.update(points=points_of(j), area=j.get('area', ''), size=j.get('size', ''), title=j.get('title', ''))
    if 'first' not in row:
        row['first'] = {'at': now(), 'work': e['work'], 'level': e['level'], 'from': e['from'],
                        'done_at': datetime.fromtimestamp(time.time() + e['work'] * 60, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}
    keep_ledger(d)


def record_done(j: dict, backfilled: bool = False):
    """A merged job's real work, time on the line and setbacks, added to its level."""
    d = ledger()
    row = d['jobs'].setdefault(j['id'], {})
    row.update(points=points_of(j), area=j.get('area', '') or row.get('area', ''), size=j.get('size', ''), title=j.get('title', ''))
    if backfilled:
        row['backfilled'] = True
    rs = j.get('rounds') or []
    wall = _mins(j['started'], j['ended']) if j.get('started') and j.get('ended') else None
    row['done'] = {'at': j.get('ended') or now(), 'work': round(worked(j['id']), 1), 'wall': round(wall, 1) if wall else None,
                   'rounds': len(rs), 'sent_back': sum(1 for r in rs[:-1] if r.get('gate') == 'FAIL' or 'CHANGES' in (r.get('reviews') or {}).values())}
    keep_ledger(relevel(d))


def area_guess(id: str) -> str:
    """For a job intake gave no area: the top-level folder its branch touches most, else the one its spec names most."""
    branch = f'factory/{id}'
    files = changed_files(MAIN, f'{BASE}...{branch}') if not git(MAIN, 'rev-parse', '--verify', '-q', f'refs/heads/{branch}', check=False).returncode else []
    if not files:
        try:
            files = re.findall(r'(?<![\w./-])(?:[\w.-]+/)+[\w.-]+', (folder(id) / 'spec.md').read_text())
        except OSError:
            return ''
        files = [f for f in files if not f.startswith('.') and (MAIN / f.split('/')[0]).is_dir()]
    tops = [f.split('/')[0] for f in files if '/' in f]
    return kebab(max(sorted(set(tops)), key=tops.count)) if tops else ''


def backfill() -> int:
    """The merged jobs the ledger doesn't have: sizes stand for points, the folders named for the area."""
    n = 0
    have = ledger()['jobs']
    for j in read().get('jobs', []):
        if j.get('stage') == 'merged' and not (have.get(j['id']) or {}).get('done'):
            record_done({**j, 'area': j.get('area') or area_guess(j['id'])}, backfilled=True)
            n += 1
    return n


# ── what the factory learns from what goes wrong: the stations get better at catching things and help each other, and
#    each keeps its own lens (a UI review must stay a UI review). Every catch (a review's CHANGES, the approver's ESCALATE, a failing check) and every miss (the approver
#    finding what every reviewer passed, the whole suite failing after a round's checks passed, the person reporting a
#    problem after a merge) is an observation, labelled, in an append-only log. From it each station has a small
#    playbook of its own (`lessons:` in its prompt): a label it met twice in its last 10 jobs, at most five, each fading
#    when it hasn't come back in 8. What reviewers keep catching becomes the builder's (and at 3, the spec-writer's):
#    caught earlier. Other stations' recent observations in the same area are only hints (`hints:`), never a lesson,
#    until the station itself records the same label. Written only by this script, from files it reads anyway.
LEARN = HOME / 'lessons'                                      # not in git: this computer's experience
OBSERVED = LEARN / 'observations.jsonl'                       # every observation, appended, never rewritten
LEARNT = LEARN / 'lessons.json'                               # worked out from it; and the person's choices, the hints given
LESSON_SEED = HOME / 'lessons-seed.json'                      # optional: lessons to start from, read once into a new store
ROLES = ['intake', 'spec-writer', 'builder', *dict.fromkeys(f'review-{r}' for r in ['security', 'code', 'ux', 'ui', *CONFIG['reviewers']]
                                                            if r in CONFIG['reviewers']), 'approver']
ROLE_NAME = {'intake': 'Intake', 'spec-writer': 'The spec-writer', 'builder': 'The builder', 'approver': 'The approver', 'checks': 'The checks',
             'person': 'You', **{f'review-{r}': {'ux': 'UX', 'ui': 'UI'}.get(r, r.replace('-', ' ').capitalize()) for r in ['security', 'code', 'ux', 'ui', *CONFIG['reviewers']]}}
LENS = {'intake': 'an intake', 'spec-writer': 'a spec', 'builder': 'a build', 'approver': 'an approval', 'review-ui': 'a UI', 'review-ux': 'a UX'}
LEARNING = {'window': 10, 'active_at': 2, 'spec_at': 3, 'most': 5, 'permanent': 5, 'fade': 8, 'judge_after': 5, 'recurred': 2,
            'hints': 2, 'labels_shown': 24}                   # config.json `lessons` may change any of these


def knob(k: str) -> int:
    try:
        return int(CONFIG['lessons'].get(k, LEARNING[k]))
    except (TypeError, ValueError):
        return LEARNING[k]


def num(id: str) -> int:
    m = re.match(r'\d+', str(id))
    return int(m.group()) if m else 0


def kebab(s: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', str(s).lower()).strip('-')[:40]


def unprefixed(agent: str) -> str:
    """An agent's name as a station: config.json's `agent_prefix` taken off, when it is there."""
    return agent[len(PREFIX):] if PREFIX and agent.lower().startswith(PREFIX.lower()) else agent


def station(word: str) -> str:
    """The station an orchestrator names when its agent came back (`builder`, `factory-builder`)."""
    return role_of(word) or unprefixed(word)


def role_of(word: str) -> str | None:
    """A station's name as the factory writes it, from any of the ways a person or an agent says it, with the agents'
    prefix or without."""
    w = re.sub(r'[^a-z0-9-]', '', unprefixed(str(word).lower())).strip('-')
    if f'review-{w}' in ROLES:
        return f'review-{w}'
    w = {'spec': 'spec-writer', 'specwriter': 'spec-writer', 'build': 'builder', 'security': 'review-security', 'code': 'review-code',
         'ux': 'review-ux', 'ui': 'review-ui', 'approve': 'approver'}.get(w, w)
    return w if w in ROLES else None


def taught(path: Path) -> dict:
    """What a review or a decision says for the factory to learn, in the lines it opens with (up to its first blank line):
    `LABELS: a, b`, `MISSED-BY: ui, ux` and `LESSON <role>: one line`. A file without them gives nothing, and is read for
    its verdict exactly as before."""
    out = {'labels': [], 'lessons': {}, 'missed_by': []}
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return out
    for l in lines:
        if not l.strip():
            break
        k, _, v = l.partition(':')
        key = ' '.join(k.split()).upper()
        if key == 'LABELS':
            words = re.split(r'[,;]+', v) if re.search(r'[,;]', v) else v.split()       # "a, b" or "a b": each kebab-cased
            out['labels'] = list(dict.fromkeys(x for x in (kebab(t) for t in words) if x))[:4]
        elif key == 'MISSED-BY':
            out['missed_by'] = list(dict.fromkeys(r for r in (role_of(t) for t in re.split(r'[,;\s]+', v)) if r))
        elif re.fullmatch(r'LESSON \S+', key) and v.strip():
            r = role_of(key.split()[1])
            if r:
                out['lessons'][r] = one_line(v)[:240]
    return out


def gist(text: str | None) -> str:
    """The one line of what was found: a review's second line without its commit, and of "… but …" the part after."""
    t = re.sub(r'^Reviewed\s+\S+(\s*\([^)]*\))?\s*[—–:-]+\s*', '', one_line(text or ''))
    if ', but ' in t:
        t = t.rsplit(', but ', 1)[1]
    return t if len(t) <= 220 else t[:219].rstrip() + '…'


def observations() -> list[dict]:
    try:
        lines = OBSERVED.read_text().splitlines()
    except OSError:
        return []
    out = []
    for l in lines:
        try:
            o = json.loads(l)
        except ValueError:
            continue
        if isinstance(o, dict) and o.get('job'):
            out.append(o)
    return out


def learnt() -> dict:
    try:
        d = json.loads(LEARNT.read_text())
    except (OSError, ValueError):
        d = {}
    return d if isinstance(d, dict) else {}


def keep_learnt(change):
    """One change to lessons.json, by one writer at a time: what was worked out, the person's choices, the hints given."""
    LEARN.mkdir(parents=True, exist_ok=True)
    with lock('.lessons.lock'):
        d = learnt()
        change(d)
        tmp = LEARNT.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False) + '\n')
        os.replace(tmp, LEARNT)


def observe(key: str, j: dict | str, who: str, kind: str, labels: list[str], what: str, lessons: dict | None = None,
            missed_by: list[str] | None = None, round_: int | None = None, at: str | None = None, area: str | None = None,
            again: bool = True, counted_at: str = '') -> bool:
    """One observation into the log, once (by its key). `who` saw it: a station, `checks` or `person`; `kind` is catch,
    miss or note (said while passing it). False when it was there already."""
    seed_lessons()
    id = j['id'] if isinstance(j, dict) else str(j)
    LEARN.mkdir(parents=True, exist_ok=True)
    with lock('.observed.lock'):
        if any(o.get('key') == key for o in observations()):
            return False
        if area is None:
            area = (j.get('area') if isinstance(j, dict) else '') or area_guess(id)
        o = {'at': at or now(), 'key': key, 'job': id, 'area': area or '', 'round': round_, 'who': who, 'kind': kind,
             'labels': [x for x in (kebab(l) for l in labels) if x], 'what': one_line(what)[:240],
             'lessons': lessons or {}, 'missed_by': missed_by or []}
        if counted_at:                                        # found later than its job: counted from then (a report)
            o['counted_at'] = counted_at
        with OBSERVED.open('a') as f:
            f.write(json.dumps(o, ensure_ascii=False) + '\n')
    if again:
        relearn()
    return True


def seed_lessons() -> int:
    """What lessons-seed.json holds, if there is one (jobs done elsewhere, labelled), read once into a new store, with what
    the person approved there; nothing when the store has begun."""
    if OBSERVED.exists() or not LESSON_SEED.exists():
        return 0
    return backfill_lessons()


def backfill_lessons() -> int:
    try:
        seed = json.loads(LESSON_SEED.read_text())
    except (OSError, ValueError):
        return 0
    LEARN.mkdir(parents=True, exist_ok=True)
    OBSERVED.touch()
    n = 0
    for o in seed.get('observations') or []:
        n += observe(f"seed:{o['job']}:{o.get('round')}:{o['who']}", o['job'], o['who'], o.get('kind', 'catch'), o.get('labels') or [],
                     o.get('what', ''), o.get('lessons'), o.get('missed_by'), o.get('round'), o.get('at'), o.get('area'), again=False)
    seqs = through(read())

    def approve(d):
        for a in seed.get('approved') or []:
            k = f"{a['role']}|{a['label']}"
            if k not in d.setdefault('choices', {}):
                seq = seqs.get(a['role']) or []
                d['choices'][k] = {'state': 'approved', 'at': now(), 'job': seq[-1] if seq else '', 'why': a.get('why', '')}
    keep_learnt(approve)
    relearn()
    return n


def through(b: dict) -> dict[str, list[str]]:
    """The jobs that came through each station, oldest first: what a lesson's window and fading are counted in."""
    out = {r: [] for r in ROLES}
    for j in b.get('jobs', []):
        id, d, rs = j['id'], folder(j['id']), j.get('rounds') or []
        if (d / 'intake.md').exists() or any(d.glob('intake-*.md')):
            out['intake'].append(id)
        if (d / 'spec.md').exists():
            out['spec-writer'].append(id)
        if rs:
            out['builder'].append(id)
        for r in ROLES:
            if r.startswith('review-') and any((x.get('reviews') or {}).get(r[7:]) in ('PASS', 'CHANGES') for x in rs):
                out[r].append(id)
        if (d / 'decision.md').exists() or any(d.glob('decision-*.md')):
            out['approver'].append(id)
    for r in out:
        out[r].sort(key=num)
    return out


def reason(role: str, o: dict) -> str:
    """Why an observation teaches a station, or '' when it doesn't: its own catch (`own`), what it missed (`miss`, or
    `person` when the person said so), what came after the build found (`left`, the builder's), or what reviewers caught
    that a spec could have asked for (`left3`, the spec-writer's, counted from three)."""
    who, kind, missed = o.get('who') or '', o.get('kind'), o.get('missed_by') or []
    if role in missed:
        return 'person' if who == 'person' else 'miss'
    if who == role:
        return 'own'
    if kind not in ('catch', 'miss'):                        # a note said while passing teaches only its author
        return ''
    if role == 'builder' and who != 'builder':
        return 'left'
    if role == 'spec-writer' and (who.startswith('review-') or who in ('approver', 'person')):
        return 'left3'
    return ''


def _lesson(role: str, label: str, evs: list[dict], choice: dict | None, seq: list[str], at) -> dict:
    """One label's lesson for one station, from the history of its observations, counted in the station's jobs."""
    n, W, fade = len(seq), knob('window'), knob('fade')
    byi: dict[int, list] = {}
    for e in evs:
        byi.setdefault(e['i'], []).append(e)
    state = (choice or {}).get('state')
    asked = at((choice or {}).get('job') or (seq[-1] if seq else '')) if state in ('approved', 'permanent') else None
    end = max([n - 1, *byi] + ([asked] if asked is not None else []))
    status, issued, last, recur, times = 'waiting', None, None, 0, []
    name = lambda i: seq[i] if 0 <= i < n else ''
    for i in range(0, end + 1):
        here = byi.get(i, [])
        if here:
            last = i if last is None else max(last, i)
        if status == 'active':
            if here and i > issued:
                recur += len({e['job'] for e in here})
        elif here or i == asked:
            window = [e for e in evs if i - W < e['i'] <= i]
            need = knob('spec_at') if role == 'spec-writer' and window and all(e['why'] == 'left3' for e in window) else knob('active_at')
            if i == asked or any(e['why'] == 'person' for e in here) or len({e['job'] for e in window}) >= need:
                status, issued, recur = 'active', i, 0
                last = i if last is None else max(last, i)
                times.append({'from': name(i), 'by': 'you' if i == asked else 'you, reporting it' if any(e['why'] == 'person' for e in here) else 'seen again'})
        if status == 'active' and last is not None and i - last >= fade:
            status = 'retired'
            times[-1]['to'] = name(i)
    if state == 'permanent':
        status = 'permanent'
        if issued is None:
            issued = asked
    elif state == 'dismissed':
        status = 'dismissed'
    newest = sorted(evs, key=lambda e: (e['i'], num(e['job']), e['o'].get('at') or ''))
    text = next((e['o']['lessons'][role] for e in reversed(newest) if e.get('first') and (e['o'].get('lessons') or {}).get(role)), '')
    if not text and newest:
        e = newest[-1]
        what = e['o'].get('what') or label
        text = (f'Check before READY: {what}' if role == 'builder' else f'Add an acceptance criterion for: {what}' if role == 'spec-writer'
                else f'You stopped a merge for this lately: {what}' if e['why'] == 'own' and role == 'approver'
                else f'You sent work back for this lately: {what}' if e['why'] == 'own'
                else f"Missed lately, found later by {ROLE_NAME.get(e['o'].get('who'), 'someone').lower()}: {what}")
    elif not text:
        text = label
    areas = {e['o'].get('area') or '' for e in evs}
    jobs = sorted({e['job'] for e in evs}, key=num)
    return {'role': role, 'label': label, 'text': text if len(text) <= 240 else text[:239] + '…',
            'area': areas.pop() if len(areas) == 1 and '' not in areas else 'all', 'status': status,
            'not_helping': status in ('active', 'permanent') and issued is not None and end - issued >= knob('judge_after') and recur >= knob('recurred'),
            'count': len(jobs), 'jobs': jobs[-8:], 'recent': sorted({e['job'] for e in evs if e['i'] > end - W}, key=num),
            'since': name(issued) if issued is not None else '', 'recurred': recur, 'times': times,
            'from': sorted({e['o'].get('who') or '' for e in evs}), 'why': sorted({e['why'] for e in evs}),
            'last': name(last) if last is not None else '', 'choice': state or '', '_last': last if last is not None else -1}


def relearn(b: dict | None = None, write: bool = True) -> dict:
    """Every station's playbook again, from the log, the board and the person's choices: what is active, waiting, not
    helping, retired, dismissed or made permanent. Written to lessons.json (keeping the choices and the hints given)."""
    seed_lessons()
    b = b if b is not None else read()
    obs, kept = observations(), learnt()
    choices = kept.get('choices') or {}
    seqs, roles = through(b), {}
    import bisect
    for role in ROLES:
        seq = seqs[role]
        nums = [num(x) for x in seq]
        at = lambda id, nums=nums: max(0, bisect.bisect_right(nums, num(id)) - 1)
        groups: dict[str, list] = {}
        for o in obs:
            why = reason(role, o)
            for label in (o.get('labels') or []) if why else []:
                groups.setdefault(label, []).append({'i': at(o.get('counted_at') or o['job']), 'job': o['job'], 'why': why, 'o': o,
                                                     'first': label == o['labels'][0]})      # LESSON lines are about the first label
        for k in choices:
            r, _, label = k.partition('|')
            if r == role:
                groups.setdefault(label, [])
        ls = [_lesson(role, label, evs, choices.get(f'{role}|{label}'), seq, at) for label, evs in groups.items()]
        active = sorted((l for l in ls if l['status'] == 'active'), key=lambda l: (l['_last'], l['count']), reverse=True)
        for l in active[knob('most'):]:                       # the most recent and frequent win; the rest wait
            l['status'], l['over'] = 'waiting', True
        latest = len(seq) - 1
        pick = lambda s: sorted((l for l in ls if l['status'] == s), key=lambda l: (l['_last'], l['count']), reverse=True)
        roles[role] = {'jobs': len(seq), 'latest': seq[-1] if seq else '', 'active': pick('active'), 'permanent': pick('permanent'),
                       'waiting': [l for l in pick('waiting') if l.get('over') or l['_last'] > latest - knob('window')],
                       'retired': pick('retired'), 'dismissed': pick('dismissed')}
        for l in ls:
            l.pop('_last', None)
    count: dict[str, int] = {}
    for o in obs:
        for label in o.get('labels') or []:
            count[label] = count.get(label, 0) + 1
    last_seen = {label: num(o['job']) for o in obs for label in o.get('labels') or []}
    labels = sorted(count, key=lambda x: (count[x], last_seen.get(x, 0)), reverse=True)
    out = {'at': now(), 'observed': len(obs), 'roles': roles, 'labels': [{'label': x, 'n': count[x]} for x in labels]}

    def confirm(d):                                           # a hint is confirmed when its station records the label itself
        for h in d.get('hints') or []:
            h['confirmed'] = any(label == h['label'] and reason(h['to'], o) in ('own', 'miss', 'person') and num(o['job']) >= num(h['job'])
                                 for o in obs for label in o.get('labels') or [])
        d.update(out)
    if write:
        keep_learnt(confirm)
        return {**learnt()}
    d = {**kept}
    confirm(d)
    return d


def labels_line(station: str, d: dict) -> str:
    used = ', '.join(x['label'] for x in (d.get('labels') or [])[:knob('labels_shown')]) or 'none yet'
    lesson = ('a line `LESSON builder: <what the builder should check before saying READY, one line>`, and `LESSON spec-writer: '
              '<the acceptance criterion that would have caught it>` when a spec could have')
    if station == 'approver':
        return ('labels: when you ESCALATE over a problem (not only a choice that is the person\'s), add under line 2, before the '
                'first blank line, `LABELS: <one to three kebab-case words for what was wrong>` (one in use if it fits: '
                f'{used}; else a new one), `MISSED-BY: <' + ', '.join([*CONFIG['reviewers'], 'builder', 'spec-writer']) + '>` when every reviewer passed '
                f'what you found, and {lesson}. With APPROVE, LABELS only for a note worth keeping.')
    return ('labels: when you write CHANGES, add under line 2, before the first blank line, `LABELS: <one to three kebab-case '
            f'words for what was wrong>` (one in use if it fits: {used}; else a new one) and {lesson}. With PASS, LABELS only '
            'for a note worth keeping.')


def hints_for(role: str, j: dict, b: dict, d: dict, skip: set) -> list[dict]:
    """At most two things other stations saw lately (the last 10 jobs) in the same area: a direction, not a lesson. Not of
    this job: its own reviews are read by whoever needs them."""
    area = j.get('area') or ''
    if not area:
        return []
    recent = set(sorted({x['id'] for x in b.get('jobs', [])} | {j['id']}, key=num)[-knob('window'):])
    found = [o for o in observations() if o['job'] in recent and o['job'] != j['id'] and o.get('area') == area and o.get('who') not in (role, 'checks', '')
             and role not in (o.get('missed_by') or []) and o.get('kind') in ('catch', 'miss', 'note')]
    found.sort(key=lambda o: (num(o['job']), o.get('at') or ''), reverse=True)
    seen, out = set(skip), []
    for o in found:
        label = next((x for x in o.get('labels') or [] if x not in seen), None)
        if not label:
            continue
        seen.update(o.get('labels') or [])
        what = o.get('what') or label
        what = what if len(what) <= 160 else what[:159] + '…'
        who = o['who']
        said = 'you reported' if who == 'person' else f"{ROLE_NAME.get(who, who)} found"
        out.append({'job': j['id'], 'to': role, 'from': who, 'label': label, 'about': o['job'], 'at': now(),
                    'text': f"Hint — {said} in {area} lately (job {o['job'][:3]}, [{label}]): {what.rstrip('.')}. "
                            f"Check whether it's {LENS.get(role) or 'a ' + ROLE_NAME.get(role, role).lower()} problem too."})
        if len(out) >= knob('hints'):
            break
    return out


def teach(station: str, j: dict, b: dict, record: bool = True) -> list[str]:
    """The lines a station's prompt gets from what the factory learnt: how to label what it sends back (reviewers, the
    approver), its own playbook (`lessons:`, the ones for this job's area or for all), and at most two hints from other
    stations (`hints:`). Never an error: learning is a help, never a reason for a job to stop."""
    try:
        d = relearn(b)
        mine = d['roles'].get(station) or {}
        area = j.get('area') or ''
        out = [labels_line(station, d)] if station.startswith('review-') or station == 'approver' else []
        own = [l for l in (mine.get('permanent') or [])[:knob('permanent')] + (mine.get('active') or []) if not area or l['area'] in ('all', area)]
        out += [f"lessons: [{l['label']}] {l['text']}" for l in own]
        skip = {l['label'] for k in ('active', 'permanent', 'dismissed') for l in mine.get(k) or []}
        hs = hints_for(station, j, b, d, skip)
        out += [f"hints: {h['text']}" for h in hs]
        if hs and record:
            keep_learnt(lambda x: x.update(hints=(x.get('hints') or [])[-58:] + hs))
        return out
    except Exception as e:
        print(f'factory: lessons left out of the prompt ({e})', file=sys.stderr)
        return []


def passed_it(j: dict) -> list[str]:
    """Every station a merged job went through that let it pass: what "not sure" means when a person reports a problem."""
    d, last = folder(j['id']), (j.get('rounds') or [{}])[-1]
    out = [r for r in ('intake', 'spec-writer') if (d / f"{'spec' if r == 'spec-writer' else r}.md").exists()] + (['builder'] if j.get('rounds') else [])
    out += [f'review-{r}' for r, v in (last.get('reviews') or {}).items() if v == 'PASS']
    return out + (['approver'] if line(d / 'decision.md') == 'APPROVE' else [])


def report(id: str, who: str, text: str, label: str = '') -> str:
    """The person found a problem in a merged job: a miss for the station that should have caught it, or every one that
    passed it. One report is enough for it to be a lesson (the board's *Report a problem*)."""
    text = one_line(text)
    if not text:
        stop('report: say what went wrong (on stdin)')
    j = job(read(), id)
    if j['stage'] != 'merged':
        stop(f"{j['id']} isn't merged: a problem with a job still on the line goes to its builder (rework)")
    roles = passed_it(j) if kebab(who) in ('unsure', 'not-sure', 'all', 'any') else [role_of(who)]
    if not all(roles) or not roles:
        stop(f"which station should have caught it: {', '.join(r.replace('review-', '') for r in ROLES)}, or unsure")
    words = [w for w in re.findall(r'[a-z]+', text.lower()) if w not in {'the', 'a', 'an', 'it', 'is', 'was', 'and', 'of', 'to', 'in', 'on', 'that', 'this'}]
    label = kebab(label) or kebab('-'.join(words[:3])) or 'reported'
    newest = max((x['id'] for x in read().get('jobs', [])), key=num, default=j['id'])
    observe(f"{j['id']}:person:{now()}", j, 'person', 'miss', [label], text, missed_by=roles, counted_at=newest)
    said = ', '.join(ROLE_NAME[r] if ROLE_NAME[r].isupper() else ROLE_NAME[r].lower() for r in roles)
    return f"Reported on {j['id']} as [{label}], for {said}: a lesson from the next job on."


def choose_lesson(verb: str, role: str, label: str) -> str:
    """The person's choice on the board: dismiss a lesson, make it permanent, or restore (or start using) one."""
    r, label = role_of(role), kebab(label)
    if not r or not label:
        stop('lessons dismiss|keep|restore|use <station> <label>')
    state = {'dismiss': 'dismissed', 'keep': 'permanent', 'restore': 'approved', 'use': 'approved'}.get(verb)
    if not state:
        stop('lessons dismiss|keep|restore|use <station> <label>')
    d = relearn()
    if state == 'permanent' and len((d['roles'].get(r) or {}).get('permanent') or []) >= knob('permanent'):
        stop(f"{ROLE_NAME[r]} has {knob('permanent')} permanent lessons already: dismiss one first")
    seq = through(read())[r]

    def change(x):
        x.setdefault('choices', {})[f'{r}|{label}'] = {'state': state, 'at': now(), 'job': seq[-1] if seq else ''}
    keep_learnt(change)
    relearn()
    return {'dismissed': 'Dismissed: it is no longer given to that station.', 'permanent': 'Made permanent: it stays until you dismiss it.',
            'approved': 'In use again: it is given to that station from its next job, and fades if it does not come back.'}[state]


def lessons_text(d: dict) -> str:
    out = []
    for role in ROLES:
        r = d['roles'].get(role) or {}
        rows = [(s, l) for s in ('permanent', 'active', 'waiting') for l in r.get(s) or []]
        if not rows and not r.get('retired'):
            continue
        out.append(f"{ROLE_NAME[role]} — {r.get('jobs', 0)} jobs through it" + (f", latest {r['latest'][:3]}" if r.get('latest') else ''))
        for s, l in rows:
            out.append(f"  {('not helping' if l['not_helping'] else s):<11} [{l['label']}] {l['text']}")
            out.append(f"  {'':<11} seen in {l['count']} job{'s' * (l['count'] != 1)} ({', '.join(x[:3] for x in l['jobs'])})"
                       + (f", since {l['since'][:3]}" if l['since'] else '') + (f", came back {l['recurred']}×" if l['recurred'] else '')
                       + (f", area {l['area']}" if l['area'] != 'all' else '') + (', over the five' if l.get('over') else ''))
        if r.get('retired'):
            out.append(f"  retired     {', '.join(l['label'] for l in r['retired'])}")
    hs = (d.get('hints') or [])[-8:]
    if hs:
        out.append('Hints given lately')
        out += [f"  {h['job'][:3]} → {ROLE_NAME.get(h['to'], h['to'])}: [{h['label']}] from {ROLE_NAME.get(h['from'], h['from']).lower()}"
                + (' — confirmed' if h.get('confirmed') else '') for h in reversed(hs)]
    return '\n'.join(out) or 'nothing learnt yet'


def etas(b: dict, stopped: dict, asleep: set) -> dict:
    """Every job on the line's estimate, those on hold after the ones they wait for."""
    out, line = {}, [j for j in b.get('jobs', []) if j.get('stage') not in ('merged', 'dropped')]
    for j in sorted(line, key=lambda x: x.get('stage') == 'on-hold'):
        try:
            live = doing(j['id']) if j.get('stage') in ('intake', 'spec', 'build', 'approve', 'merge') else []
            e = eta(j, b, live, stopped.get(j['id']), j['id'] in asleep, out)
        except Exception as ex:                                   # a guess is never an error
            e = {'likely': None, 'left': [], 'why': [f'No estimate: {ex}'], 'waits': '', 'minutes': 0}
        if e is not None:
            out[j['id']] = e
    return out


# ── who is at work on a job right now, and the last things it did (the same records: a guess, never an error) ─
_whose: dict[str, tuple[str, str]] = {}                       # an agent's record → the job folder its first message names, and when it began
_seen: dict[str, tuple[int, int, list, str, bool]] = {}             # an agent's record → what its end said, while the file hasn't changed
WORK = {'Bash': 'Ran', 'Read': 'Read', 'Edit': 'Changed', 'MultiEdit': 'Changed', 'NotebookEdit': 'Changed', 'Write': 'Wrote'}


def _did(block: dict, roots: list[str]) -> str:
    """One thing an agent did, in a line: what it ran (its own words for it), the file it read or changed, what
    it looked for, or what it said. Never what came back."""
    cut = lambda t, n=180: (t if len(t) <= n else t[:n - 1].rstrip() + '…')
    if block.get('type') == 'text':
        text = ' '.join((block.get('text') or '').split())
        return cut(f'“{text}”', 220) if text else ''
    if block.get('type') != 'tool_use':
        return ''
    name, given = block.get('name') or '', block.get('input') if isinstance(block.get('input'), dict) else {}
    if name == 'Bash':
        return cut(f"Ran: {' '.join(str(given.get('description') or given.get('command') or '').split())}")
    if name in WORK:
        path = str(given.get('file_path') or given.get('notebook_path') or '')
        for r in roots:
            if path.startswith(r + '/'):
                path = path[len(r) + 1:]
                break
        return cut(f'{WORK[name]} {path}')
    if name in ('Grep', 'Glob'):
        return cut(f"Looked for {' '.join(str(given.get('pattern') or '').split())}")
    if name == 'SubagentHandback':
        return 'Handed its work back'
    return cut(f"Used {name}{': ' + ' '.join(str(given.get('description')).split()) if given.get('description') else ''}")


def _end(path: Path, size: int, roots: list[str], want: int = 60) -> tuple[list, str, bool, str]:
    """The last things in an agent's record, read from its end (a builder's record runs to megabytes), whether the
    last thing it started (a command, a search) hasn't come back yet, and since when it has been thinking: the record
    has a line when the model is asked (`api-request`) and nothing more until the whole answer is there, which on a
    hard job is twenty minutes of thinking and more, and used to look asleep."""
    acts: list[dict] = []
    out, asked = False, ''
    for reach in (400_000, 6_000_000):
        with path.open('rb') as f:
            f.seek(max(0, size - reach))
            lines = f.read().split(b'\n')[1 if size > reach else 0:]
        acts, out, asked = [], False, ''
        for line in lines:
            if b'"type":"assistant"' not in line and b'"type":"user"' not in line and not line.startswith(b'{"type":"api-request"'):
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get('type') == 'api-request':                # asked: thinking until its answer is written
                asked = asked or e.get('timestamp') or ''
                continue
            asked = ''
            if e.get('type') == 'user':                       # what it started has come back
                out = False
                continue
            content = (e.get('message') or {}).get('content') if e.get('type') == 'assistant' else None
            for block in content if isinstance(content, list) else []:
                did = _did(block, roots) if isinstance(block, dict) else ''
                if did:
                    acts.append({'at': e.get('timestamp') or '', 'did': did})
                    out = block.get('type') == 'tool_use'
        if acts or size <= reach:
            break
    return acts[-want:], (acts[-1]['at'] if acts else ''), out, asked


def doing(id: str, steps: int = 0) -> list[dict]:
    """The agents at work on a job, each with the last things it did, newest first; when none is, the one that
    finished last. An agent whose record says nothing for three hours isn't counted as at work."""
    try:
        mine, roots, found = str(folder(id)), [str(MAIN / '.claude' / 'worktrees' / f'factory-{id}'), str(MAIN)], []
        for path in claude_records():
            key = str(path)
            if key not in _whose:
                with path.open() as f:
                    line = f.readline()
                if not line.endswith('\n'):
                    continue                                  # still being written: look again next time
                e = json.loads(line)
                first = (e.get('message') or {}).get('content', '')
                if not isinstance(first, str):
                    first = ' '.join(x.get('text', '') for x in first if isinstance(x, dict))
                m = re.search(r'^folder: (.+)$', first, re.M)
                _whose[key] = (m.group(1).strip() if m else '', e.get('timestamp') or '')
            if _whose[key][0] != mine:
                continue
            st = path.stat()
            if key not in _seen or _seen[key][:2] != (st.st_mtime_ns, st.st_size):
                _seen[key] = (st.st_mtime_ns, st.st_size, *_end(path, st.st_size, roots))
            try:
                meta = json.loads(path.with_suffix('.meta.json').read_text())
            except (OSError, ValueError):
                meta = {}
            acts, last = _seen[key][2], _seen[key][3] or _whose[key][1]
            found.append({'agent': unprefixed(str(meta.get('agentType') or '')), 'model': ' '.join(str(meta[k]) for k in ('model', 'effort') if meta.get(k)),
                          'started': _whose[key][1], 'last': last, 'done': bool(meta.get('finished')) or time.time() - st.st_mtime > 3 * 3600,
                          'out': _seen[key][4],                 # a command it ran hasn't come back: a long build or test run
                          'thinking': _seen[key][5],            # asked, its answer not written yet: since when
                          'did': acts[::-1]})
        found.sort(key=lambda a: a['last'], reverse=True)
        at_work = [a for a in found if not a['done']]
        for a in at_work:
            a['did'] = a['did'][:steps or (6 if len(at_work) == 1 else 3)]
        for a in found[:1]:
            if a['done']:
                a['did'] = a['did'][:steps or 3]
        return at_work or found[:1]
    except Exception:
        return []


# ── the checks ───────────────────────────────────────────────────────────────────────────────────────────────
def run_checks(where: Path, full: bool) -> subprocess.CompletedProcess:
    """The main checkout's checks.sh, run in a worktree: a branch can't change what judges it."""
    env = dict(os.environ, FACTORY_MAIN=str(MAIN), FACTORY_BASE=BASE, FACTORY_FULL='1' if full else '')
    return subprocess.run(['bash', str(HOME / 'checks.sh')], cwd=where, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def unsettled(w: Path, changed: list[str]) -> list[str]:
    """Commits on the branch that still have git's conflict markers in a file: the base branch keeps every commit a
    branch brings, so one that is only put right by the next is a broken commit there for good."""
    files = [f for f in changed if f]
    out = []
    for c in git(w, 'rev-list', '--reverse', f'{BASE}..HEAD').stdout.split() if files else []:
        r = git(w, 'grep', '-lE', '^(<{7}|>{7}) ', c, '--', *files, check=False)
        out += [f"{c[:9]} `{l.split(':', 1)[1]}`" for l in r.stdout.splitlines()]
    return out


def checkpoints(w: Path) -> list[str]:
    """`wip:` commits a builder made to keep its place: folded before it says READY, since the base branch keeps them all."""
    r = git(w, 'log', '--format=%h %s', f'{BASE}..HEAD', check=False)
    return [l for l in r.stdout.splitlines() if l.split(' ', 1)[-1].lower().startswith('wip')]


def left(w: Path) -> str:
    """What is on a job's branch besides the base branch, for whichever builder is woken next: the work a run that was
    stopped (the usage limit, the computer asleep) left behind, to be carried on, not done again."""
    try:
        if not w.is_dir():
            return ''
        commits = git(w, 'log', '--format=%h %s', f'{BASE}..HEAD', check=False).stdout.splitlines()
        dirty = git(w, 'status', '--porcelain').stdout.splitlines()
    except Refused:
        return ''
    out = []
    if commits:
        out.append(f"{len(commits)} commit{'s' * (len(commits) != 1)} on the branch since {BASE} (newest: {commits[0][:90]})")
    wip = checkpoints(w)
    if wip:
        out.append(f'a checkpoint to carry on from ({wip[0][:90]})')
    if dirty:
        out.append(f"{len(dirty)} file{'s' * (len(dirty) != 1)} changed and not committed ({', '.join(l[3:] for l in dirty[:4])}"
                   + (', …' if len(dirty) > 4 else '') + ')')
    return ('left: ' + '; '.join(out) + '. Carry on from it.') if out else ''


def changed_files(where: Path, span: str, *more: str, check: bool = False) -> list[str]:
    """The files a span of commits changes, as they are called: git quotes a name with a letter outside ASCII unless it
    is asked for NULs, and a quoted name would match no pattern."""
    return [f for f in git(where, 'diff', '--name-only', '-z', *more, span, check=check).stdout.split('\0') if f]


def spelled(name: str) -> str:
    """A file's name as such a disk compares it: no capitals, an accent one way, an old long s an s."""
    return unicodedata.normalize('NFC', unicodedata.normalize('NFD', name).casefold())


def matches(f: str, globs: list[str]) -> bool:
    """A file under any of config.json's patterns, compared as a disk that doesn't tell capitals or accents apart does."""
    return any(fnmatch.fnmatchcase(spelled(f), spelled(g)) for g in globs)


def is_code(f: str) -> bool:
    """A file that is the project's code: not the factory (a job can't touch it), not notes (config.json's `notes`)."""
    return bool(f) and not f.startswith(('factory/', '.claude/')) and not matches(f, CONFIG['notes'])


def can_rebuild() -> bool:
    return bool(CONFIG['rebuild'])


def needs_rebuild(files: list[str]) -> bool:
    """A merge that brought these leaves what config.json's `rebuild` builds behind: code under `app_paths`, or any
    code where it names none. Never, with nothing to rebuild."""
    under = CONFIG['app_paths']
    return can_rebuild() and any((f.startswith(tuple(under)) or matches(f, under)) if under else is_code(f) for f in files)


def behind(b: dict) -> bool:
    return can_rebuild() and bool(b.get('rebuild'))


def overlap(j: dict) -> list[str]:
    """The code files the base branch changed since the job's branch was cut that the job changes too: the only reason
    to wake its builder before the merge (a change to the factory, to notes or to files it never touched isn't one)."""
    w = tree(j['id'])
    base = git(w, 'merge-base', BASE, 'HEAD', check=False).stdout.strip()
    if not base:
        return []
    theirs = set(changed_files(w, f'{base}..{BASE}'))
    ours = set(changed_files(w, f'{base}..HEAD'))
    return sorted(f for f in theirs & ours if is_code(f))


def replay(w: Path) -> bool:
    """The branch onto the base branch by the script alone, when that brought nothing in the job's code: git's own
    rebase, given up (and nothing changed) at the first place where both changed the same lines."""
    if git(w, 'status', '--porcelain').stdout.strip():
        return False
    if git(w, 'rebase', BASE, check=False).returncode:
        git(w, 'rebase', '--abort', check=False)
        return False
    return True


def moved(j: dict) -> str:
    """What the base branch brought since the job's branch was cut, for its builder: the jobs merged, and the commits in
    the code files it changes too (the others are counted, not listed)."""
    w = tree(j['id'])
    base = git(w, 'merge-base', BASE, 'HEAD', check=False).stdout.strip()
    if not base:
        return f'{BASE} has moved.'
    shared = overlap(j)
    every = git(w, 'log', '--format=%h %s', f'{base}..{BASE}', check=False).stdout.splitlines()
    subjects = git(w, 'log', '--format=%h %s', f'{base}..{BASE}', '--', *shared, check=False).stdout.splitlines() if shared else every
    when = git(w, 'show', '-s', '--format=%ct', base, check=False).stdout.strip()
    since = datetime.fromtimestamp(int(when), timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ') if when.isdigit() else ''
    jobs = [x['id'] for x in read().get('jobs', []) if x['stage'] == 'merged' and x is not j and (x.get('ended') or '') >= since]
    return (f"{BASE} has moved. Since your branch's base {base[:9]}: {len(subjects)} commit{'s' * (len(subjects) != 1)}"
            + (f" in files you change too ({', '.join(shared[:6])}{', …' if len(shared) > 6 else ''})" if shared else '')
            + (f", from {', '.join(jobs)}" if jobs else '') + '; newest: ' + '; '.join(x[:80] for x in subjects[:6])
            + ('; …' if len(subjects) > 6 else '') + '.'
            + (f' {len(every) - len(subjects)} more touch nothing of yours.' if len(every) > len(subjects) else ''))


def failed_check(log: str) -> str:
    """Which of checks.sh's checks failed, as a label: the last `== <section>` heading it printed (it stops at the first
    failure), without what changes from run to run (what is in brackets, paths): "pages: type check" → pages-type-check."""
    heads = [l.strip(' =') for l in log.splitlines() if re.match(r'== \S', l)]
    last = re.sub(r'\([^)]*\)|\[[^\]]*\]', ' ', heads[-1]) if heads else ''
    return kebab(' '.join(w for w in last.split() if '/' not in w)) or 'checks'


def gate(id: str, full: bool) -> int:
    """checks.sh on the job's branch, and no change to what config.json protects. Writes round-<n>/checks.md
    (merge-checks.md before a merge), which `step` reads."""
    with board() as b:
        j = job(b, id)
        id, n = j['id'], j['round']
        if j['stage'] != ('merge' if full else 'gate'):
            stop(f"{id} is in {j['stage']}: the gate{' before a merge' if full else ''} doesn't run there")
    w = tree(id)
    commit = git(w, 'rev-parse', 'HEAD').stdout.strip()
    changed = changed_files(w, f'{BASE}...HEAD', '--no-renames', check=True)
    protected = [f for f in changed if matches(f, CONFIG['protected'])]
    marks = unsettled(w, changed)
    wip = checkpoints(w)
    if full:                                                  # the board counts them down from here
        with board() as b:
            job(b, id)['merge_gate'] = {'started': now()}
    began = time.monotonic()
    r = run_checks(w, full)
    secs = int(time.monotonic() - began)
    dirty = git(w, 'status', '--porcelain').stdout.strip()
    ok = r.returncode == 0 and not protected and not dirty and not marks and not wip
    name, verdict = ('merge-checks' if full else 'checks'), ('PASS' if ok else 'FAIL')
    d = folder(id) / f'round-{n}'
    d.mkdir(parents=True, exist_ok=True)
    (d / f'{name}.log').write_text(r.stdout)
    what = 'The whole suite of every part the branch touched' if full else 'The checks for what the branch touched'
    tail = '\n'.join(r.stdout.rstrip().splitlines()[-80:])
    which = ([failed_check(r.stdout)] if r.returncode else []) + (['protected-files'] if protected else []) \
        + (['conflict-markers'] if marks else []) + (['checkpoint-left'] if wip else []) + (['left-changes'] if dirty else [])
    (d / f'{name}.md').write_text(
        f'GATE: {verdict}\nCOMMIT: {commit}\n' + (f"LABELS: {', '.join(which)}\n" if not ok else '') + '\n## Summary\n'
        f"- {what}: {'passed' if r.returncode == 0 else f'failed (exit {r.returncode})'}, in {secs} s\n"
        + (f"- The branch changes what the factory protects: {', '.join(protected)}\n" if protected else '')
        + (f'- A commit still has conflict markers in it, and {BASE} keeps every commit. Fold the fix into that commit '
           '(`git commit --fixup <commit>`, then `GIT_SEQUENCE_EDITOR=true git rebase -i --autosquash ' + BASE + '`):\n'
           + ''.join(f'  - {m}\n' for m in marks[:20]) if marks else '')
        + (f'- A checkpoint is still on the branch, and {BASE} keeps every commit: fold it into a commit that says what '
           'changed (`git reset --soft HEAD~1`, then commit):\n' + ''.join(f'  - {c}\n' for c in wip[:10]) if wip else '')
        + ('- The checks left files changed in the worktree:\n' + ''.join(f'  - `{l}`\n' for l in dirty.splitlines()[:20]) if dirty else '')
        + f'- Commit {commit[:9]}\n\n## What factory/checks.sh printed\nThe last lines of `{name}.log`, which is beside this file:\n\n```\n{tail}\n```\n')
    with board() as b:
        j = job(b, id)
        if full:
            j['merge_gate'] = {'commit': commit, 'verdict': verdict, 'started': (j.get('merge_gate') or {}).get('started')}
        elif j['rounds']:
            j['rounds'][-1]['gate'] = verdict
        j['updated'] = now()
    print(f'GATE: {verdict} ({id}, round {n}, {secs} s)')
    return 0 if ok else 1


def fingerprint(id: str) -> str:
    """The job's change as one number: the lines it adds and takes away, wherever they now sit. It stays the
    same when the branch is replayed onto a newer base branch and both changes were kept as they were (also where two
    jobs added lines at the same place), and differs as soon as the job's own lines had to change."""
    diff = subprocess.run(['git', '-C', str(tree(id)), 'diff', '-U0', f'{BASE}...HEAD'], capture_output=True, check=True).stdout
    out = subprocess.run(['git', 'patch-id', '--stable'], input=diff, capture_output=True, check=True).stdout
    return out.decode().split(' ')[0].strip() or 'no-change'


# ── a step ───────────────────────────────────────────────────────────────────────────────────────────────────
class Step:
    """One job, moved as far as it goes without an agent or a long command. Each stage's method says whether
    the job moved (then the next stage is looked at straight away)."""

    def __init__(self, b: dict, j: dict, back: str | None, resume: bool):
        self.b, self.j, self.back, self.resume, self.out = b, j, back, resume, []
        self.id, self.dir, self.tree = j['id'], folder(j['id']), tree(j['id'])

    def say(self, *lines):
        self.out += lines

    def key(self, station: str) -> str:
        return f"{self.j['stage']}:{self.j['round']}:{station}"

    def got(self, station: str):
        self.j.setdefault('asked', {}).pop(self.key(station), None)

    def owes(self, station: str) -> Path:
        """The one file a station writes. It is named in its prompt: an agent that isn't told where its work
        goes hands it back as its reply, where the factory never reads it."""
        if station.startswith('review-'):
            return self.dir / f"round-{self.j['round']}" / f'{station}.md'
        return self.dir / {'intake': 'intake.md', 'spec-writer': 'spec.md', 'builder': 'build.md', 'approver': 'decision.md'}[station]

    def prompt(self, station: str, more: str = '') -> str:
        j = self.j
        lines = [f'job: {self.id}', f'board: {BOARD}', f'folder: {self.dir}', f'worktree: {self.tree}',
                 f"branch: {j['branch']}", f"round: {j['round']}",
                 f'write: {self.owes(station)}   (the factory reads this file and never your reply: write it before '
                 f'you reply, through the shell if your run has no Write tool)']
        if station == 'builder' and left(self.tree):
            lines.append(left(self.tree))                         # the eighth line: what it finds first
        if station == 'builder':
            lines.append(f'stay: never end your turn to wait for a command in the background: your session may close and stop it, and '
                         f'nobody wakes you. Put its process id to `{SELF} await <pid>` in the foreground (Bash timeout 600000), '
                         f'again until it says ended; end your turn only when build.md says READY or BLOCKED')
        lines += teach(station, j, self.b)                        # labels:, lessons:, hints: what the factory learnt
        return '\n'.join('    ' + l for l in lines + ([more] if more else []))

    def heard(self, station: str, path: Path, verdict: str):
        """A review or a decision, as an observation: what it caught (CHANGES, ESCALATE), what it says the others missed
        (MISSED-BY), or a note it left while passing. Once per round and station; never a reason for the step to stop."""
        try:
            t = taught(path)
            if verdict in ('PASS', 'APPROVE') and not (t['labels'] or t['missed_by']):
                return
            if verdict == 'ESCALATE' and not (t['labels'] or t['missed_by']):
                return                                            # a choice that is the person's: nothing went wrong
            kind = 'miss' if t['missed_by'] else 'catch' if verdict in ('CHANGES', 'ESCALATE') else 'note'
            observe(f"{self.id}:{self.j['round']}:{station}", self.j, station, kind, t['labels'], gist(line(path, 2)), t['lessons'],
                    t['missed_by'], self.j['round'])
        except Exception as e:
            print(f'factory: {station} of {self.id} not learnt from ({e})', file=sys.stderr)

    def failed(self, name: str, kind: str):
        """A check that failed, as an observation: by the round's checks (a catch, the builder's to learn), or by the whole
        suite before the merge after the round's checks had passed (a miss for the builder)."""
        try:
            n = self.j['round']
            labels = [kebab(x) for x in re.split(r'[,\s]+', header(self.dir / f'round-{n}' / f'{name}.md').get('LABELS', '')) if x] or ['checks']
            what = (f"the checks failed: {', '.join(labels)}" if kind == 'catch'
                    else f"the whole suite failed before the merge after the round's checks passed: {', '.join(labels)}")
            observe(f'{self.id}:{n}:{name}', self.j, 'checks', kind, labels, what, None, [] if kind == 'catch' else ['builder'], n)
        except Exception as e:
            print(f'factory: the checks of {self.id} not learnt from ({e})', file=sys.stderr)

    def ask(self, station: str, more: str = '', send: bool = False):
        """Ask a station for what it owes. Once when the job gets there; again only when its agent came back
        without it (or no agent is running any more); a second time without it and the job goes to a person."""
        j = self.j
        asked, key = j.setdefault('asked', {}), self.key(station)
        if self.resume:
            asked.pop(key, None)
        if asked.get(key) and self.back != station:
            return self.say(f'WAIT {station} is out')
        if asked.get(key) and self.back == station:
            if asked[key] >= 2:
                why = f"{station} came back twice without what it was asked for" + (f' ({more})' if more else '')
                if station != 'builder':                         # an agent that didn't deliver is tried again, not a
                    asked[key] = 2                               # question for a person: there's nothing to approve
                    j['note'] = why
                    return self.say(f'TELL {self.id}: {why}. To try once more: {SELF} step {self.id} --resume')
                self.give()
                return move(j, 'needs-human', why)
            asked[key] += 1
        asked.setdefault(key, 1)
        if send and j.get('builder'):                                   # the builder at work keeps its model
            model, effort = j['agents'][station].split()
        else:                                                           # a new agent: its model is chosen now
            model, effort = choose(j, station, usable(self.b))
            j.setdefault('asked', {})[station] = {'model': model, 'at': now()}
        if send and j.get('builder'):
            self.say(f"SEND {j['builder']}      (can't be reached: spawn a new builder with model={model} effort={effort} and this "
                     f'prompt plus "You\'re new to this job.", then {SELF} builder {self.id} <its agent id>)', self.prompt(station, more))
        else:
            if send and (self.dir / 'build.md').exists():
                more = f"{more} You're new to this job.".strip()
            self.say(f'SPAWN {PREFIX}{station} model={model} effort={effort} description="{self.id.split("-")[0]} {station}"', self.prompt(station, more))
            if station == 'builder':
                self.say(f'    (then: {SELF} builder {self.id} <its agent id>)')

    def give(self):
        if (self.b.get('turn') or {}).get('job') == self.id:
            self.b.pop('turn')

    def intake(self) -> bool:
        j, h = self.j, header(self.dir / 'intake.md')
        if h.get('DECISION') not in ('ACCEPT', 'NEEDS-INFO', 'HOLD'):
            self.ask('intake', again(self.dir))
            return j['stage'] != 'intake'
        size = h.get('SIZE', '').split(' ')[0].lower()
        j['size'] = size if size in ('small', 'standard', 'hard') else 'standard'
        j['risk'] = [r for r in CONFIG['reviewers'] if re.search(rf'\b{re.escape(r)}\b', h.get('RISK', '').lower())]
        j['surfaces'] = [s for s in CONFIG['surfaces'] if re.search(rf'\b{re.escape(s)}\b', h.get('SURFACES', '').lower())]
        pts = re.match(r'\d+', h.get('POINTS', ''))
        j['points'] = int(pts.group()) if pts and int(pts.group()) in POINTS else SIZE_POINTS[j['size']]
        j['area'] = re.sub(r'[^a-z0-9-]+', '-', h.get('AREA', '').lower()).strip('-')[:40] or area_guess(j['id'])
        if h['DECISION'] == 'NEEDS-INFO':
            move(j, 'needs-info', 'It has questions before it is built')
        elif h['DECISION'] == 'HOLD':
            after = waits_for(self.b, j, h.get('AFTER', ''))
            if not after:                                         # nothing it names is still being made: decide again
                aside(self.dir, 'intake')
                self.ask('intake', f'{again(self.dir)} Your HOLD named no job that is on the board and not merged yet (AFTER: <job-id>). Decide again.'.strip())
                return j['stage'] != 'intake'
            j['after'] = after
            move(j, 'on-hold', f"Waits for {' and '.join(after)} to merge")
        else:
            route(j, self.b)
            move(j, 'spec', '')
            try:
                estimate_first(j)                                 # the guess it starts with, to be compared at the end
            except Exception:
                pass
        return True

    def spec(self) -> bool:
        f = self.dir / 'spec.md'
        if not (f.exists() and '## Acceptance criteria' in f.read_text()):
            self.ask('spec-writer')
            return self.j['stage'] != 'spec'
        move(self.j, 'build', '')
        new_round(self.j)
        return True

    def build(self) -> bool:
        j, h = self.j, header(self.dir / 'build.md')
        mine = h.get('ROUND') == str(j['round'])
        if mine and h.get('STATUS', '').startswith('BLOCKED'):
            move(j, 'needs-human', f"The builder is blocked: {h['STATUS'][7:].strip(' —:-') or 'see build.md'}")
            return True
        missing = f"build.md doesn't open with STATUS: READY and ROUND: {j['round']}" if not (mine and h.get('STATUS') == 'READY') \
            else 'the worktree has changes that are not committed' if git(self.tree, 'status', '--porcelain').stdout.strip() \
            else f'the branch has no commits on top of {BASE}' if git(self.tree, 'rev-list', '--count', f'{BASE}..HEAD').stdout.strip() == '0' \
            else 'a wip: checkpoint is still on the branch (fold it into a commit that says what changed)' if checkpoints(self.tree) \
            else ''
        if missing:
            self.ask('builder', (j.get('brief', '') + (f' Last time: {missing}.' if self.back == 'builder' else '')).strip(), send=True)
            return j['stage'] != 'build'
        move(j, 'gate', '')
        return True

    def gate(self) -> bool:
        j, n = self.j, self.j['round']
        h = header(self.dir / f'round-{n}' / 'checks.md')
        if h.get('COMMIT') != git(self.tree, 'rev-parse', 'HEAD').stdout.strip() or h.get('GATE') not in ('PASS', 'FAIL'):
            self.say(f'RUN {SELF} gate {self.id}')
            return False
        j['rounds'][-1]['gate'] = h['GATE']
        if h['GATE'] == 'FAIL':
            self.failed('checks', 'catch')
            back_to_build(j, self.b, f"The checks failed in round {n}: read {self.dir / f'round-{n}' / 'checks.md'}.",
                          f'The checks still fail in round {n}, the last this build gets')
            return True
        # what the branch really changed has the last word on who reviews it
        changed = changed_files(self.tree, f'{BASE}...HEAD', check=True)
        seen = [s for s, globs in CONFIG['surfaces'].items() if any(matches(f, globs) for f in changed)]
        if set(seen) - set(j.get('surfaces', [])):
            j['surfaces'] = sorted(set(j.get('surfaces', [])) | set(seen))
            route(j, self.b)
        j['rounds'][-1]['reviews'] = {r: 'pending' for r in j['reviewers']}
        move(j, 'review', '')
        return True

    def review(self) -> bool:
        j, n = self.j, self.j['round']
        reviews, d = j['rounds'][-1]['reviews'], self.dir / f'round-{n}'
        for r in reviews:
            first = line(d / f'review-{r}.md')
            if first is not None:
                reviews[r] = 'PASS' if first == 'VERDICT: PASS' else 'CHANGES'      # anything else counts as CHANGES
                self.heard(f'review-{r}', d / f'review-{r}.md', reviews[r])
        out = [r for r in reviews if reviews[r] == 'pending']
        if out:                                                   # WAIT FOR ALL: the builder never hears half a round
            first_time = not any(k.startswith(f'review:{n}:') for k in j.get('asked', {}))
            for r in out:
                if j['stage'] == 'review':
                    self.ask(f'review-{r}')
            if first_time and len(out) > 1:
                self.say('    (spawn all of them in one message, so they run together)')
            return j['stage'] != 'review'
        asking = [r for r in reviews if reviews[r] != 'PASS']
        if asking:
            back_to_build(j, self.b, f"Round {n}'s reviews are in {d}: {', '.join(asking)} asked for changes.",
                          f"Round {n}, the last this build gets, still has changes asked for by {', '.join(asking)}")
        else:                                                     # all PASS: out of the loop at once, whichever round it is
            aside(self.dir, 'decision')
            move(j, 'approve', '')
        return True

    def approve(self) -> bool:
        j, f = self.j, self.dir / 'decision.md'
        first = line(f)
        if first is None:
            self.ask('approver')
            return j['stage'] != 'approve'
        self.heard('approver', f, 'APPROVE' if first == 'APPROVE' else 'ESCALATE')
        if first != 'APPROVE':                                    # anything else counts as ESCALATE
            move(j, 'needs-human', line(f, 2) or 'The approver wants a person to decide')
        elif j.get('short'):
            move(j, 'needs-human', f"Approved, but these ran on a lesser model than they need: {', '.join(j['short'])}")
        else:
            move(j, 'merge', line(f, 2) or '')
        return True

    def merge(self) -> bool:
        j, b = self.j, self.b
        turn = b.get('turn')
        if turn and turn['job'] != self.id:
            self.say(f"RUN until {SELF} turn {self.id}; do sleep 20; done      # {one_line(turn['job'])} has the merge turn")
            return False
        b['turn'] = {'job': self.id, 'since': (turn or {}).get('since') or now()}

        def person(why: str) -> bool:
            self.give()
            move(j, 'needs-human', why)
            return True
        if git(MAIN, 'branch', '--show-current').stdout.strip() != BASE:
            return person(f"The main checkout isn't on {BASE}, so nothing can be merged into it")
        h = header(self.dir / 'build.md')
        if h.get('STATUS', '').startswith('BLOCKED'):
            return person(f"The builder couldn't bring it onto {BASE}: {h['STATUS'][7:].strip(' —:-') or 'see build.md'}")
        if h.get('STATUS', '').startswith('WORKING'):           # its run stopped while it was fitting the change to the base branch
            self.ask('builder', moved(j) + " Last time: build.md still said STATUS: WORKING.", send=True)
            return j['stage'] != 'merge'
        if git(self.tree, 'merge-base', '--is-ancestor', BASE, 'HEAD', check=False).returncode:
            j.setdefault('reviewed', fingerprint(self.id))        # the change as it was approved
            if overlap(j) or not replay(self.tree):               # its code changed there too, or git can't replay it alone
                self.ask('builder', moved(j), send=True)
                return j['stage'] != 'merge'
        if git(self.tree, 'status', '--porcelain').stdout.strip() or checkpoints(self.tree):
            self.ask('builder', moved(j) + ' Last time: the worktree was left with changes that are not committed, or a wip: checkpoint.', send=True)
            return j['stage'] != 'merge'
        self.got('builder')
        if 'reviewed' in j and fingerprint(self.id) != j.pop('reviewed'):
            self.give()                                           # its own lines had to change: the reviewers read it again
            if rounds_left(j) <= 0:
                move(j, 'needs-human', f'Its own lines had to change to fit {BASE}, and this build has no round left')
            else:
                move(j, 'gate', f"Its own lines changed to fit {BASE}: it's reviewed once more")
                new_round(j)
            return True
        head = git(self.tree, 'rev-parse', 'HEAD').stdout.strip()
        checked = j.get('merge_gate') or {}
        if checked.get('commit') != head:
            self.say(f'RUN {SELF} gate {self.id} --full')
            return False
        if checked.get('verdict') != 'PASS' and j.get('accepted') != head:
            self.failed('merge-checks', 'miss')
            return person(f"The whole suite fails before the merge: read round-{j['round']}/merge-checks.md")
        files = changed_files(self.tree, f'{BASE}...HEAD', check=True)
        try:
            git(MAIN, 'merge', '--ff-only', j['branch'])          # never forced: git refusing is git saying something
        except Refused as e:
            return person(str(e))
        if needs_rebuild(files):
            b['rebuild'] = True
        self.give()
        move(j, 'merged', line(self.dir / 'decision.md', 2) or j.get('note', ''))
        try:
            record_done(j)                                        # its real work, added to its level
        except Exception:
            pass
        kept = git(MAIN, 'tag', '--list', f"factory-{self.id.split('-')[0]}-before-*", check=False).stdout.split()
        for tidy in (('worktree', 'remove', '--force', str(self.tree)), ('branch', '-d', j['branch'])) + tuple(('tag', '-d', t) for t in kept):
            r = git(MAIN, *tidy, check=False)
            if r.returncode:
                self.say(f"TELL {self.id} is merged, but git {' '.join(tidy[:2])} said: {r.stderr.strip()}")
        return True

    def waits(self):
        j, b = self.j, self.b
        if j['stage'] == 'needs-info':
            self.say(f"TELL {self.id} has questions before it's built. Read them out from {self.dir / 'intake.md'}; "
                     f'the answer goes back with: /factory answer {self.id} <the answer>')
        elif j['stage'] == 'on-hold':
            self.say(f"TELL {self.id} is on hold: it {(j.get('note') or 'waits for another job')[:1].lower()}{(j.get('note') or 'waits for another job')[1:]} "
                     f"(why: {self.dir / 'intake.md'}). It goes on by itself then, read again by intake. "
                     f'To go on now without waiting: /factory release {self.id}')
        elif j['stage'] == 'needs-human':
            self.say(f"TELL {self.id} needs a person: {j.get('note') or 'see its decision.md'}. "
                     f'/factory approve {self.id}   or   /factory rework {self.id} <what to change>')
        elif j['stage'] == 'merged':
            self.say(f"TELL {self.id} is merged: {j.get('note', '')} Say which commits it added and what its decision.md says to try.")
            for x in held(b):
                if self.id in x.get('after', []):
                    self.say(f"TELL {x['id']} was on hold for this and can go on. The board starts it when there is room; "
                             f'if it is still on hold in a minute: /factory release')
            if behind(b) and not any(x['stage'] in ('approve', 'merge') for x in b['jobs']):
                self.say(f'TELL {THING} is behind {BASE} and nothing else is about to merge: {SELF} rebuild   '
                         f'(in the background; it may close {THING} while it builds, so not when nobody is at this session)')

    def run(self) -> list[str]:
        try:
            while self.j['stage'] in RUNNING and getattr(self, self.j['stage'])():
                pass
        except Refused as e:
            self.say(f"TELL {self.id} is stuck in {self.j['stage']}: {e}")
        if self.j['stage'] not in RUNNING:
            self.waits()
        self.j['updated'] = now()
        return self.out


def step(id: str, back: str | None = None, resume: bool = False) -> str:
    with board() as b:
        j = job(b, id)
        if j.get('paused'):                                       # a person put it on hold: nothing moves until they say go
            return (f"WAIT {j['id']} is on hold: a person put it there ({j['paused']}). It goes on when they say so: "
                    f"{SELF} go {j['id']}, or Go on on the board. Do nothing more on it.")
        id, out = j['id'], Step(b, j, back, resume).run()
    spent = cost_usd(id)                                          # reads many files: outside the lock
    if spent is not None:
        with board() as b:
            job(b, id)['cost_usd'] = spent
    return '\n'.join(out)


# ── commands ─────────────────────────────────────────────────────────────────────────────────────────────────
def keep_out(where: Path, rel: str, example: str = ''):
    """git leaves a path alone: one nothing ignores yet goes into this clone's own info/exclude. (A pattern like
    `node_modules/` is for a folder, and a worktree has a link of that name, which would count as a change.)"""
    if git(where, 'check-ignore', '-q', example or rel, check=False).returncode == 0:
        return
    f = Path(git(where, 'rev-parse', '--git-path', 'info/exclude').stdout.strip())
    f = f if f.is_absolute() else where / f
    had = f.read_text() if f.exists() else ''
    if f'/{rel}' not in had.splitlines():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(had + ('' if not had or had.endswith('\n') else '\n') + f'/{rel}\n')


def open_job(words: str, title: str, request: str) -> str:
    request = request.strip()
    if not request:
        stop('open: the request comes on stdin')
    slug = re.sub(r'[^a-z0-9]+', '-', words.lower()).strip('-')[:40] or 'job'
    (HOME / 'jobs').mkdir(exist_ok=True)
    with board() as b:
        taken = [j['id'] for j in b['jobs']] + [p.name for p in (HOME / 'jobs').iterdir()]
        n = max([int(m.group(1)) for m in (re.match(r'(\d+)', t) for t in taken) if m] or [0]) + 1
        id = f'{n:03d}-{slug}'
        j = {'id': id, 'title': title, 'feature': request, 'branch': f'factory/{id}', 'builder': '',
             'stage': 'intake', 'round': 0, 'base': 0, 'rounds': [], 'size': '', 'risk': [], 'surfaces': [],
             'reviewers': [], 'agents': {}, 'short': [], 'note': '', 'cost_usd': None,
             'started': now(), 'ended': None, 'updated': now()}
        try:
            route(j, b)
            w = tree(id)                                          # its own checkout, with what the commands need linked in
            keep_out(MAIN, '.claude/worktrees/', '.claude/worktrees/x')
            git(MAIN, 'worktree', 'add', str(w), '-b', f'factory/{id}', BASE)
        except Refused as e:
            stop(str(e))
        for rel in CONFIG['links']:
            if os.path.isabs(rel) or '..' in Path(rel).parts:     # only what is in the project, to the same place in its worktree
                continue
            if (MAIN / rel).exists() and not (w / rel).exists():
                (w / rel).parent.mkdir(parents=True, exist_ok=True)
                os.symlink(MAIN / rel, w / rel)
                keep_out(w, rel)
        folder(id).mkdir()
        (folder(id) / 'request.md').write_text(f'# {title}\n\n## Request\n\n{request}\n{from_talk(request)}')
        b['jobs'].append(j)
    return id


# ── the backlog: requests waiting to be run (backlog.md, this computer's own; the board's To do) ─────────────
BACKLOG = HOME / 'backlog.md'
BACKLOG_HEAD = """# Backlog

The factory's list of requests waiting to be run: one a line, in your own words (what you want, who asked,
anything already decided). The board shows it as To do, where lines are added, reworded, picked and run;
`/factory next` takes the first waiting line too.

<!-- how a line starts:   - [ ] waiting   ·   - [>] to be run as soon as there is room   ·   - [x] opened as a job -->

"""
MARK = {'todo': ' ', 'queued': '>', 'done': 'x'}
one_line = lambda text: ' '.join(str(text).split())


def backlog_lines() -> list[str]:
    if not BACKLOG.exists():
        BACKLOG.write_text(BACKLOG_HEAD)
    return BACKLOG.read_text().splitlines()


def backlog_items(lines: list[str] | None = None) -> list[dict]:
    out, inside = [], False                                       # an example in an HTML comment isn't a request
    for i, l in enumerate(backlog_lines() if lines is None else lines):
        if inside:
            inside = '-->' not in l
        elif m := re.match(r'(\s*)- \[([ xX>])\]\s+(.+?)\s*$', l):   # a request's own words never open a comment
            out.append({'line': i, 'indent': m.group(1), 'text': m.group(3),
                        'state': {' ': 'todo', '>': 'queued'}.get(m.group(2), 'done')})
        elif '<!--' in l:
            inside = '-->' not in l.split('<!--', 1)[1]
    return out


def backlog_change(change):
    """One change to the list, by one writer at a time. `change(lines, items)` edits `lines`, or raises Refused."""
    with lock('.board.lock'):
        lines = backlog_lines()
        said = change(lines, backlog_items(lines))
        BACKLOG.write_text('\n'.join(lines) + '\n')
        return said


def backlog_add(text: str, state: str = 'todo') -> str:
    text = one_line(text)
    if not text:
        raise Refused('Write the request first')

    def change(lines, items):
        if any(x['text'] == text and x['state'] != 'done' for x in items):
            raise Refused('That is on the list already')
        lines.insert(items[-1]['line'] + 1 if items else len(lines), f'- [{MARK[state]}] {text}')
    backlog_change(change)
    return text


def backlog_set(line: int, was: str, text: str | None = None, state: str | None = None, remove: bool = False):
    """Reword a waiting line, change what it waits for, or take it off. `was` is the line as the asker read it:
    a list that changed meanwhile is not written over."""
    def change(lines, items):
        it = next((x for x in items if x['line'] == line and x['text'] == was and x['state'] != 'done'), None)
        if not it:
            raise Refused('The list has changed since it was read: look again')
        if remove:
            del lines[line]
            return
        words = it['text'] if text is None else one_line(text)
        if not words:
            raise Refused('A request needs some words')
        lines[line] = f"{it['indent']}- [{MARK[state or it['state']]}] {words}"
    backlog_change(change)
    if text is not None:
        talk_reword(was, one_line(text))


# ── lines that came from a talk with Quinn, the producer (serve.py, talk.py): each keeps its context by its words ─
TALKS = HOME / 'talks'


def talk_lines() -> dict[str, dict]:
    """Every line put on the list from a talk: {its words: {talk, at, decided, open, aside}}."""
    out = {}
    for f in sorted(TALKS.glob('*/lines.json')) if TALKS.is_dir() else []:
        try:
            kept = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        for words, x in (kept.items() if isinstance(kept, dict) else []):
            if isinstance(x, dict):
                out[one_line(words)] = {**x, 'talk': f.parent.name}
    return out


def talk_line(text: str) -> dict | None:
    """The talk a request came from: its words as they were put on the list (a session may add a little round them)."""
    words, found = one_line(text), talk_lines()
    if words in found:
        return found[words]
    near = [(len(k), x) for k, x in found.items() if len(k) >= 24 and (k in words or (len(words) >= 24 and words in k))]
    return max(near, key=lambda n: n[0])[1] if near else None


def talk_reword(was: str, now: str):
    """A line from a talk reworded on the list still finds its context."""
    was, now = one_line(was), one_line(now)
    if was == now or not TALKS.is_dir():
        return
    for f in TALKS.glob('*/lines.json'):
        try:
            kept = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(kept, dict) and was in kept:
            kept[now] = {**kept.pop(was), 'reworded': now}
            tmp = f.with_name('.lines.json.tmp')
            tmp.write_text(json.dumps(kept, indent=1, ensure_ascii=False) + '\n')
            os.replace(tmp, f)
            return


def from_talk(request: str) -> str:
    """For request.md: what the talk the request came from settled about it, so what the person has already thought
    through isn't asked again."""
    x = talk_line(request)
    if not x:
        return ''
    at = TALKS / str(x.get('talk'))
    try:
        title = json.loads((at / 'talk.json').read_text()).get('title') or x['talk']
    except (OSError, ValueError):
        title = x['talk']
    part = lambda name, xs: f'\n{name}\n' + '\n'.join(f'- {one_line(i)}' for i in xs) + '\n' if xs else ''
    return (f"\n## From the talk\n\nThis request came out of talk {str(x['talk'])[:3]}, \"{title}\", where the person thought it through "
            f"with Quinn, the board's producer. The talk's folder is {at}/: notes.md has everything it settled, talk.md the whole "
            "conversation. What is under Decided is the person's own decision, made in that conversation: it is settled, don't "
            "ask about it again.\n"
            + part('Decided', x.get('decided') or []) + part('Still open', x.get('open') or [])
            + part('Set aside for later (not part of this request)', x.get('aside') or []))


def backlog_next(state: str = 'queued') -> str | None:
    """The first line waiting in that state, ticked: it is about to be opened as a job."""
    def change(lines, items):
        it = next((x for x in items if x['state'] == state), None)
        if it:
            lines[it['line']] = f"{it['indent']}- [x] {it['text']}"
            return it['text']
    return backlog_change(change)


def take() -> str:
    return backlog_next('queued') or backlog_next('todo') or stop('the backlog is empty', 3)   # what was told to run goes first


def in_backlog() -> int:
    return sum(x['state'] != 'done' for x in backlog_items())


# ── Quinn, standing in for the person (standin.py): intake's questions answered from the person's own earlier words where
# those settle them, a suggestion otherwise. What the person answers, agrees to or overrules is the evidence Quinn learns
# from: only their own words, one line each in standin/evidence.jsonl.
STANDIN = HOME / 'standin'
QUINN_HEAD = 'Quinn for you'                                   # how answers.md marks an answer Quinn gave
JOB_ID = re.compile(r'^\d{3}-[a-z0-9-]{1,40}$')


def intake_key(d: Path) -> str:
    """Which reading of intake a stand-in answer was for: its intake.md as it is."""
    import hashlib
    return hashlib.sha1(read_text(d / 'intake.md').encode()).hexdigest()[:12]


def read_text(path: Path) -> str:
    try:
        return path.read_text()
    except OSError:
        return ''


def asked(d: Path) -> list[str]:
    """intake.md's questions, a line each."""
    out, on = [], False
    for l in read_text(d / 'intake.md').splitlines():
        if re.match(r'^##\s+Questions?\s*$', l, re.I):
            on = True
        elif on and re.match(r'^#{1,2}\s', l):
            break
        elif on and re.match(r'^\s*\d+[.)]\s+\S', l):
            out.append(one_line(re.sub(r'^\s*\d+[.)]\s+', '', l)))
        elif on and out and l.strip() and l.startswith(' '):
            out[-1] += ' ' + one_line(l)
    return out


def stood_in(d: Path) -> dict:
    """What Quinn made of this job's questions (standin.md): {kind: ANSWERED|SUGGESTED|CANNOT, for, answer, teach}."""
    text = read_text(d / 'standin.md')
    if not text:
        return {}
    h = header(d / 'standin.md')
    part = lambda name: (re.search(rf'^## {name}\s*\n(.*?)(?=^## |\Z)', text, re.M | re.S) or [None, ''])[1].strip()
    return {'kind': h.get('STANDIN', ''), 'for': h.get('FOR', ''), 'answer': part('Answer'),
            'teach': [one_line(re.sub(r'^\s*[-*]\s+', '', l)) for l in part('What your answer teaches Quinn').splitlines() if l.strip().startswith(('-', '*'))]}


def heard(kind: str, id: str, person: str = '', quinn: str = '', questions: list | None = None, teach: list | None = None):
    """One thing the person said about Quinn's answers, or an answer of theirs: the evidence Quinn learns from."""
    STANDIN.mkdir(exist_ok=True)
    row = {'at': now(), 'job': id, 'kind': kind, 'questions': questions or [], 'quinn': quinn.strip(), 'person': person.strip(),
           'teach': teach or []}
    with (STANDIN / 'evidence.jsonl').open('a') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')


def answer(id: str, text: str, by: str = 'person') -> str:
    """intake's questions answered: by the person, or by Quinn for them (`by='quinn'`, from what they've said before)."""
    if not text.strip():
        stop('answer: the answer comes on stdin')
    with board() as b:
        j = job(b, id)
        d = folder(j['id'])
        if j['stage'] != 'needs-info':
            stop(f"{j['id']} has no questions waiting (it is at {j['stage']})")
        qs, q = asked(d), stood_in(d)
        mine = q if q.get('for') == intake_key(d) else {}
        try:
            move(j, 'intake', '')
        except Refused as e:
            stop(str(e))
        aside(d, 'intake')
        if by != 'quinn':
            aside(d, 'standin')                                   # what Quinn made of these questions is history now
        with (d / 'answers.md').open('a') as f:
            f.write(f"## {now()[:10]}{', ' + QUINN_HEAD if by == 'quinn' else ''}\n\n{text.strip()}\n\n")
        j['asked'] = {}
        if by == 'quinn':
            j['quinn'] = {'at': now(), 'questions': len(qs), 'asked': qs[:12]}
        else:
            j.pop('quinn', None)
            if mine.get('answer') and one_line(mine['answer']) == one_line(text):
                heard('agreed', j['id'], text, mine['answer'], qs, mine.get('teach'))      # Quinn's suggestion, taken as it was
            else:
                heard('answered', j['id'], text, mine.get('answer', ''), qs, mine.get('teach'))
        return j['id']


def agree(id: str) -> str:
    """The person read what Quinn answered for them and would have said the same."""
    with board() as b:
        j = job(b, id)
        if not (j.get('quinn') or {}).get('at') or j['quinn'].get('checked'):
            stop(f"{j['id']}: Quinn didn't answer anything for you here that is still to check")
        d = folder(j['id'])
        j['quinn']['checked'] = 'agreed'
        heard('agreed', j['id'], '(the same)', last_quinn(d), j['quinn'].get('asked') or [], [])
        return f"{j['id']}: noted, Quinn answered as you would have"


def last_quinn(d: Path) -> str:
    """The last answer Quinn gave for the person in this job's answers.md."""
    parts = re.split(rf'^## \d{{4}}-\d\d-\d\d, {QUINN_HEAD}\s*$', read_text(d / 'answers.md'), flags=re.M)
    said = re.split(r'^## ', parts[-1], flags=re.M)[0].strip() if len(parts) > 1 else ''
    return re.sub(r'\A\(Quinn answered for you[^)]*\)\s*', '', said)        # its answers, not the line that says whose they are


OVERRULABLE = ('intake', 'spec', 'on-hold')                    # before anything is built on the answer


def overrule(id: str, text: str) -> str:
    """The person would have answered otherwise. Before the build, the job goes back to intake with their answer (the
    server has stopped its session first); after, it is noted for Quinn, and the job is theirs to hold or drop."""
    if not text.strip():
        stop('overrule: your answer comes on stdin')
    with board() as b:
        j = job(b, id)
        if not (j.get('quinn') or {}).get('at') or j['quinn'].get('checked'):
            stop(f"{j['id']}: Quinn didn't answer anything for you here that is still to check")
        d = folder(j['id'])
        heard('overruled', j['id'], text, last_quinn(d), j['quinn'].get('asked') or [], [])
        j['quinn']['checked'] = 'overruled'
        if j['stage'] not in OVERRULABLE or j.get('paused'):
            return (f"{j['id']}: noted for Quinn. It is past its spec already ({j['stage']}), so it is being built on Quinn's answer: "
                    "put it on hold or drop it if that matters.")
        with (d / 'answers.md').open('a') as f:
            f.write(f'## {now()[:10]}, overruling Quinn\n\nThe person would not have answered as Quinn did above. Their own answer, '
                    f'which stands over Quinn\'s:\n\n{text.strip()}\n\n')
        if j['stage'] == 'on-hold':                           # intake reads it when the job comes back
            return f"{j['id']}: your answer is with it. Intake reads it when the job comes off hold."
        if j['stage'] == 'spec':
            move(j, 'intake', '')
            aside(d, 'spec')
        aside(d, 'intake')
        aside(d, 'standin')
        j['asked'] = {}
        return j['id']


def rework(id: str, text: str) -> str:
    if not text.strip():
        stop('rework: the note comes on stdin')
    with board() as b:
        j = job(b, id)
        d = folder(j['id'])
        try:
            move(j, 'build', '')
        except Refused as e:
            stop(str(e))
        with (d / 'rework.md').open('a') as f:
            f.write(f"## {now()[:10]}, after round {j['round']}\n\n{text.strip()}\n\n")
        if (b.get('turn') or {}).get('job') == j['id']:
            b.pop('turn')
        j['base'] = len(j['rounds'])                              # a build of its own: the full count of rounds again
        j.pop('reviewed', None)
        new_round(j, f"A note for you is in {d / 'rework.md'}, its last section. It's from a person and outranks the reviews.")
        return j['id']


def approve(id: str) -> str:
    with board() as b:
        j = job(b, id)
        try:
            move(j, 'merge', 'approved by hand')
        except Refused as e:
            stop(str(e))
        j['short'] = []                                           # a person's look stands in for the model that wasn't there
        checked = j.get('merge_gate') or {}
        if checked.get('verdict') == 'FAIL':                      # … and for a suite they were told fails, on this commit only
            j['accepted'] = checked.get('commit')
        return j['id']


def retry(id: str) -> str:
    with board() as b:
        j = job(b, id)
        last = j['rounds'][-1] if j.get('rounds') else {}
        if j['stage'] != 'needs-human' or 'pending' not in (last.get('reviews') or {}).values():
            stop(f"{j['id']} isn't waiting for a review that never came")
        move(j, 'review', '')
        j['asked'] = {}
        return j['id']


def hold(id: str) -> str:
    """A person puts a job on hold, wherever it is short of merged: it keeps its stage and its files, nothing steps it
    and the board's server starts nothing for it, until they say go. The board stops its session first."""
    with board() as b:
        j = job(b, id)
        if j['stage'] in ('merged', 'dropped'):
            stop(f"{j['id']} is {j['stage']}: there is nothing to hold")
        j['paused'], j['updated'] = now(), now()
        if (b.get('turn') or {}).get('job') == j['id']:
            b.pop('turn')                                         # its place at the merge is given up: it queues again
        return f"{j['id']} is on hold where it was ({j['stage']}). {SELF} go {j['id']} carries it on."


def go(id: str) -> str:
    with board() as b:
        j = job(b, id)
        if not j.pop('paused', None):
            stop(f"{j['id']} isn't on hold by a person")
        j['updated'] = now()
        if j['stage'] == 'on-hold':
            return f"{j['id']} is off your hold and waits for {' and '.join(j.get('after', [])) or 'its other job'} again, as before."
        return f"{j['id']} goes on from {j['stage']}: step it (/factory resume {j['id']})."


def drop(id: str) -> str:
    with board() as b:
        j = job(b, id)
        j.pop('paused', None)
        try:
            move(j, 'dropped', 'given up')
        except Refused as e:
            stop(str(e))
        if (b.get('turn') or {}).get('job') == j['id']:
            b.pop('turn')
        git(MAIN, 'worktree', 'remove', '--force', str(tree(j['id'])), check=False)
        return f"{j['id']} is dropped. Its branch {j['branch']} is kept: git branch -D {j['branch']} removes it."


def turn(who: str) -> str:
    with board() as b:
        t = b.get('turn')
        if t and t.get('job') != who:
            stop(f"the merge turn is {t['job']}'s, since {t['since']}")
        b['turn'] = {'job': who, 'since': (t or {}).get('since') or now()}
    return f'the merge turn is yours ({who})'


def land(branch: str, keep: bool = False) -> int:
    """A change made by hand (the factory itself, or anything a person asked a session for), onto the base branch the way
    a job goes, so it can be made while jobs run. It waits for the merge turn, however long a job's last checks take;
    brings the branch up to date with what merged meanwhile; merges it, never forced; gives the turn back; and removes
    the branch and its worktree. A job that was built on the base branch of before meets the change when it reaches the
    merge queue, as it meets any other job's. The board's server starts again by itself when its own code has changed
    (serve.py `renew`)."""
    if branch == BASE or branch.startswith('factory/'):
        stop("that isn't a change made by hand: a job's branch goes through its checks, reviews and the merge queue")
    if git(MAIN, 'branch', '--show-current').stdout.strip() != BASE:
        stop(f"the main checkout isn't on {BASE}, so nothing can be merged into it: git -C {MAIN} switch {BASE}")
    if git(MAIN, 'rev-parse', '--verify', '--quiet', f'refs/heads/{branch}', check=False).returncode:
        stop(f'no branch {branch}')
    where = next((Path(l.split(' ', 1)[1]) for block in git(MAIN, 'worktree', 'list', '--porcelain').stdout.split('\n\n')
                  if f'branch refs/heads/{branch}' in block.split('\n') for l in block.split('\n') if l.startswith('worktree ')), None)
    if where and git(where, 'status', '--porcelain').stdout.strip():
        stop(f"{where} has changes that are not committed: commit them, or they would be lost with the worktree")
    if not git(MAIN, 'rev-list', f'{BASE}..{branch}').stdout.strip():
        stop(f'{branch} has nothing that {BASE} does not')
    who, said = f'by hand: {branch}', ''
    while True:                                               # the turn: one thing at a time moves the base branch
        with board() as b:
            t = b.get('turn')
            if not t or t.get('job') == who:
                b['turn'] = {'job': who, 'since': (t or {}).get('since') or now()}
                break
        if t['job'] != said:
            said = t['job']
            print(f"the merge turn is {said}'s (since {t['since']}): waiting for it", flush=True)
        time.sleep(10)
    made = None
    try:
        if git(MAIN, 'merge-base', '--is-ancestor', BASE, branch, check=False).returncode:      # it has moved on
            if not where:
                made = where = MAIN / '.claude' / 'worktrees' / f"land-{re.sub(r'[^A-Za-z0-9]+', '-', branch)}"
                keep_out(MAIN, '.claude/worktrees/', '.claude/worktrees/x')
                git(MAIN, 'worktree', 'add', str(where), branch)
            r = git(where, 'rebase', BASE, check=False)
            if r.returncode:
                files = git(where, 'diff', '--name-only', '--diff-filter=U', check=False).stdout.split()
                git(where, 'rebase', '--abort', check=False)
                print(f"{branch} and what merged meanwhile change the same lines in: {', '.join(files) or 'see git'}.\n"
                      f"Bring it up to date by hand (git rebase {BASE}, in {where}), then land it again. Nothing was merged.", flush=True)
                made = None                                   # (kept: that is where it is put right)
                return 1
            print(f'{branch} brought up to date with {BASE}', flush=True)
        files = changed_files(MAIN, f'{BASE}...{branch}', check=True)
        git(MAIN, 'merge', '--ff-only', branch)
        if needs_rebuild(files):
            with board() as b:
                b['rebuild'] = True
    finally:
        with board() as b:
            if (b.get('turn') or {}).get('job') == who:
                b.pop('turn')
        if made:
            git(MAIN, 'worktree', 'remove', '--force', str(made), check=False)
    print(f"{branch} is on {BASE} ({git(MAIN, 'rev-parse', '--short', BASE).stdout.strip()})", flush=True)
    if not keep:
        if where and where.exists():
            git(MAIN, 'worktree', 'remove', str(where), check=False)
        git(MAIN, 'branch', '-d', branch, check=False)
    if any(f.startswith(('factory/serve.py', 'factory/factory.py', 'factory/talk.py', 'factory/pairing.py', 'factory/config.json')) for f in files):
        print("the board's own code changed: its server starts again by itself in a few seconds", flush=True)
    return 0


def rebuild() -> int:
    """config.json's `rebuild` lines, run in the main checkout as one heavy command, on the merge turn."""
    lines = CONFIG['rebuild']
    if not lines:
        with board() as b:
            b.pop('rebuild', None)
        print('There is nothing to rebuild: config.json\'s "rebuild" has no commands.', flush=True)
        return 0
    print(turn('rebuild'), flush=True)                        # refused while a job is merging
    try:
        code = heavy(['sh', '-c', 'cd "$0" && ' + ' && '.join(lines), str(MAIN)])
    finally:
        with board() as b:
            if (b.get('turn') or {}).get('job') == 'rebuild':
                b.pop('turn')
    if code == 0:
        with board() as b:
            b['rebuild'] = False
    print(f'{THING} is rebuilt from {BASE}' if code == 0 else f'the rebuild failed (exit {code}): {THING} is still behind {BASE}', flush=True)
    return code


def queue() -> str:
    b, m = read(), machine()
    out = []
    for j in b['jobs']:
        if j.get('paused'):
            out.append(f"on hold  {j['id']}  {j['stage']}  — put on hold by a person: {SELF} go {j['id']}")
        elif j['stage'] in RUNNING:
            out.append(f"running  {j['id']}  {j['stage']}" + (f" r{j['round']}" if j['round'] else '')
                       + f"      if none of its agents is running any more: {SELF} step {j['id']} --resume")
        elif j['stage'] in WAITING:
            out.append(f"waiting  {j['id']}  {j['stage']}  — {j.get('note', '')}")
        elif j['stage'] in HELD:
            out.append(f"on hold  {j['id']}  — {j.get('note', '')}")
    running = sum(j['stage'] in RUNNING and not j.get('paused') for j in b['jobs'])
    out.append(f"{running} of {m['jobs']} running · room for {max(0, m['jobs'] - running)} more · backlog: {in_backlog()} waiting"
               + (f' · {THING} is behind {BASE}' if behind(b) else ''))
    return '\n'.join(out)


def show() -> str:
    b, m = read(), machine()
    live = [j for j in b['jobs'] if j['stage'] in RUNNING + WAITING + HELD]
    out = [f"{sum(j['stage'] in RUNNING and not j.get('paused') for j in live)} of {m['jobs']} running · heavy commands at once: {m['heavy']}"
           + (f" · merging: {b['turn']['job']}" if b.get('turn') else '')
           + (f' · {THING} is behind {BASE}: rebuild due' if behind(b) else '')
           + (f" · models: {' '.join(b['models'])}" if b.get('models') else '')]
    out += [f'{m} not used for now: {why_not(m)}' for m in CONFIG['watch'] if why_not(m)]
    for j in live:
        r = j['rounds'][-1] if j.get('rounds') else {}
        marks = ' '.join(f"{k}:{'✓' if v == 'PASS' else '✕' if v == 'CHANGES' else '…'}" for k, v in (r.get('reviews') or {}).items())
        out.append(f"  {j['id']}  {j['stage']}" + (f" r{j['round']}" if j['round'] else '') + (f"  {j['size']}" if j.get('size') else '')
                   + (f"  checks:{'✓' if r['gate'] == 'PASS' else '✕'}" if r.get('gate') else '') + (f'  {marks}' if marks else '')
                   + (f"  ${j['cost_usd']:.2f}" if j.get('cost_usd') else '') + (f"  — {j['note']}" if j.get('note') else ''))
    merged = sorted((j for j in b['jobs'] if j['stage'] == 'merged'), key=lambda j: j.get('updated', ''))[-3:]
    out += [f"  {j['id']}  merged  — {j.get('note', '')}" for j in merged]
    return '\n'.join(out)


# ── is everything in place? ──────────────────────────────────────────────────────────────────────────────────
PLACEHOLDER = 'FACTORY-PLACEHOLDER'                           # what an unfilled checks.sh and project.md have in them
STATE_FILES = ['board.json', 'board.tmp', 'machine.json', 'models.json', 'estimates.json', 'backlog.md', '.board.lock', '.board-share.json',
               '.board-networks.json', '.pairing/ca.key', 'jobs/x/spec.md', 'runs/x.log', 'talks/memory.md', 'lessons/lessons.json']


def who_listens(port: int) -> tuple[str, str]:
    """What answers on this computer's port: ('free', ''), ('ours', …), ('board', the other project's name) or ('taken', '')."""
    import http.client
    import socket
    try:
        socket.create_connection(('127.0.0.1', port), timeout=2).close()
    except OSError:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:                                                  # nothing answers: can it be listened on?
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(('127.0.0.1', port))
            return 'free', ''
        except OSError as e:
            return 'taken', e.strerror or ''
        finally:
            s.close()
    try:
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=4)
        try:
            c.request('GET', '/api/state')
            d = json.loads(c.getresponse().read(4_000_000))
        finally:
            c.close()
        if isinstance(d, dict) and d.get('ident') == IDENT:
            return 'ours', ''
        if isinstance(d, dict) and d.get('ident'):
            return 'board', one_line(d.get('name') or '')[:60]
    except (OSError, ValueError, http.client.HTTPException):
        pass
    return 'taken', ''


def doctor() -> int:
    """Says, a line each, whether everything the factory needs is there, and how to put right what isn't. 1 if it isn't."""
    out: list[tuple[str, str, str]] = []

    def say(kind: str, what: str, fix: str = ''):
        out.append((kind, what, fix))

    def check(ok, good: str, wrong: str, fix: str, kind: str = 'PROBLEM') -> bool:
        say('OK', good) if ok else say(kind, wrong, fix)
        return bool(ok)
    ask = lambda *a: git(MAIN, *a, check=False)
    have = lambda f: f.read_text(errors='replace') if f.is_file() else ''
    say('OK', f'Python {sys.version.split()[0]}')             # an older one was refused before this
    if not shutil.which('git'):
        say('PROBLEM', 'git is not installed', 'install git')
    elif check(ask('rev-parse', '--is-inside-work-tree').stdout.strip() == 'true', f'{MAIN} is a git repository',
               f'{MAIN} is not a git repository', f'git -C "{MAIN}" init -b {BASE}, and commit what is there'):
        if check(ask('rev-parse', '-q', '--verify', 'HEAD').returncode == 0, 'it has commits', 'it has no commit yet',
                 'make a first commit: a job starts from one'):
            on = ask('branch', '--show-current').stdout.strip()
            if check(ask('rev-parse', '-q', '--verify', f'refs/heads/{BASE}').returncode == 0, f'the base branch is {BASE}',
                     f'there is no branch {BASE}', f'set "base" in factory/config.json to the branch work merges into (now on {on or "no branch"})'):
                check(on == BASE, f'the main checkout is on {BASE}', f'the main checkout is on {on or "no branch"}, not {BASE}',
                      f'git -C "{MAIN}" switch {BASE}')
        who = [os.environ.get(f'GIT_AUTHOR_{k.upper()}') or ask('config', f'user.{k}').stdout.strip() for k in ('name', 'email')]
        check(all(who), "git knows who commits", 'git does not know who commits',
              'git config user.name "…" and git config user.email "…"')
        check(ask('rev-parse', '-q', '--verify', 'refs/heads/factory').returncode != 0, 'no branch is called just "factory"',
              'a branch is called just "factory": git then cannot make factory/<job>', 'git branch -m factory some-other-name')
        shown = [f for f in STATE_FILES if ask('check-ignore', '-q', f'factory/{f}').returncode]
        check(not shown, "the factory's working state is ignored by git",
              f"git does not ignore the factory's working state: {', '.join(f'factory/{f}' for f in shown[:4])}{', …' if len(shown) > 4 else ''}",
              'put factory/.gitignore back (install again), and git rm --cached what is tracked')
    claude = CONFIG['runner'][0] if CONFIG['runner'] else 'claude'
    check(shutil.which(claude), f'{claude} is on the PATH', f'{claude} is not on the PATH',
          'install Claude Code, or set "runner" in factory/config.json')
    check(not CONFIG_ERROR, 'config.json reads', CONFIG_ERROR, 'put it right in factory/config.json')
    agents = MAIN / '.claude' / 'agents'
    missing = [f'{PREFIX}{x}.md' for x in [*ROLES, 'producer', 'stand-in'] if not (agents / f'{PREFIX}{x}.md').is_file()]
    check(not missing, 'every station has its agent', f"no agent file for: {', '.join(missing)} (in .claude/agents/)",
          'install again, or add the file; "agent_prefix" in factory/config.json is what their names begin with')
    unfilled = [f.name for f in agents.glob(f'{PREFIX}*.md') if re.search(r'\{\{\w+\}\}', have(f))] if agents.is_dir() else []
    if unfilled:
        say('WARN', f"these agents still have a {{{{…}}}} to fill in: {', '.join(unfilled)}", 'install again')
    checks = HOME / 'checks.sh'
    if check(checks.is_file(), 'checks.sh is there', 'there is no factory/checks.sh', 'write one: the commands that check a change, stopping at the first that fails'):
        check(os.access(checks, os.X_OK), 'checks.sh can be run', 'factory/checks.sh is not executable', f'chmod +x "{checks}"')
        if re.search(rf'^\s*#\s*{PLACEHOLDER}\b', have(checks), re.M):
            say('WARN', 'factory/checks.sh is still the placeholder: it does not check this project yet', "write this project's checks in it")
    check(shutil.which('bash'), 'bash is there', 'bash is not installed', 'install bash: it runs factory/checks.sh')
    project = HOME / 'project.md'
    if not project.is_file():
        say('WARN', 'there is no factory/project.md: the agents read it to know what this project is', 'write it: what it is, who uses it, how to run and check it')
    elif PLACEHOLDER in have(project):
        say('WARN', 'factory/project.md is not filled in yet', 'write what the project is, who uses it, how to run and check it')
    port = CONFIG['port']
    for p, what in [(port, 'the board')] + ([(port + 1, 'paired devices')] if CONFIG['share'] else []):
        kind, by = who_listens(p)
        if kind == 'free':
            say('OK', f'port {p} is free for {what}')
        elif kind == 'ours':
            say('OK', f'port {p}: the board is up')
        elif p != port:                                       # the encrypted port answers nobody without a key
            say('WARN', f'port {p}, for paired devices, is in use', "if it isn't this board's own, set another \"port\" in factory/config.json")
        else:
            say('PROBLEM', f"port {p} is taken{f' by the board of {by}' if by else ''}", 'set another "port" in factory/config.json (leave one free after it)')
    if CONFIG['share']:
        say('OK', 'the board is shared with devices that sign in, on networks you trust ("share" in factory/config.json)')
    for kind, what, fix in out:
        print(f'{kind:<8} {what}' + (f'\n         fix: {fix}' if fix and kind != 'OK' else ''))
    bad = sum(k == 'PROBLEM' for k, _, _ in out)
    print(f"\n{bad} problem{'s' * (bad != 1)} to put right." if bad else '\nReady.')
    return 1 if bad else 0


def main(argv: list[str]):
    if not argv or argv[0] in ('-h', '--help', 'help'):
        return print(__doc__)
    cmd, a = argv[0], argv[1:]
    if cmd in ('--version', '-V', 'version'):
        return print(version() or 'unknown')
    if unsupported():
        stop(unsupported())
    if cmd == 'url':
        return print(f"http://127.0.0.1:{CONFIG['port']}/dashboard.html")
    if cmd == 'doctor':
        sys.exit(doctor())
    if CONFIG_ERROR:
        stop(CONFIG_ERROR)
    need = lambda n, how: len(a) >= n or stop(f'usage: factory.py {cmd} {how}')
    if cmd == 'machine':
        print(json.dumps(machine('--again' in a), indent=2))
    elif cmd == 'heavy':
        sys.exit(heavy(a[1:] if a[:1] == ['--'] else a))
    elif cmd == 'await':
        need(1, '<pid>')
        if not a[0].isdigit() or int(a[0]) < 2:
            stop('await: the process id of a command, a number')
        for _ in range(270):
            try:
                os.kill(int(a[0]), 0)
            except ProcessLookupError:
                sys.exit(print(f'{a[0]} ended'))
            except PermissionError:
                pass
            time.sleep(2)
        print(f'{a[0]} is still running: wait again')
    elif cmd == 'checks':
        top = Path(git(Path.cwd(), 'rev-parse', '--show-toplevel').stdout.strip())
        r = run_checks(top, '--full' in a)
        print(r.stdout, end='')
        sys.exit(r.returncode)
    elif cmd == 'models':
        need(1, '<alias …>   (as your Agent tool offers them)')
        known = [m for m in CONFIG['ladder'] if m in a]
        with board() as b:
            b['models'] = known
        print('models this session can spawn: ' + (' '.join(known) or f"none of {' '.join(CONFIG['ladder'])}"))
        for m in known:
            if why_not(m):
                print(f'  {m} is not used for now: {why_not(m)}; its stations go to the next model down')
    elif cmd == 'refused':
        need(1, '<alias>   (a model your Agent tool refused to spawn)')
        saw(a[0], False, f'a session could not spawn it ({now()})')
        print(f'{a[0]} is not used until its next test finds it answering; its stations go to the next model down')
    elif cmd == 'estimates':
        if '--backfill' in a:
            print(f'{backfill()} merged jobs added to the ledger')
        d = relevel(ledger())
        keep_ledger(d)
        for k, v in sorted(d['levels'].items(), key=lambda kv: (int(kv[0].split(':')[0]), kv[0])):
            print(f"{k:>18}  {v['work']:>4} min of work  ({v['low']}–{v['high']}, {v['jobs']} job{'s' * (v['jobs'] != 1)}; latest {', '.join(x[:3] for x in v['like'])})")
        acc = d['accuracy']
        print(f"estimates: {acc.get('within', 0)} of the last {acc.get('last', 0)} within 30%" + (f", real ÷ first said {acc['middle']}" if acc.get('middle') else ''))
    elif cmd == 'lessons':
        if a[:1] == ['--backfill']:
            n = backfill_lessons() if LESSON_SEED.exists() else 0
            print(f'{n} observations from {LESSON_SEED.name} added' if LESSON_SEED.exists() else f'no {LESSON_SEED.name} here')
        elif a[:1] and a[0] in ('dismiss', 'keep', 'restore', 'use'):
            need(3, f'{a[0]} <station> <label>')
            print(choose_lesson(a[0], a[1], a[2]))
            return
        elif a[:1] == ['for']:
            need(3, 'for <job-id> <station>   (the lines that station would get now)')
            b = read()
            print('\n'.join(teach(role_of(a[2]) or a[2], job(b, a[1]), b, record=False)) or '(nothing)')
            return
        print(lessons_text(relearn()))
    elif cmd == 'report':
        need(2, '<job-id> <station | unsure> [--label <label>]   (what went wrong on stdin)')
        label = a[a.index('--label') + 1] if '--label' in a and a.index('--label') + 1 < len(a) else ''
        print(report(a[0], a[1], sys.stdin.read(), label))
    elif cmd == 'probe':
        for line in test_watched(every=True) if not a else []:
            print(line)
        for alias in a:
            if alias not in CONFIG['watch']:
                stop(f'{alias} is not one config.json watches')
            ok, why = probe(alias)
            if ok is not None:
                saw(alias, ok, why)
            print(f"{alias}: {'usable' if ok else 'not usable' if ok is False else 'unknown, the last test stands'} — {why}")
    elif cmd == 'open':
        need(2, '<words> <title>   (the request on stdin)')
        id = open_job(a[0], a[1], sys.stdin.read())
        print(id)
        print(step(id))
    elif cmd == 'step':
        need(1, '<job-id> [<station that came back>] [--resume]')
        rest = [x for x in a[1:] if x not in ('--resume', '--')]
        print(step(a[0], station(rest[0]) if rest else None, '--resume' in a))
    elif cmd == 'gate':
        need(1, '<job-id> [--full]')
        sys.exit(gate(a[0], '--full' in a))
    elif cmd == 'take':
        print(take())
    elif cmd == 'backlog':
        print('\n'.join(f"{'next up' if x['state'] == 'queued' else 'waiting':8} {x['text']}" for x in backlog_items() if x['state'] != 'done')
              or 'nothing is waiting')
    elif cmd == 'add':
        print(f'added: {backlog_add(sys.stdin.read())}')
    elif cmd == 'queue':
        print(queue())
    elif cmd == 'show':
        print(show())
    elif cmd == 'answer':
        need(1, '<job-id> [--quinn]   (the words on stdin)')
        print(step(answer(a[0], sys.stdin.read(), 'quinn' if '--quinn' in a else 'person')))
    elif cmd == 'rework':
        need(1, '<job-id>   (the words on stdin)')
        print(step(rework(a[0], sys.stdin.read())))
    elif cmd == 'overrule':
        need(1, '<job-id>   (your own answer on stdin)')
        out = overrule(a[0], sys.stdin.read())
        print(step(out) if JOB_ID.match(out) else out)
    elif cmd == 'agree':
        need(1, '<job-id>')
        print(agree(a[0]))
    elif cmd == 'approve':
        need(1, '<job-id>')
        print(step(approve(a[0])))
    elif cmd == 'retry':
        need(1, '<job-id>')
        print(step(retry(a[0])))
    elif cmd == 'release':
        ids = release(a[0] if a else None)
        for id in ids:
            print(id)
            print(step(id))
        if not ids:
            print('nothing on hold can go on yet')
    elif cmd == 'hold':
        need(1, '<job-id>')
        print(hold(a[0]))
    elif cmd == 'go':
        need(1, '<job-id>')
        print(go(a[0]))
    elif cmd == 'drop':
        need(1, '<job-id>')
        print(drop(a[0]))
    elif cmd == 'builder':
        need(2, '<job-id> <agent id>')
        with board() as b:
            job(b, a[0])['builder'] = a[1]
    elif cmd == 'turn':
        need(1, '<job-id | rebuild>')
        print(turn(a[0]))
    elif cmd == 'give':
        need(1, '<job-id | rebuild>')
        with board() as b:
            if (b.get('turn') or {}).get('job') == a[0]:
                b.pop('turn')
    elif cmd == 'land':
        keep = '--keep' in a
        a = [x for x in a if x != '--keep']
        need(1, '<branch> [--keep]')
        sys.exit(land(a[0], keep))
    elif cmd == 'rebuild':
        sys.exit(rebuild())
    elif cmd == 'rebuilt':
        with board() as b:
            b['rebuild'] = False
            if (b.get('turn') or {}).get('job') == 'rebuild':
                b.pop('turn')
    else:
        stop(f'factory.py: no such command: {cmd}   (--help lists them)')


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except Refused as e:
        stop(str(e))
