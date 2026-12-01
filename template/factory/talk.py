"""Talk: the board's conversation with Quinn, the producer: where the person thinks an idea through and gathers what is
wanted before anything is asked for. It isn't intake: it doesn't measure feasibility, and it decides nothing.

Each reply is one Claude Code run with read-only tools (`claude -p`, in the main checkout, the model and effort of
config.json's `talk`), its instructions `.claude/agents/<agent_prefix>producer.md`. It may read the repo, the board and the job
files; it writes nothing. What it keeps comes back at the end of its reply as blocks this module takes out and
writes, only inside talks/, so a new session always has the conversations and decisions to go by:

    talks/memory.md                what Quinn remembers across talks: the person's standing preferences and decisions,
                                   dated with their talk, and (kept here, not by Quinn) a line for every talk
    talks/<nnn>-<slug>/talk.md     the whole conversation, a dated turn each
    talks/<nnn>-<slug>/notes.md    Decided · Open · Set aside · On the list (the last kept here: what was put on the list)
    talks/<nnn>-<slug>/session.json  the Claude session it resumes, its model, what it has cost
    talks/<nnn>-<slug>/talk.json   its title, whether it is closed, and a note for Quinn's next turn
    talks/<nnn>-<slug>/lines.json  the lines put on the To do list from it, each with its own context, by its words
    talks/<nnn>-<slug>/turns/      each run's own output, for when something went wrong (not shown)

A turn resumes the talk's session; one that can't be resumed (gone, or on another computer) starts a new session
seeded with memory.md, the talk's notes and the end of its conversation. A brand-new talk is seeded with memory.md,
so earlier decisions are known. One turn at a time per talk, ten minutes at most; the run is a process of its own
(turn.json), so a server started again in the middle of one finishes it.

Only Python's standard library.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

import factory as F

TALKS = F.HOME / 'talks'
MEMORY = TALKS / 'memory.md'
PRODUCER = F.MAIN / '.claude' / 'agents' / f'{F.PREFIX}producer.md'
ID = re.compile(r'\d{3,6}-[a-z0-9-]{1,40}\Z')
TIMEOUT = 10 * 60                                             # a turn that takes longer is stopped
WORDS = 20_000                                                # the longest message taken (serve.py's limit for a note)
NOTES_MAX, MEMORY_MAX, REPLY_MAX = 32_000, 48_000, 60_000     # what a reply's blocks may be, at most
SESSION_TURNS = 8                                             # a session is picked up for this many turns at most …
SESSION_READ = 400_000                                        # … and while its last turn read less than this (tokens): then a new one
LOG = TALKS / 'factory-log.md'                                # what the factory has done, made again before each new session
LOG_SHOWN = 15                                                # the newest entries a new session is given; the rest it reads
SEED_TAIL = 14_000                                            # how much of the conversation a new session is given
TOOLS = ['Read', 'Grep', 'Glob']                               # nothing else: a write is refused
NOT = ['Bash', 'Edit', 'Write', 'NotebookEdit', 'WebFetch', 'WebSearch', 'Agent', 'ToolSearch']
# what the board keeps to itself is not read either (the reads are inside the main checkout only: none is allowed by
# name, so one outside it would ask, and nobody is there to say yes)
SECRET = ['./factory/.board-share.json', './factory/.board-networks.json', './factory/.pairing/**', './.env', './.env.*', './**/.env', './**/.env.*',
          './**/*.pem', './**/*.key', './**/id_rsa*', './**/id_ed25519*']
HEADS = [('decided', 'Decided'), ('open', 'Open'), ('aside', 'Set aside'), ('listed', 'On the list')]
LIST_ASK = ("[From the factory, not the person] The person chose *Put it on the list*. Reply with a sentence or two: "
            "the requests this talk has settled, and anything still open that a builder would have to guess. Then the "
            "<notes> block as always, and a <lines> block: a JSON array of the requests, each "
            '{"text": …, "decided": […], "open": […], "aside": […]}, as your instructions say. '
            "Only what is settled enough to build; an empty array if nothing is yet, and why.")
lock = threading.Lock()                                       # one writer of the talks at a time
ours: dict[str, subprocess.Popen] = {}                        # the runs this server started, by talk
TEST = False                                                  # serve.py --test: nothing else differs, this is for its log


def stamp() -> str:
    return time.strftime('%Y-%m-%d %H:%M')


def iso() -> str:
    return F.now()


def write(path: Path, text: str):
    """Swapped in whole, never half-written, and only inside talks/."""
    path = path.resolve()
    if TALKS.resolve() not in path.parents:
        raise F.Refused('Not a talk file')
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.{secrets.token_hex(4)}.tmp')
    tmp.write_text(text)
    os.replace(tmp, path)


def read(path: Path, default: str = '') -> str:
    try:
        return path.read_text()
    except OSError:
        return default


def jread(path: Path, default=None):
    try:
        v = json.loads(path.read_text())
        return v if isinstance(v, type(default)) or default is None else default
    except (OSError, ValueError):
        return default


def folder(id: str) -> Path:
    if not ID.match(str(id)) or not (TALKS / id / 'talk.json').exists():
        raise F.Refused('No such talk')
    return TALKS / id


def config() -> dict:
    t = F.CONFIG['talk']
    return {'model': str(t.get('model') or 'opus'), 'effort': str(t.get('effort') or 'medium')}


def claude() -> str | None:
    return shutil.which('claude')


# ── what a talk is: its conversation, its notes ─────────────────────────────────────────────────────────────────
TURN = re.compile(r'^## (You|Quinn) · (\d{4}-\d\d-\d\d \d\d:\d\d)\s*$', re.M)


def messages(id: str) -> list[dict]:
    text, out = read(TALKS / id / 'talk.md'), []
    parts = TURN.split(text)
    for i in range(1, len(parts) - 2, 3):
        out.append({'who': 'you' if parts[i] == 'You' else 'quinn', 'at': parts[i + 1], 'text': parts[i + 2].strip()})
    return out


def said(id: str, who: str, text: str):
    """One more turn of the conversation, in talk.md. A line of it that would read as a turn's heading is moved over."""
    text = re.sub(r'^(## (?:You|Quinn) · )', r' \1', text.strip(), flags=re.M)
    path = TALKS / id / 'talk.md'
    write(path, read(path).rstrip('\n') + f"\n\n## {'You' if who == 'you' else 'Quinn'} · {stamp()}\n\n{text}\n")


