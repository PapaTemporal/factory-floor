"""Quinn, standing in for the person: intake's questions answered as the person would, from their own earlier words
only, and a profile of how they decide kept from what they answer, agree to and overrule.

When intake has questions for the person (a job at `needs-info`), the board's server runs one turn of Quinn's with the
instructions `.claude/agents/<agent_prefix>stand-in.md`: a `claude -p` in the main checkout with read-only tools, as a
talk's turn. Quinn reads what the person has said before, only their own words, and for each question gives an answer
and whether those words settle it. Then the server:

    every question settled by the person's words, none of them theirs alone   → answered for them (`factory.py answer
                                                                                 <id> --quinn`), the job goes on, and
                                                                                 the board asks them to check it
    otherwise                                                                  → the job waits for them as before, with
                                                                                 Quinn's suggestion ready to send as is

What Quinn wrote is the job's `standin.md` (shown with its files). What the person answers, agrees to or overrules is
the evidence it learns from (`factory.py heard`, `standin/evidence.jsonl`), and Quinn keeps a profile of them from
it (`standin/profile.md`), written again whenever there is evidence it hasn't read. config.json `standin` sets the
model, the effort, and whether it is on at first; the board's *Quinn for you* switches it.

    standin/profile.md         how the person decides, only from their own words, each line with where it was said
    standin/evidence.jsonl     a line for every answer of theirs, agreement and overruling (factory.py writes it)
    standin/settings.json      on or off (the board's switch), and how much evidence the profile was written from
    standin/turns/             each run's prompt and output, for when something went wrong (not shown)
    standin/busy/<job>.json    a run under way (a server started again in the middle of one finishes it)

Only Python's standard library.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path

import factory as F
import talk as T

HOME = F.STANDIN
PROFILE = HOME / 'profile.md'
EVIDENCE = HOME / 'evidence.jsonl'
SETTINGS = HOME / 'settings.json'
TURNS = HOME / 'turns'
BUSY = HOME / 'busy'
AGENT = F.MAIN / '.claude' / 'agents' / f'{F.PREFIX}stand-in.md'
TIMEOUT = 10 * 60
AT_ONCE = 2                                                   # turns at a time: each is a short read, never a build
SHOWN = 40                                                    # the newest pieces of evidence given whole; the rest it reads
PROFILE_MAX = 24_000
TEST = False                                                  # serve.py --test: answered on the test board, no session started
lock = threading.Lock()
ours: dict[str, subprocess.Popen] = {}


def jread(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(text)
    os.replace(tmp, path)


def config() -> dict:
    c = F.CONFIG.get('standin') or {}
    return {'on': bool(c.get('on', True)), 'model': str(c.get('model') or 'opus'), 'effort': str(c.get('effort') or 'medium')}


def settings() -> dict:
    return jread(SETTINGS, {}) or {}


def on() -> bool:
    s = settings()
    return bool(s['on']) if 'on' in s else config()['on']


def switch(want: bool):
    with lock:
        write(SETTINGS, json.dumps({**settings(), 'on': bool(want), 'switched': F.now()}, indent=1) + '\n')


def evidence() -> list[dict]:
    out = []
    try:
        for l in EVIDENCE.read_text().splitlines():
            try:
                out.append(json.loads(l))
            except ValueError:
                continue
    except OSError:
        pass
    return out


def row(e: dict) -> str:
    """A piece of evidence as a line Quinn reads."""
    kind = {'answered': 'answered', 'agreed': 'agreed with Quinn', 'overruled': 'overruled Quinn'}.get(e.get('kind'), e.get('kind'))
    qs = ' | '.join(e.get('questions') or [])
    return (f"- {str(e.get('at'))[:10]} · job {str(e.get('job'))[:3]} · {kind}"
            + (f"\n  questions: {qs[:900]}" if qs else '')
            + (f"\n  Quinn had said: {F.one_line(e['quinn'])[:900]}" if e.get('quinn') else '')
            + (f"\n  the person: {F.one_line(e['person'])[:1500]}" if e.get('person') else '')
            + (f"\n  what Quinn hoped to learn: {' | '.join(e['teach'])[:600]}" if e.get('teach') else ''))


# ── which jobs it answers ───────────────────────────────────────────────────────────────────────────────────
def busy(id: str) -> dict | None:
    return jread(BUSY / f'{id}.json')


def due(b: dict) -> list[str]:
    """Jobs whose questions wait for the person and that Quinn hasn't read yet, as intake now has them."""
    tried = settings().get('tried') or {}
    out = []
    for j in b.get('jobs', []):
        if j['stage'] != 'needs-info' or j.get('paused') or busy(j['id']):
            continue
        d = F.folder(j['id'])
        key = F.intake_key(d)
        if tried.get(j['id']) == key or F.stood_in(d).get('for') == key or not F.asked(d):
            continue
        out.append(j['id'])
    return out