def sections(md: str) -> dict:
    """notes.md as the board shows it: its title, its state, and the bullets under each heading."""
    out = {'title': '', 'state': '', **{k: [] for k, _ in HEADS}}
    names = {h.lower(): k for k, h in HEADS}
    at = None
    for l in md.splitlines():
        if m := re.match(r'^#\s+(.+?)\s*$', l):
            out['title'] = out['title'] or m[1]
        elif m := re.match(r'^State:\s*(.+?)\s*$', l, re.I):
            out['state'] = m[1]
        elif m := re.match(r'^##\s+(.+?)\s*$', l):
            at = names.get(m[1].strip().lower())
        elif at and (m := re.match(r'^\s*[-*]\s+(.+?)\s*$', l)):
            out[at].append(m[1])
        elif at and l.strip() and out[at]:
            out[at][-1] += ' ' + l.strip()
    return out


def notes_md(title: str, n: dict) -> str:
    body = '\n\n'.join(f"## {h}\n" + ('\n'.join(f'- {x}' for x in n.get(k) or []) or '') for k, h in HEADS)
    return f"# {title}\nState: {n.get('state') or 'just started'}\n\n{body}\n"


def listed(id: str) -> list[str]:
    """What was put on the list from this talk: kept by the server, not by Quinn."""
    return [f"{x.get('at', '')[:10]}: {t}".strip(': ') for t, x in (jread(TALKS / id / 'lines.json', {}) or {}).items()]