def tick():
    """From the server's feed, every few seconds: a turn for a job that waits for answers, as there is room."""
    if not on() or not T.claude():
        return
    running = len(list(BUSY.glob('*.json'))) if BUSY.exists() else 0
    for id in due(F.read())[:max(0, AT_ONCE - running)]:
        try:
            begin(id)
        except Exception as e:                                # an answer from Quinn is a help, never in the way
            print(f'{F.now()}  stand-in {id[:3]}: not started ({e})', flush=True)
            tried(id)


def tried(id: str):
    with lock:
        s = settings()
        s.setdefault('tried', {})[id] = F.intake_key(F.folder(id))
        write(SETTINGS, json.dumps(s, indent=1) + '\n')


# ── a turn ──────────────────────────────────────────────────────────────────────────────────────────────────
def system_prompt() -> str:
    text = F.read_text(AGENT)
    return re.sub(r'\A---\n.*?\n---\n', '', text, flags=re.S).strip() or 'You are Quinn, standing in for the person.'


def prompt(id: str) -> str:
    j = F.job(F.read(), id)
    d = F.folder(id)
    qs = F.asked(d)
    ev = evidence()
    profile = F.read_text(PROFILE).strip()
    stale = not profile or len(ev) > int(settings().get('profile_from') or 0)
    shown = '\n'.join(row(e) for e in ev[-SHOWN:])
    return '\n\n'.join([
        f"[From the factory, not the person] Job {id}, \"{j.get('title') or ''}\", waits for the person: intake has "
        f"{len(qs)} question{'s' if len(qs) != 1 else ''} before it is built. You are standing in for them. Today is "
        f"{time.strftime('%A %Y-%m-%d')}. The job's folder is {d}/ (request.md, intake.md, and answers.md if it was asked before).",
        'The questions, as intake wrote them (read them whole in intake.md, with what it found):\n\n'
        + '\n'.join(f'{n}. {q}' for n, q in enumerate(qs, 1)),
        f"What you know of the person ({PROFILE}):\n\n<profile>\n{profile or '(none yet)'}\n</profile>",
        f"The person's newest answers and checks of yours ({EVIDENCE}, {len(ev)} in all, the newest {min(len(ev), SHOWN)} here, oldest first):\n\n"
        f"<evidence>\n{shown or '- nothing yet'}\n</evidence>",
        ('Your profile ' + ('is missing' if not profile else f"was written from {settings().get('profile_from') or 0} pieces of evidence and there are {len(ev)} now")
         + ': end your reply with a whole new <profile> block, as your instructions say.') if stale else
        'Your profile is up to date: no <profile> block this time unless what you read today changes it.',
    ])


def argv(sid: str) -> list[str]:
    c = config()
    return [T.claude() or 'claude', '-p', '--output-format', 'json', '--model', c['model'], '--effort', c['effort'],
            '--tools', ','.join(T.TOOLS), '--disallowedTools', *T.NOT, *[f'{t}({p})' for p in T.SECRET for t in T.TOOLS],
            '--permission-mode', 'dontAsk', '--strict-mcp-config', '--disable-slash-commands',
            '--system-prompt', system_prompt(), '--session-id', sid, '--name', 'Quinn for you'[:80]]