def info(id: str) -> dict:
    return jread(TALKS / id / 'talk.json', {}) or {}


def keep_info(id: str, **change):
    with lock:
        write(TALKS / id / 'talk.json', json.dumps({**info(id), **change, 'updated': iso()}, indent=1) + '\n')


# ── memory.md: what Quinn remembers across talks, and the list of talks (kept here) ─────────────────────────────
MEMORY_HEAD = """# What Quinn remembers

Across every talk on the board: the person's standing preferences and decisions, each dated with the talk it came
from, what was tried and how it went, and a line for every talk. Quinn keeps the first three; the board's server
keeps the list of talks.

## Standing preferences

## Decisions

## Tried and learnt
"""


def index() -> str:
    rows = []
    for id in ids():
        i, n = info(id), sections(read(TALKS / id / 'notes.md'))
        rows.append(f"- {id[:3]} · {i.get('title') or id} · {n['state'] or 'just started'}"
                    f"{' · closed' if i.get('closed') else ''} · last said {str(i.get('updated') or '')[:10]} · {id}/")
    return '## Talks\n\n' + ('\n'.join(rows) or '- none yet') + '\n'


def memory(given: str | None = None) -> str:
    """memory.md as it is (or with what Quinn gave), its list of talks made again from the talks themselves."""
    text = given if given is not None else read(MEMORY, MEMORY_HEAD)
    text = re.split(r'^## Talks\s*$', text, maxsplit=1, flags=re.M)[0].rstrip() + '\n\n'
    return text + index()


def keep_memory(given: str | None = None):
    with lock:
        write(MEMORY, memory(given))


def ids() -> list[str]:
    try:
        return sorted(p.name for p in TALKS.iterdir() if ID.match(p.name) and (p / 'talk.json').exists())
    except OSError:
        return []


# ── a turn: one run of Claude Code, in a process of its own ─────────────────────────────────────────────────────
def busy(id: str) -> dict | None:
    t = jread(TALKS / id / 'turn.json', {})
    return t or None


def system_prompt() -> str:
    text = read(PRODUCER)
    return re.sub(r'\A---\n.*?\n---\n', '', text, flags=re.S).strip() or 'You are Quinn, the producer.'


def factory_log() -> str:
    """What the factory has done, a job a few lines, newest first: what was asked, how it ended, what sent it back,
    where its files are. Made from the board and the jobs' folders, so Quinn knows what was done, what worked and
    what didn't without reading every job."""
    rows, learnt = [], {}
    try:                                                          # what went wrong in each job, as the lessons label it
        for o in F.observations():
            for label in o.get('labels') or []:
                learnt.setdefault(o['job'], []).append(f"{label} ({F.ROLE_NAME.get(o.get('who'), o.get('who'))}"
                                                       + (f", missed by {', '.join(F.ROLE_NAME.get(r, r) for r in o['missed_by'])}" if o.get('missed_by') else '') + ')')
    except Exception:
        learnt = {}
    for j in sorted(F.read().get('jobs', []), key=lambda j: str(j.get('ended') or j.get('updated') or ''), reverse=True):
        back = []
        for n, r in enumerate(j.get('rounds') or [], 1):
            why = (['the checks failed'] if r.get('gate') == 'FAIL' else []) + [f'{k} wanted changes' for k, v in (r.get('reviews') or {}).items() if v == 'CHANGES']
            if why:
                back.append(f"round {n}: {', '.join(why)}")
        when = str(j.get('ended') or j.get('updated') or '')[:10]
        outcome = {'merged': 'merged', 'dropped': 'dropped'}.get(j['stage'], f"on the line ({j['stage']})")
        rows.append(f"- **{j['id']}** · {when} · {outcome} · {j.get('title') or ''}\n"
                    f"  {F.one_line(j.get('note') or '')[:400] or '—'}"
                    + (f"\n  sent back: {'; '.join(back)} (why: round-<n>/review-*.md, checks.md)" if back else '')
                    + (f"\n  labels: {'; '.join(dict.fromkeys(learnt[j['id']]))} (factory/lessons/)" if learnt.get(j['id']) else '')
                    + f"\n  files: factory/jobs/{j['id']}/ (request.md, intake.md, spec.md, build.md, decision.md)")
    return ('# What the factory has done\n\nNewest first, made by the board\'s server from board.json and the jobs\' folders. '
            'A job\'s line under it is how it ended (for a merged job, what it changed); `labels` name what went wrong in it, '
            'as the factory\'s lessons record it (factory/lessons/). Older work, before the factory, is in `git log` and the project\'s own notes.\n\n' + ('\n'.join(rows) or '- nothing yet') + '\n')