def begin(id: str):
    TURNS.mkdir(parents=True, exist_ok=True)
    BUSY.mkdir(parents=True, exist_ok=True)
    name = f'{time.strftime("%Y%m%d-%H%M%S")}-{id[:3]}'
    key = F.intake_key(F.folder(id))
    (TURNS / f'{name}.in').write_text(prompt(id))
    with open(TURNS / f'{name}.in') as stdin, open(TURNS / f'{name}.json', 'w') as out, open(TURNS / f'{name}.err', 'w') as err:
        p = subprocess.Popen(argv(str(uuid.uuid4())), cwd=F.MAIN, stdin=stdin, stdout=out, stderr=err, start_new_session=True)
    ours[id] = p
    write(BUSY / f'{id}.json', json.dumps({'pid': p.pid, 'since': F.now(), 't': time.time(), 'name': name, 'key': key}) + '\n')
    print(f'{F.now()}  stand-in {id[:3]}: Quinn is reading its questions', flush=True)
    threading.Thread(target=watch, args=(id, p.pid), daemon=True).start()


def watch(id: str, pid: int):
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
        elif not T.alive(pid):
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
            break
    finish(id)


act = None                                                    # serve.py's: answer a job for the person and start its session


def answers(raw: str) -> list[dict]:
    try:
        v = json.loads(re.sub(r'^```(?:json)?|```$', '', raw.strip()).strip())
    except ValueError:
        return []
    out = []
    for x in v if isinstance(v, list) else []:
        if not isinstance(x, dict) or not isinstance(x.get('answer'), str) or not x['answer'].strip():
            continue
        out.append({'answer': F.one_line(x['answer'])[:2000], 'covered': x.get('covered') is True, 'yours': x.get('yours') is True,
                    'because': F.one_line(x.get('because') or '')[:1200], 'teach': F.one_line(x.get('teach') or '')[:400]})
    return out[:12]


def finish(id: str):
    """Quinn's run has ended: its answers become the job's standin.md, and the job is answered or waits with them."""
    t = busy(id)
    if not t:
        return
    raw, err = F.read_text(TURNS / f"{t['name']}.json"), F.read_text(TURNS / f"{t['name']}.err")
    try:
        r = json.loads(raw) if raw.strip() else {}
    except ValueError:
        r = {}
    reply = r.get('result') if isinstance(r.get('result'), str) and not r.get('is_error') else None
    try:
        if reply is None:
            print(f'{F.now()}  stand-in {id[:3]}: no answer ({(err or raw).strip()[:200]})', flush=True)
            return
        got = {k: (re.findall(rf'<{k}>\s*(.*?)\s*</{k}>', reply, re.S) or [None])[-1] for k in ('answers', 'profile')}
        if got['profile'] and len(got['profile']) <= PROFILE_MAX and re.search(r'^## ', got['profile'], re.M):
            with lock:
                write(PROFILE, got['profile'].strip() + '\n')
                write(SETTINGS, json.dumps({**settings(), 'profile_from': len(evidence()), 'profile_at': F.now()}, indent=1) + '\n')
        d = F.folder(id)
        j = F.job(F.read(), id)
        if j['stage'] != 'needs-info' or F.intake_key(d) != t['key']:
            print(f'{F.now()}  stand-in {id[:3]}: answered meanwhile, Quinn\'s answer set aside', flush=True)
            return
        qs, given = F.asked(d), answers(got['answers'] or '')
        settled = bool(qs) and len(given) >= len(qs) and all(a['covered'] and not a['yours'] for a in given)
        kind = 'ANSWERED' if settled and on() else 'SUGGESTED' if given else 'CANNOT'
        write(d / 'standin.md', page(kind, t['key'], qs, given))
        log(id, kind, r)
        if kind == 'ANSWERED' and act:
            words = ("(Quinn answered for you, from your own words. If one is wrong, overrule it on the board: what you say "
                     "stands over this.)\n\n" + '\n'.join(f"{n}. {a['answer']}" for n, a in enumerate(given, 1)))
            act(id, words)
    except Exception as e:
        print(f'{F.now()}  stand-in {id[:3]}: {e}', flush=True)
    finally:
        tried(id)
        try:
            os.remove(BUSY / f'{id}.json')
        except OSError:
            pass
        prune()