def seed(id: str, again: bool) -> str:
    """What a new session of Quinn's starts with: a little, and where the rest is. Never everything: a session is new
    every few turns (one kept for everything grows too long), and reads what is pertinent from the files, like code."""
    i, at = info(id), TALKS / id
    try:
        log = factory_log()
        write(LOG, log)
    except Exception as e:                                        # the log is a help, never a reason for no answer
        log = ''
        print(f'{F.now()}  talk: no factory log ({e})', flush=True)
    newest = '\n'.join(re.findall(r'^- \*\*.*(?:\n  .*)*', log, re.M)[:LOG_SHOWN])
    out = [f"[From the factory, not the person] This is talk {id[:3]}, \"{i.get('title') or 'a new talk'}\", started "
           f"{str(i.get('started') or '')[:10]}. Its folder is {at}/ (talk.md, notes.md). Today is {time.strftime('%A %Y-%m-%d')}. "
           "This is a new session of yours: you are given only a little below. Everything else is on disk: read what is "
           "pertinent to what the person is talking about, the way you'd read code (Grep first, then Read the part).",
           f"What you remember across talks ({MEMORY}):\n\n<remembered>\n{memory().strip()}\n</remembered>",
           f"What the factory did most recently ({LOG}; all of it there, older work in git log):\n\n"
           f"<factory-log>\n{newest or '- nothing yet'}\n</factory-log>"]
    if again:
        conv = read(at / 'talk.md')
        last = list(TURN.finditer(conv))
        if last and last[-1][1] == 'You':                        # what the person just said comes after, as always
            conv = conv[:last[-1].start()]
        cut = conv[-SEED_TAIL:]
        out.append("This talk had an earlier session of yours (ended because it grew long, or could not be picked up). Its notes "
                   f"as they are:\n\n<notes-so-far>\n{read(at / 'notes.md').strip()}\n</notes-so-far>\n\n"
                   + ("The end of the conversation so far" if len(cut) < len(conv) else "The conversation so far")
                   + f" (all of it is in {at / 'talk.md'}):\n\n<conversation>\n{cut.strip()}\n</conversation>")
    return '\n\n'.join(out)


def prompt(id: str, text: str, fresh: bool, again: bool) -> str:
    i = info(id)
    head = f"[Talk {id[:3]} · {stamp()}]"
    note = i.get('pending') or ''
    parts = ([seed(id, again)] if fresh else []) + [head] + ([f'[From the factory, not the person] {note}'] if note else [])
    if text == LIST_ASK:
        parts.append(LIST_ASK)
    else:
        parts.append('The person says:\n\n' + text)
    return '\n\n'.join(parts)


def argv(sid: str, resume: bool, title: str) -> list[str]:
    c = config()
    a = [claude() or 'claude', '-p', '--output-format', 'json', '--model', c['model'], '--effort', c['effort'],
         '--tools', ','.join(TOOLS), '--disallowedTools', *NOT, *[f'{t}({p})' for p in SECRET for t in TOOLS],
         '--permission-mode', 'dontAsk', '--strict-mcp-config', '--disable-slash-commands',
         '--system-prompt', system_prompt()]
    return a + (['--resume', sid] if resume else ['--session-id', sid, '--name', f'Talk {title}'[:80]])


def begin(id: str, text: str, what: str = 'say', again: bool = False):
    """Start a turn: Quinn's run, as a process of its own; its output goes to turns/. Never two at once."""
    at = TALKS / id
    s = jread(at / 'session.json', {}) or {}
    long = (s.get('turns') or 0) >= SESSION_TURNS or (s.get('read') or 0) >= SESSION_READ
    resume = bool(s.get('id')) and not again and not long
    again = again or (long and bool(messages(id)))                # a new session for a talk with a past: seeded with it
    sid = s['id'] if resume else str(__import__('uuid').uuid4())
    n = len(list((at / 'turns').glob('*.json'))) + 1 if (at / 'turns').exists() else 1
    (at / 'turns').mkdir(exist_ok=True)
    name = f'{n:03d}-{time.strftime("%Y%m%d-%H%M%S")}'
    write(at / 'turns' / f'{name}.in', prompt(id, text, not resume, again and bool(messages(id))))
    with open(at / 'turns' / f'{name}.in') as stdin, open(at / 'turns' / f'{name}.json', 'w') as out, open(at / 'turns' / f'{name}.err', 'w') as err:
        p = subprocess.Popen(argv(sid, resume, f"{id[:3]} · {info(id).get('title') or ''}"), cwd=F.MAIN, stdin=stdin, stdout=out, stderr=err,
                             start_new_session=True)
    ours[id] = p
    write(at / 'turn.json', json.dumps({'pid': p.pid, 'since': iso(), 't': time.time(), 'what': what, 'text': text, 'name': name,
                                        'session': sid, 'resume': resume, 'again': again}) + '\n')
    threading.Thread(target=watch, args=(id, p.pid), daemon=True).start()


def alive(pid: int) -> bool:
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)                 # ours (also after the server started again in place)
        return done == 0
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def watch(id: str, pid: int):
    """Wait for a turn's run (ours, or one found when this server started); stop it at TIMEOUT; then finish the turn."""
    p = ours.get(id)
    while True:
        t = busy(id)
        if not t or t.get('pid') != pid:
            return
        if p is not None and p.pid == pid:
            try:
                p.wait(timeout=5)
                break
            except subprocess.TimeoutExpired:
                pass
        elif not alive(pid):
            break
        else:
            time.sleep(2)
        if time.time() - float(t.get('t') or 0) > TIMEOUT:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(pid, sig)
                except (ProcessLookupError, PermissionError):
                    break
                time.sleep(2)
            keep_info(id, error='Quinn took longer than ten minutes, so that answer was stopped. Say it again, or a shorter question.')
            finish(id, timed_out=True)
            return
    finish(id)


def blocks(reply: str) -> tuple[str, dict]:
    """The reply as the person reads it, and the blocks it ends with (the last of each kind)."""
    got = {}
    for k in ('notes', 'memory', 'lines', 'title'):
        found = re.findall(rf'<{k}>\s*(.*?)\s*</{k}>', reply, flags=re.S)
        if found:
            got[k] = found[-1]
        reply = re.sub(rf'<{k}>.*?</{k}>', '', reply, flags=re.S)
        reply = re.sub(rf'<{k}>.*\Z', '', reply, flags=re.S)         # one never closed: nothing of it is shown
    reply = re.sub(r'```\s*```', '', reply)                          # a fence left empty where a block was
    return reply.strip(), got


def proposals(raw: str) -> list[dict]:
    try:
        v = json.loads(re.sub(r'^```(?:json)?|```$', '', raw.strip()).strip())
    except ValueError:
        return []
    clean = lambda xs: [F.one_line(x)[:600] for x in (xs if isinstance(xs, list) else []) if isinstance(x, str) and x.strip()][:20]
    out = []
    for x in v if isinstance(v, list) else []:
        if isinstance(x, dict) and isinstance(x.get('text'), str) and x['text'].strip():
            out.append({'text': F.one_line(x['text'])[:2000], 'decided': clean(x.get('decided')), 'open': clean(x.get('open')), 'aside': clean(x.get('aside'))})
    return out[:12]