def page(kind: str, key: str, qs: list[str], given: list[dict]) -> str:
    """The job's standin.md: the lines the board reads, a summary, the answer, why, and what an answer of theirs teaches."""
    open_ = [n for n, a in enumerate(given, 1) if not a['covered'] or a['yours']]
    if kind == 'ANSWERED':
        head = f"Quinn answered {'both' if len(qs) == 2 else 'the' if len(qs) == 1 else f'all {len(qs)}'} of intake's questions for you, from your own words. Check them on the board: That's right, or your own answer instead."
    elif kind == 'SUGGESTED':
        mine = [n for n in open_ if given[n - 1]['yours']]
        head = ('Quinn suggests an answer, but it waits for you: '
                + (f"question {', '.join(map(str, mine))} is yours to decide" if mine else
                   f"nothing you've said settles question {', '.join(map(str, open_))}" if open_ else 'Quinn answering for you is switched off')
                + '. Send it as it is, change it, or answer in your own words.')
    else:
        head = 'Quinn could not answer these: they wait for you.'
    why = '\n'.join(f"{n}. {'Yours to decide: ' if a['yours'] else '' if a['covered'] else 'A guess: '}{a['because'] or '—'}"
                    for n, a in enumerate(given, 1))
    teach = '\n'.join(f"- {a['teach']}" for a in given if a['teach'] and (not a['covered'] or a['yours']))
    return (f"STANDIN: {kind}\nFOR: {key}\n\n## Summary\n- {head}\n\n"
            + (f"## Answer\n" + '\n'.join(f"{n}. {a['answer']}" for n, a in enumerate(given, 1)) + '\n\n' if given else '')
            + (f"## Why\n{why}\n\n" if given else '')
            + (f"## What your answer teaches Quinn\n{teach}\n" if teach else ''))


def log(id: str, kind: str, r: dict):
    HOME.mkdir(parents=True, exist_ok=True)
    with (HOME / 'log.jsonl').open('a') as f:
        f.write(json.dumps({'at': F.now(), 'job': id, 'kind': kind, 'cost_usd': round(float(r.get('total_cost_usd') or 0), 4),
                            'model': config()['model']}) + '\n')
    print(f'{F.now()}  stand-in {id[:3]}: {kind.lower()}', flush=True)


def prune(keep: int = 60):
    for old in sorted(TURNS.glob('*.json'))[:-keep]:
        for ext in ('.json', '.err', '.in'):
            try:
                old.with_suffix(ext).unlink()
            except OSError:
                pass


def adopt():
    """When the server starts: a run still going is watched again; one that ended meanwhile is finished."""
    for f in BUSY.glob('*.json') if BUSY.exists() else []:
        t = jread(f, {}) or {}
        if t.get('pid') and T.alive(int(t['pid'])):
            threading.Thread(target=watch, args=(f.stem, int(t['pid'])), daemon=True).start()
        else:
            threading.Thread(target=finish, args=(f.stem,), daemon=True).start()


# ── what the board shows ────────────────────────────────────────────────────────────────────────────────────
def to_check(b: dict) -> list[dict]:
    return [{'job': j['id'], 'at': j['quinn']['at'], 'stage': j['stage']} for j in b.get('jobs', [])
            if (j.get('quinn') or {}).get('at') and not j['quinn'].get('checked') and j['stage'] != 'dropped']


def brief(b: dict | None = None) -> dict:
    b = b if b is not None else F.read()
    return {'on': on(), 'busy': sorted(f.stem for f in BUSY.glob('*.json')) if BUSY.exists() else [], 'check': to_check(b)}


def full() -> dict:
    b = F.read()
    out = brief(b)
    titles = {j['id']: j.get('title') or '' for j in b.get('jobs', [])}
    out['answered'] = [{**c, 'title': titles.get(c['job'], ''), 'answer': F.last_quinn(F.folder(c['job'])),
                        'why': (re.search(r'^## Why\s*\n(.*?)(?=^## |\Z)', F.read_text(F.folder(c['job']) / 'standin.md'), re.M | re.S) or [None, ''])[1].strip(),
                        'overrulable': c['stage'] in F.OVERRULABLE} for c in out['check']]
    ev = evidence()
    out['evidence'] = {'count': len(ev), 'recent': [{k: e.get(k) for k in ('at', 'job', 'kind', 'person', 'quinn')} for e in ev[-12:]][::-1]}
    out['profile'] = F.read_text(PROFILE).strip()
    out['profile_at'] = settings().get('profile_at')
    out['spent'] = round(sum(float(x.get('cost_usd') or 0) for x in (jread_lines(HOME / 'log.jsonl'))), 2)
    return out


def jread_lines(path: Path) -> list[dict]:
    out = []
    for l in F.read_text(path).splitlines():
        try:
            out.append(json.loads(l))
        except ValueError:
            pass
    return out