def finish(id: str, timed_out: bool = False):
    """A turn's run has ended: its reply goes into talk.md, its notes into notes.md, its memory into memory.md."""
    at = TALKS / id
    t = busy(id)
    if not t:
        return
    raw, err = read(at / 'turns' / f"{t['name']}.json"), read(at / 'turns' / f"{t['name']}.err")
    try:
        r = json.loads(raw) if raw.strip() else {}
    except ValueError:
        r = {}
    reply = r.get('result') if isinstance(r.get('result'), str) and not r.get('is_error') else None
    if reply is None and not timed_out and t.get('resume'):           # the session couldn't be picked up: a new one, seeded
        print(f'{F.now()}  talk {id[:3]}: its session could not be resumed ({(err or raw).strip()[:160]}): starting a new one', flush=True)
        os.remove(at / 'turn.json')
        return begin(id, t['text'], t.get('what', 'say'), again=True)
    if reply is None:
        why = (err or (r.get('result') if isinstance(r.get('result'), str) else '') or raw).strip()
        print(f'{F.now()}  talk {id[:3]}: no answer ({why[:200]})', flush=True)
        if not timed_out:
            limit = re.search(r"hit your [^\n]{0,40}limit[^\n]{0,60}", why, re.I)
            keep_info(id, error=f'Quinn could not answer: {limit[0]}.' if limit else 'Quinn could not answer that time. Say it again in a moment.')
        os.remove(at / 'turn.json')
        return
    shown, got = blocks(reply[:REPLY_MAX])
    with lock:
        i = info(id)
        title = i.get('title') or ''
        if got.get('title') and i.get('auto_title', True) and not i.get('titled'):      # named by Quinn once, by the person any time
            title = F.one_line(got['title'])[:80] or title
        notes = got.get('notes')
        if notes and len(notes) <= NOTES_MAX and re.search(r'^##\s+Decided', notes, re.M):
            n = sections(notes)
            n['listed'] = listed(id)                                  # the server's, whatever was written there
            write(at / 'notes.md', notes_md(title or n['title'] or id, n))
        elif notes:
            print(f'{F.now()}  talk {id[:3]}: notes not taken ({len(notes)} characters, or no Decided)', flush=True)
        s = jread(at / 'session.json', {}) or {}
        s.update({'id': t['session'], 'model': config()['model'], 'effort': config()['effort'], 'started': s.get('started') if s.get('id') == t['session'] else iso(),
                  'turns': (s.get('turns') or 0) + 1 if s.get('id') == t['session'] else 1, 'cost_usd': round(float(s.get('cost_usd') or 0) + float(r.get('total_cost_usd') or 0), 4),
                  'read': sum(int((r.get('usage') or {}).get(k) or 0) for k in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')),
                  'last': iso()})
        write(at / 'session.json', json.dumps(s, indent=1) + '\n')
        change = {'title': title, 'pending': '', 'error': '', 'titled': bool(i.get('titled') or got.get('title'))}
        if t.get('what') == 'list':
            change['proposal'] = proposals(got.get('lines', '[]'))
        write(at / 'talk.json', json.dumps({**i, **change, 'updated': iso()}, indent=1) + '\n')
    said(id, 'quinn', shown or '(Quinn noted it.)')
    m = got.get('memory')
    if m and len(m) <= MEMORY_MAX:
        keep_memory(m)
    else:
        keep_memory()
    try:
        os.remove(at / 'turn.json')
    except OSError:
        pass
    prune(at / 'turns')


def prune(d: Path, keep: int = 40):
    runs = sorted(d.glob('*.json'))
    for old in runs[:-keep]:
        for ext in ('.json', '.err', '.in'):
            try:
                old.with_suffix(ext).unlink()
            except OSError:
                pass


def adopt():
    """When the server starts: a turn still running is watched again; one whose run ended meanwhile is finished."""
    for id in ids():
        t = busy(id)
        if t:
            threading.Thread(target=watch, args=(id, int(t.get('pid') or 0)), daemon=True).start()


# ── what the page reads ─────────────────────────────────────────────────────────────────────────────────────────
def thinking(t: dict | None) -> dict | None:
    return t and {'since': t.get('since'), 'what': t.get('what', 'say')}


def listing() -> list[dict]:
    out = []
    for id in ids():
        i, n, ms = info(id), sections(read(TALKS / id / 'notes.md')), messages(id)
        last = ms[-1] if ms else None
        out.append({'id': id, 'title': i.get('title') or id, 'state': n['state'], 'updated': i.get('updated') or i.get('started'),
                    'closed': bool(i.get('closed')), 'busy': thinking(busy(id)),
                    'last': last and {'who': last['who'], 'at': last['at'], 'text': F.one_line(re.sub(r'[*_`#>]', '', last['text']))[:140]}})
    return sorted(out, key=lambda x: str(x['updated'] or ''), reverse=True)


def one(id: str) -> dict:
    at, i = folder(id), info(id)
    n = sections(read(at / 'notes.md'))
    n['listed'] = listed(id) or n['listed']
    s = jread(at / 'session.json', {}) or {}
    return {'id': id, 'title': i.get('title') or id, 'closed': bool(i.get('closed')), 'started': i.get('started'), 'updated': i.get('updated'),
            'messages': messages(id)[-200:], 'notes': n, 'busy': thinking(busy(id)), 'proposal': i.get('proposal') or None,
            'error': i.get('error') or '', 'folder': f'factory/talks/{id}/', 'model': s.get('model') or config()['model']}


def summary() -> dict:
    """For the board's state and the floor: who is talking, and when lines last went on the list."""
    talking = []
    for id in ids():
        t = busy(id)
        if t:
            talking.append({'id': id, 'since': t.get('since'), 'what': t.get('what', 'say')})
    put = max((info(id).get('put') or '' for id in ids()), default='')
    recent = sorted(ids(), key=lambda id: str(info(id).get('updated') or ''), reverse=True)[:3]
    return {'busy': talking, 'put': put, 'n': len(ids()), 'ready': bool(claude()),
            'recent': [{'id': id, 'title': info(id).get('title') or id, 'busy': any(x['id'] == id for x in talking)} for id in recent]}


# ── what the person does ────────────────────────────────────────────────────────────────────────────────────────
def new(text: str) -> str:
    text = text.strip()
    if not text:
        raise F.Refused('Say something first')
    words = re.sub(r'[^a-z0-9]+', '-', ' '.join(text.lower().split()[:6])).strip('-')[:40] or 'talk'
    with lock:
        TALKS.mkdir(exist_ok=True)
        taken = [int(m[1]) for m in (re.match(r'(\d{3,6})-', p.name) for p in TALKS.iterdir()) if m]
        id = f'{max(taken or [0]) + 1:03d}-{words}'
        title = F.one_line(text)[:60] + ('…' if len(F.one_line(text)) > 60 else '')
        (TALKS / id).mkdir()
        write(TALKS / id / 'talk.json', json.dumps({'title': title, 'auto_title': True, 'started': iso(), 'updated': iso(), 'closed': False}, indent=1) + '\n')
        write(TALKS / id / 'talk.md', f"# Talk {id[:3]}\n\nWith Quinn, the producer, on the factory's board. Started {stamp()}.\n")
        write(TALKS / id / 'notes.md', notes_md(title, {}))
        write(TALKS / id / 'lines.json', '{}\n')
        if not MEMORY.exists():
            write(MEMORY, MEMORY_HEAD)
    return id


def do(what: str, body: dict, text: str) -> dict:
    """The talk's decisions, from serve.py's api/do (the same checks as every other decision)."""
    if what == 'talk-new':
        if not claude():
            raise F.Refused('No Claude Code was found on this computer for Quinn to answer with.')
        if len(text) > WORDS:
            raise F.Refused(f'That is longer than the {WORDS} characters a message can be')
        id = new(text)
        said(id, 'you', text)
        keep_memory()
        begin(id, text)
        return {'said': 'Quinn is thinking…', 'talk': id}
    id = str(body.get('talk') or '')
    at = folder(id)
    if what == 'talk-rename':
        name = F.one_line(text)[:80]
        if not name:
            raise F.Refused('Give it a name')
        keep_info(id, title=name, auto_title=False)
        n = sections(read(at / 'notes.md'))
        with lock:
            write(at / 'notes.md', re.sub(r'\A# .*$', f'# {name}', read(at / 'notes.md'), count=1, flags=re.M) if n['title'] else notes_md(name, n))
        keep_memory()
        return {'said': 'Renamed.'}
    if what in ('talk-close', 'talk-open'):
        keep_info(id, closed=what == 'talk-close')
        keep_memory()
        return {'said': 'Closed. It stays in the list, and you can open it again.' if what == 'talk-close' else 'Open again.'}
    if what == 'talk-forget':                                     # the proposed lines, not wanted
        keep_info(id, proposal=None)
        return {'said': 'Nothing was put on the list.'}
    if what == 'talk-add':
        return add(id, body.get('lines'))
    if what not in ('talk-say', 'talk-list'):
        raise F.Refused('No such thing to do in a talk')
    if busy(id):
        raise F.Refused('Quinn is still thinking about the last thing you said. Send this once the answer is in.')
    if info(id).get('closed'):
        raise F.Refused('This talk is closed: open it again first')
    if not claude():
        raise F.Refused('No Claude Code was found on this computer for Quinn to answer with.')
    if what == 'talk-say':
        if not text:
            raise F.Refused('Say something first')
        if len(text) > WORDS:
            raise F.Refused(f'That is longer than the {WORDS} characters a message can be')
        said(id, 'you', text)
        keep_info(id, error='')
        begin(id, text)
        return {'said': 'Quinn is thinking…'}
    if not messages(id):
        raise F.Refused('Talk it through first: there is nothing to put on the list yet')
    said(id, 'you', '*(Put it on the list)*')
    keep_info(id, error='', proposal=None)
    begin(id, LIST_ASK, 'list')
    return {'said': 'Quinn is gathering what this talk has settled…'}


def add(id: str, lines) -> dict:
    """The lines the person kept, each onto the To do list with its own context (lines.json), and into the notes."""
    if not isinstance(lines, list) or not lines:
        raise F.Refused('Pick at least one line')
    clean = lambda xs: [F.one_line(x)[:600] for x in (xs if isinstance(xs, list) else []) if isinstance(x, str) and x.strip()][:20]
    added, there = [], []
    at = TALKS / id
    for x in lines[:12]:
        if not isinstance(x, dict):
            continue
        text = F.one_line(str(x.get('text') or ''))[:2000]
        if not text:
            continue
        try:
            F.backlog_add(text)
        except F.Refused:
            there.append(text)
            continue
        with lock:
            kept = jread(at / 'lines.json', {}) or {}
            kept[text] = {'talk': id, 'at': iso(), 'decided': clean(x.get('decided')), 'open': clean(x.get('open')), 'aside': clean(x.get('aside'))}
            write(at / 'lines.json', json.dumps(kept, indent=1, ensure_ascii=False) + '\n')
        added.append(text)
    if not added and not there:
        raise F.Refused('Pick at least one line with some words')
    with lock:
        n = sections(read(at / 'notes.md'))
        n['listed'] = listed(id)
        write(at / 'notes.md', notes_md(info(id).get('title') or id, n))
    note = (f"Since your last reply, the person put {'this' if len(added) == 1 else 'these'} on the To do list: "
            + '; '.join(f'"{t}"' for t in added)) if added else ''
    keep_info(id, proposal=None, **({'pending': ' '.join(x for x in (info(id).get('pending') or '', note) if x), 'put': iso()} if added else {}))
    keep_memory()
    msg = (f"{len(added)} on the list." if added else '') + (f" {len(there)} {'was' if len(there) == 1 else 'were'} on it already." if there else '')
    return {'said': msg.strip()}
