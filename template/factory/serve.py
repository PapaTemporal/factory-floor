#!/usr/bin/env python3
"""The factory's board, served, and where a person's decision can be made on the page.

    python3 factory/serve.py [--open]     →  http://127.0.0.1:8765/dashboard.html, on this computer only
                                             (config.json's `port`, or --port; every project has a board of its own)
    python3 factory/serve.py --share      on the local network too, with the board's code (config.json's `share`: true)
    python3 factory/serve.py --local      this computer only, whatever config.json says
    python3 factory/serve.py --test --port 8790   a board of its own to try things on: this copy's factory/ folder
                                          (not the main checkout's board, list or jobs), this computer only, and it
                                          starts no sessions, tests no model and never starts again as newer code
                                          (a message sent in Talk still asks Claude)
    factory/board.command                 the same, double-clicked: starts it and opens the page

It serves this folder as `python3 -m http.server` did, and adds what a page can't do by itself:

    GET  /api/state      what is being worked on from here, and the key a decision has to carry
    GET  /api/doing?job= who is at work on a job right now and the last things it did (factory.py `doing`)
    POST /api/signin     {code}: another device signs in with the board's code or the passcode set · /api/signout
    POST /api/do         {do, job, text}: approve · rework · answer · retry · drop · release · pickup · new · rebuild · new-code · passcode,
                         and the To do list: todo-add · todo-edit · todo-remove · todo-run · todo-run-all · todo-hold,
                         and Talk (talk.py): talk-new · talk-say · talk-list · talk-add · talk-forget · talk-rename · talk-close · talk-open,
                         and Lessons: lesson-dismiss · lesson-keep · lesson-restore · lesson-use {role, label} · report {job, role, label, text}
    GET  /api/talks      the talks with Quinn, the producer, newest first · /api/talk?id= one of them, whole
    GET  /api/lessons    what the factory learnt: each station's lessons, the hints given (factory.py `relearn`)

A decision is made the way `/factory approve …` makes it: by factory.py, still the only writer of board.json.
What comes next takes a session (agents to spawn), so the server starts one with nobody at it, the command in
config.json's `runner` (`claude -p "/factory --unattended resume <job>"`): one per job, what it says kept in
runs/. Stop this server and the sessions it started carry on.

The To do list is backlog.md. A line told to run starts as soon as this computer has room for one more job
(machine.json): the server looks every few seconds, ticks the first such line and starts a session on it. No
session is needed to keep the list or to hand it out.

Until it is shared (`share`, off by default) it listens on this computer's own address and nothing else. Shared,
whoever is at this computer uses it as it is, and another device on the local network signs in with the board's
code, shown on the board here (*Other devices*), and stays signed in for twelve hours. A note typed on the board
becomes an instruction to an agent that can run commands on this computer, and the job files include security
reviews, so a device that hasn't signed in gets the sign-in page and nothing else: no board.json, no job, no run.
Another device gets no answer at all, not even a refusal, unless this computer is on a network the person said is
theirs (or the device is paired: pairing.py). The server answers only what is addressed to it by one of this
computer's own names (so a page from somewhere else can't be pointed at it) and takes a decision only from its own
page, with the key it handed that page. Wrong codes are counted and soon refused; a new code (made here only) signs
every other device out. Instead of the board's code a passcode of the person's own can be set here, so nobody has to
come to this computer to read a new code: kept only as a salted hash, it signs devices in from then on, and setting
or changing it signs every other device out as a new code does. It is plain http: the code crosses the local network
unhidden, so it is for a network you trust; a paired device's connection is encrypted.

Only Python's standard library.
"""
from __future__ import annotations

import argparse
import calendar
import datetime
import functools
import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import re
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

TEST = '--test' in sys.argv[1:]                               # a board of its own, to try things on (main() says what it leaves out)
if TEST:
    os.environ['FACTORY_HOME'] = str(Path(__file__).resolve().parent)
sys.path.insert(0, str(Path(__file__).resolve().parent))
if os.name != 'posix':
    sys.exit('The factory runs on macOS and Linux. On Windows, use it inside WSL.')
import factory as F                                           # noqa: E402  (HOME, MAIN, CONFIG, read, now, Refused)
import pairing as P                                           # noqa: E402  (paired devices: the encrypted port, any network)
import talk as T                                              # noqa: E402  (Talk: the conversation with Quinn, the producer)
import standin as S                                           # noqa: E402  (Quinn standing in for the person: intake's questions)

RUNS = F.HOME / 'runs'
KEY = secrets.token_urlsafe(24)                              # new each start: a page loaded before has to load again
RUNNER = [] if TEST else list(F.CONFIG['runner'])             # --test: no session is ever started
JOB = re.compile(r'\d{3,6}-[a-z0-9-]{1,40}\Z')
WORDS = 20_000                                               # the longest note or request taken
one_line = lambda text: ' '.join(str(text).split())
ours: dict[int, subprocess.Popen] = {}                       # what this server started, to know when it ends
one = threading.Lock()                                       # one decision at a time
kept = threading.Lock()                                      # one writer of a run's record at a time


# ── who may: this computer, and a device that signed in with the board's code ───────────────────────────────
SHARE = F.HOME / '.board-share.json'                         # the code, and what signs a session: never served, not in git
HOURS = 12                                                   # how long a device that signed in stays signed in
PORT = F.CONFIG['port']                                      # this board's: --port, else config.json's
LETTERS = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'                  # no 0/O or 1/I: the code is read from one screen and typed on another
LOCAL = False                                                # this computer only (unless it is shared)
SECURE = 0                                                   # the encrypted port a paired device opens on any network (--port + 1)
fails: dict[str, list[float]] = {}                           # wrong codes, by the address they came from
shared, tried = threading.Lock(), threading.Lock()
_share: dict = {}
_net: dict = {'at': 0.0, 'ips': [], 'names': set(), 'name': '', 'on': None}
NETS = F.HOME / '.board-networks.json'                       # the networks the person trusts: never served, not in git
trusting = threading.Lock()
session_cookie = lambda: f'factory_board_{PORT}'              # cookies are a host's, not a port's: each project's board has its own
device_cookie = lambda: f'factory_device_{PORT}'             # which pairing a device has, so its page knows (not a key: that is in its profile)
plain = lambda code: re.sub(r'[^A-Z0-9]', '', str(code).upper())


def share(new: bool = False, own: str | None = None) -> dict:
    """The board's code and the secret its sessions are signed with. A new code changes both, so every device
    that signed in with the old one is signed out. `own`: a passcode the person chose, kept only as a salted
    hash; while there is one, it is what signs a device in and the board's code isn't shown or taken."""
    global _share
    with shared:
        if _share and not new:
            return _share
        if not new:
            try:
                s = json.loads(SHARE.read_text())
                if isinstance(s, dict) and s.get('code') and s.get('secret'):
                    _share = s
                    return s
            except (OSError, ValueError):
                pass
        raw = ''.join(secrets.choice(LETTERS) for _ in range(8))
        s = {'code': f'{raw[:4]}-{raw[4:]}', 'secret': secrets.token_urlsafe(32)}
        if own:
            salt = secrets.token_hex(16)
            s['own'] = {'salt': salt, 'rounds': ROUNDS, 'hash': hashed(own, salt, ROUNDS)}
        tmp = SHARE.with_name(SHARE.name + '.tmp')
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as f:
            json.dump(s, f)
        os.replace(tmp, SHARE)
        _share = s
        return s


def network() -> dict:
    """This computer on the local network: its addresses, every name it answers to there, the name to show, and
    which network it is on (`on`, `where`). Looked up again every few seconds: a laptop moves, and a network it
    trusted must not stay trusted on the next one."""
    global _net
    if time.time() - _net['at'] < 8:
        return _net
    found: list[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(('10.255.255.255', 1))                 # no packet is sent: this only picks the interface
            found.append(s.getsockname()[0])
        finally:
            s.close()
    except OSError:
        pass
    try:
        found += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    ips: list[str] = []
    for ip in found:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if a.is_private and not a.is_loopback and not a.is_link_local and ip not in ips:
            ips.append(ip)
    host = socket.gethostname()
    names, name = {host.lower(), *ips}, ''
    if sys.platform == 'darwin':
        try:                                                 # the name other devices find a Mac by
            mac = subprocess.run(['scutil', '--get', 'LocalHostName'], capture_output=True, text=True, timeout=5).stdout.strip()
            if mac:
                name = f'{mac}.local'
        except (OSError, subprocess.SubprocessError):
            pass
    name = name or (host if host.lower().endswith('.local') else '')
    if name:
        names.add(name.lower())
    _net = {'at': time.time(), 'ips': ips, 'names': names, 'name': name, 'on': where()}
    return _net


def where() -> dict | None:
    """The network this computer's traffic goes out by: the interface, its neighbourhood (`net`, whose devices may
    reach the board when it is trusted), and what names it (`id`): the router's address with its hardware address.
    A Wi-Fi's name can be given by anyone, and macOS hides it from scripts. None when it can't be told (no router,
    or one that doesn't answer for its hardware address): then the board is on this computer only."""
    run = lambda *a: subprocess.run(a, capture_output=True, text=True, timeout=5).stdout
    ether = r'([0-9a-f]{1,2}(?::[0-9a-f]{1,2}){5})'
    try:
        if sys.platform == 'darwin':
            r = run('route', '-n', 'get', 'default')
            gw, iface = re.search(r'gateway:\s*(\S+)', r), re.search(r'interface:\s*(\S+)', r)
            if not gw or not iface:
                return None
            gw, iface = ipaddress.IPv4Address(gw[1]), iface[1]
            m = re.search(r'inet (\d+\.\d+\.\d+\.\d+) netmask 0x([0-9a-f]{8})', run('ifconfig', iface))
            hw = re.search(rf' at {ether} ', run('arp', '-n', str(gw)))
            bits = bin(int(m[2], 16)).count('1') if m else 0
        else:                                                # Linux: iproute2
            r = re.search(r'^default via (\S+) dev (\S+)', run('ip', '-4', 'route', 'show', 'default'), re.M)
            if not r:
                return None
            gw, iface = ipaddress.IPv4Address(r[1]), r[2]
            m = re.search(r'inet (\d+\.\d+\.\d+\.\d+)/(\d+)', run('ip', '-4', '-o', 'addr', 'show', 'dev', iface))
            hw = re.search(rf'^{re.escape(str(gw))}\s.*lladdr {ether}\b', run('ip', '-4', 'neigh', 'show', str(gw), 'dev', iface), re.M | re.I)
            bits = int(m[2]) if m else 0
        if not m or not hw:
            return None
        net = ipaddress.IPv4Network((m[1], bits), strict=False)
        if gw not in net or not net.is_private:
            return None
        mac = ':'.join(x.zfill(2) for x in hw[1].lower().split(':'))
        if mac in ('00:00:00:00:00:00', 'ff:ff:ff:ff:ff:ff'):
            return None
        return {'id': f'{gw} {mac}', 'net': str(net), 'iface': iface, 'hotspot': gw in ipaddress.IPv4Network('172.20.10.0/28')}
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def nets() -> list[dict]:
    """The networks the person said are theirs, at this computer: [{id, name, at}]."""
    try:
        n = json.loads(NETS.read_text())
        return [x for x in n if isinstance(x, dict) and isinstance(x.get('id'), str) and isinstance(x.get('name'), str)] if isinstance(n, list) else []
    except (OSError, ValueError):
        return []


def keep_nets(n: list[dict]):
    tmp = NETS.with_name(NETS.name + '.tmp')
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as f:
        json.dump(n, f, indent=1)
    os.replace(tmp, NETS)


def trusted() -> dict | None:
    """The network this computer is on, if it is one the person trusts."""
    on = network()['on']
    return next((x for x in nets() if on and x['id'] == on['id']), None) and on


def reaches(client: str) -> bool:
    """Another device may reach the board only from the neighbourhood of a network the person trusts (an office's Wi-Fi
    is partly public). Anywhere else it gets no answer at all."""
    on = trusted()
    try:
        return bool(on) and ipaddress.ip_address(client) in ipaddress.ip_network(on['net'])
    except ValueError:
        return False


ROUNDS = 300_000                                              # a guess at the passcode costs a while, whoever has the file


def hashed(passcode: str, salt: str, rounds: int) -> str:
    return hashlib.pbkdf2_hmac('sha256', passcode.encode(), bytes.fromhex(salt), rounds).hex()


def passcode_ok(passcode: str) -> str | None:
    """What's wrong with a passcode someone wants to set, in plain words; None when it will do."""
    if len(passcode) < 6:
        return 'A passcode needs at least 6 characters.'
    if len(passcode) > 64:
        return 'A passcode can have at most 64 characters.'
    if not passcode.isprintable():
        return 'A passcode can only have letters, numbers, spaces and signs.'
    return None


def right(typed: str) -> bool:
    """What was typed on the sign-in page: the person's own passcode when there is one, else the board's code."""
    s = share()
    own = s.get('own')
    if isinstance(own, dict):
        typed = typed.strip()
        try:
            return bool(typed) and hmac.compare_digest(hashed(typed, own['salt'], int(own['rounds'])), own['hash'])
        except (KeyError, ValueError, TypeError):
            return False
    typed = plain(typed)
    return bool(typed) and hmac.compare_digest(typed.encode(), plain(s['code']).encode())


def ticket(until: int) -> str:
    return f"{until}.{hmac.new(share()['secret'].encode(), str(until).encode(), hashlib.sha256).hexdigest()}"


def cookie(header: str | None, name: str) -> str:
    for part in (header or '').split(';'):
        k, _, v = part.strip().partition('=')
        if k == name:
            return v
    return ''


def signed(cookie: str | None) -> bool:
    for part in (cookie or '').split(';'):
        k, _, v = part.strip().partition('=')
        if k == session_cookie():
            until = v.partition('.')[0]
            return until.isdigit() and int(until) > time.time() and hmac.compare_digest(v, ticket(int(until)))
    return False


def limited(client: str) -> bool:
    """Eight wrong codes from one address in ten minutes, or forty from anywhere: no more tries for now."""
    now = time.time()
    with tried:
        for k in list(fails):
            fails[k] = [t for t in fails[k] if now - t < 600]
            if not fails[k]:
                del fails[k]
        return len(fails.get(client, [])) >= 8 or sum(len(v) for v in fails.values()) >= 40


# ── what was started from here ───────────────────────────────────────────────────────────────────────────────
def working(run: dict) -> bool:
    if run.get('ended'):
        return False
    p = ours.get(run.get('pid'))
    if p is not None:
        return p.poll() is None
    try:                                                      # started by a server that has since stopped
        os.kill(int(run['pid']), 0)
    except (ProcessLookupError, KeyError, TypeError, ValueError):
        return False
    except OSError:
        pass
    return same_process(run)


def same_process(run: dict) -> bool:
    """Whether the process with a run's number is the run's own. After the computer has been off numbers are given out
    again, and a run whose number is now something else's would look at work for ever, its job never picked up. The
    run's own process began when its record was written; another's began later. `ps -o lstart=` says when, the same way
    on macOS and Linux in the C locale."""
    try:
        began = subprocess.run(['ps', '-o', 'lstart=', '-p', str(int(run['pid']))], capture_output=True, text=True, timeout=5,
                               env={'LC_ALL': 'C', 'PATH': '/bin:/usr/bin'}).stdout.strip()
        at = time.mktime(time.strptime(' '.join(began.split()), '%a %b %d %H:%M:%S %Y'))
        return at <= calendar.timegm(time.strptime(str(run['started'])[:19], '%Y-%m-%dT%H:%M:%S')) + 60
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, OverflowError):
        return True                                           # it can't be told: taken as its own


def back(words: str):
    """A request whose session ended before it was a job goes back on the list: it isn't lost."""
    try:
        F.backlog_add(words)
        print(f'{F.now()}  back on the list, its session ended before it was a job: {words[:80]}', flush=True)
    except F.Refused:                                         # it is there already
        pass
    except Exception as e:
        print(f'{F.now()}  a request was lost ({e}): {words}', flush=True)


def runs() -> list[dict]:
    with kept:
        return _runs()


def _runs() -> list[dict]:
    out, found = [], []
    for f in sorted(RUNS.glob('*.json'))[-60:]:
        try:
            found.append((f, json.loads(f.read_text())))
        except (OSError, ValueError):
            continue
    theirs = {run.get('job') for _, run in found}
    for f, run in found:
        if run.get('job') == 'new':                           # a request started here: which job did it become?
            mine = sorted((j['started'], j['id']) for j in F.read()['jobs'] if j.get('started', '') >= run['started'] and j['id'] not in theirs)
            if mine:
                run['job'] = mine[0][1]
                theirs.add(run['job'])
                f.write_text(json.dumps(run))
        if not working(run) and not run.get('ended'):         # it ended while no server was watching
            run['ended'] = F.now()
            f.write_text(json.dumps(run))
            if run.get('job') == 'new' and run.get('request'):
                back(run['request'])
        out.append({**{k: run.get(k) for k in ('job', 'what', 'started', 'ended', 'code', 'log', 'words', 'left')}, 'working': working(run)})
    return out


def asleep() -> list[str]:
    """The jobs on the line that nobody is working on: the floor shows whoever has one nodded off at the desk. A
    builder an hour into a build is at work, so a stage that hasn't changed is not enough: its agents have done
    nothing for ten minutes, none is waiting for a command to come back (a build, a whole test run) and none is
    thinking (asked, its answer not written yet: twenty minutes and more on a hard job). When the
    session the board started for a job has ended (the usage limit, the computer going to sleep), a command that never
    came back doesn't count."""
    out, rs, now = [], runs(), time.time()
    old = lambda iso: now - calendar.timegm(time.strptime(str(iso)[:19], '%Y-%m-%dT%H:%M:%S')) if iso else 1e9
    for j in F.read().get('jobs', []):
        try:
            if j.get('stage') not in ('intake', 'spec', 'build', 'review', 'approve') or j.get('paused') or old(j.get('updated')) < 600:
                continue
            mine = [r for r in rs if r.get('job') == j['id']]
            gone = bool(mine) and not any(r['working'] for r in mine)
            at_work = [a for a in F.doing(j['id']) if not a['done']]
            if not at_work and not gone and mine:
                continue                                      # its session is alive and between agents
            if all(old(a['last']) > 600 for a in at_work) and (gone or not any(a.get('out') or a.get('thinking') for a in at_work)):
                out.append(j['id'])
        except (ValueError, KeyError, TypeError):
            continue
    return out


def busy(key: str) -> bool:
    return any(r['working'] and r['job'] == key for r in runs())


def start(key: str, what: str, argv: list[str], words: str = '', env: dict | None = None) -> dict:
    """Start a command with nobody at it, as a process of its own: it goes on if this server stops, and a
    server started again finds it by its record. Its output goes to runs/<name>.log; runs/<name>.json says how it is."""
    RUNS.mkdir(exist_ok=True)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{what}-{key}"
    log = open(RUNS / f'{name}.log', 'w')
    log.write(f"{F.now()}  {what} {key}\n\n")
    log.flush()
    p = subprocess.Popen(argv, cwd=F.MAIN, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                         env={**os.environ, **{k: str(v) for k, v in (env or {}).items()}})
    run = {'job': key, 'what': what, 'pid': p.pid, 'started': F.now(), 'log': f'runs/{name}.log', 'words': one_line(words)[:160],
           'request': words if what == 'new' else ''}
    record = RUNS / f'{name}.json'
    with kept:
        record.write_text(json.dumps(run))
    ours[p.pid] = p

    def ended():
        code = p.wait()
        log.close()
        runs()                                                # a request started here learns which job it became
        with kept:
            try:
                last = json.loads(record.read_text())
            except (OSError, ValueError):
                last = run
            record.write_text(json.dumps({**last, 'ended': F.now(), 'code': code}))
        if what == 'new' and last.get('job') == 'new' and words:
            back(words)
    threading.Thread(target=ended, daemon=True).start()
    return run


def session(key: str, what: str, command: str, words: str = '') -> bool:
    """A Claude Code session with nobody at it, on a /factory command. False when this computer has no runner."""
    claude = shutil.which(RUNNER[0]) if RUNNER else None
    if not claude:
        return False
    # config.json `runner_env`: a session with nobody at it otherwise stops whatever is still running ten minutes
    # after its last turn, which is a builder at work on anything bigger than a small job
    start(key, what, [claude] + [a.replace('{prompt}', f'/factory --unattended {command}') for a in RUNNER[1:]], words,
          env=F.CONFIG['runner_env'])
    return True


# ── a decision ───────────────────────────────────────────────────────────────────────────────────────────────
def script(*args: str, words: str = '') -> str:
    r = subprocess.run([sys.executable, str(F.HOME / 'factory.py'), *args], input=words, capture_output=True, text=True, cwd=F.MAIN)
    if r.returncode:
        raise F.Refused((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip() else f'factory.py {args[0]} failed')
    return r.stdout


def todo(what: str, text: str, body: dict) -> dict:
    """The To do list: backlog.md, changed only through factory.py, a line named by where and what it was."""
    def named(x) -> tuple[int, str]:
        try:
            return int(x['line']), str(x['was'])
        except (KeyError, TypeError, ValueError):
            raise F.Refused('Which line?')
    if what == 'todo-add':
        F.backlog_add(text)
        return {'said': 'Added.'}
    if what == 'todo-run-all':
        picked = [(x['line'], x['text']) for x in F.backlog_items() if x['state'] == 'todo']
    elif what == 'todo-run':
        picked = [named(x) for x in (body.get('items') if isinstance(body.get('items'), list) else [])][:200]
    else:
        picked = [named(body)]
    if not picked:
        raise F.Refused('Nothing is picked')
    for line, was in picked:
        if what == 'todo-edit':
            F.backlog_set(line, was, text=text)
        elif what == 'todo-remove':
            F.backlog_set(line, was, remove=True)
        elif what == 'todo-hold':
            F.backlog_set(line, was, state='todo')
        elif what in ('todo-run', 'todo-run-all'):
            F.backlog_set(line, was, state='queued')
        else:
            raise F.Refused('No such thing to do with the list')
    if what in ('todo-run', 'todo-run-all'):
        if not (RUNNER and shutil.which(RUNNER[0])):
            return {'said': 'Marked to run, but no Claude Code was found on this computer to start them. In Claude Code: /factory next'}
        return {'said': f"{len(picked)} to run: {'it starts' if len(picked) == 1 else 'they start'} as there is room."}
    return {'said': {'todo-edit': 'Saved.', 'todo-remove': 'Taken off the list.', 'todo-hold': 'Back to waiting.'}[what]}


def room() -> dict:
    return {'running': sum(j['stage'] in F.RUNNING and not j.get('paused') for j in F.read()['jobs']) + sum(r['working'] and r['job'] == 'new' for r in runs()),
            'of': int(F.machine().get('jobs') or 1)}


# ── a session that stopped at the usage limit ───────────────────────────────────────────────────────────────
HIT = re.compile(r"(?:You've|You have) hit your ([^\n]{0,40}?)limit", re.I)
LIMIT = re.compile(r"hit your [^\n]{0,40}limit[^\n]{0,20}resets\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)(?:\s*\(([^)\n]+)\))?", re.I)


def limit_ends(run: dict) -> float | None:
    """When a session's last words were Claude's "You've hit your limit · resets 11:40pm (America/New_York)":
    the moment that limit ends. None for a session that ended any other way; 0 for one that stopped at the limit
    whose end can't be told (then it waits for the person's *Continue*). A line without a plain time (the weekly
    limit's may carry a date) is matched with the plan's figures from the status line (`usage`): the window it
    names, else the first that is full."""
    try:
        if not run.get('ended'):
            return None
        log = F.HOME / run['log']
        with log.open('rb') as f:
            f.seek(max(0, log.stat().st_size - 600))
            tail = f.read().decode('utf-8', 'replace')
        hit = HIT.search(tail)
        if not hit:
            return None
        m = LIMIT.search(tail)
        if not m:
            return window_ends(hit[1]) or 0
        try:
            from zoneinfo import ZoneInfo
            zone = ZoneInfo(m[4].strip()) if m[4] else None
        except Exception:
            zone = None
        ended = datetime.datetime.fromtimestamp(calendar.timegm(time.strptime(run['ended'][:19], '%Y-%m-%dT%H:%M:%S')), datetime.timezone.utc).astimezone(zone)
        at = ended.replace(hour=int(m[1]) % 12 + (12 if m[3].lower() == 'pm' else 0), minute=int(m[2] or 0), second=0, microsecond=0)
        if at <= ended:
            at += datetime.timedelta(days=1)
        return at.timestamp()
    except (OSError, KeyError, ValueError, TypeError):
        return None


def window_ends(named: str = '') -> float | None:
    """When the plan's window that blocks work starts again: the one named ("5-hour", "weekly"), else the first that
    is full, as the status line last saw it (usage.json)."""
    u, now = usage(), time.time()
    if not u:
        return None
    ws = u['windows']
    key = 'five_hour' if '5-hour' in named or 'session' in named.lower() else 'seven_day' if 'week' in named.lower() else ''
    if key in ws and ws[key]['resets'] > now:
        return ws[key]['resets']
    full = [w['resets'] for w in ws.values() if w['used'] >= 99.5 and w['resets'] > now]
    return min(full) if full else None


def capped() -> dict[str, float]:
    """Jobs carried on from a terminal (not the board's sessions) that went quiet while the plan is used up: most
    likely stopped at the limit too. The board can't tell their session to go on, so they wait for *Continue*,
    which starts one of the board's own."""
    end = window_ends()
    if not end:
        return {}
    ours = {r['job'] for r in runs() if r.get('job')}
    return {id: end for id in asleep() if id not in ours}


_told: set = set()


def tell(what: str):
    """A notice on this computer, for when nobody is looking at the board; nothing where it has no way to show one."""
    quoted = lambda t: json.dumps(t, ensure_ascii=False)      # AppleScript's own quoting of " and \\
    try:
        if sys.platform == 'darwin':
            subprocess.run(['osascript', '-e', f'display notification {quoted(one_line(what))} with title {quoted(F.NAME)}'], timeout=10, capture_output=True)
        elif shutil.which('notify-send'):
            subprocess.run(['notify-send', '--', F.NAME, one_line(what)], timeout=10, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        pass


def stuck(id: str) -> tuple[bool, str]:
    """Whether a job on the line is stuck, and why (or what it is doing). Not stuck: an agent at work (a step in the last ten minutes, thinking an answer over, or waiting for a command), the checks running
    under a live session, or the usage limit not over yet (then it goes on by itself)."""
    j = next((x for x in F.read().get('jobs', []) if x['id'] == id), None)
    if not j or j.get('stage') not in F.RUNNING:
        return False, "It isn't on the line: there is nothing to continue."
    now, ts = time.time(), lambda iso: calendar.timegm(time.strptime(str(iso)[:19], '%Y-%m-%dT%H:%M:%S'))
    mins = lambda t: f'{max(1, round((now - t) / 60))} min'
    until = {**capped(), **stopped()}.get(id)
    if until and until > now:
        day = '' if time.strftime('%x', time.localtime(until)) == time.strftime('%x') else time.strftime('%a ', time.localtime(until))
        return False, f"It waits for the usage limit to end, at {day}{time.strftime('%-I:%M %p', time.localtime(until))}, and goes on by itself then."
    for a in (x for x in F.doing(id) if not x['done']):
        if a.get('thinking'):
            return False, f"Not stuck: the {a['agent']} is thinking it over ({mins(ts(a['thinking']))} so far)."
        if a.get('out'):
            return False, f"Not stuck: the {a['agent']} is waiting for a command to finish (its last step {mins(ts(a['last']))} ago)."
        if now - ts(a['last']) < 600:
            return False, f"Not stuck: the {a['agent']} is at work (its last step {mins(ts(a['last']))} ago)."
    alive, quiet = busy(id), now - ts(j.get('updated'))
    if alive and j['stage'] in ('gate', 'merge') and quiet < 45 * 60:
        return False, 'Not stuck: the checks are running (a whole suite can take a while).'
    if alive and quiet < 600:
        return False, 'Not stuck: its session is between steps.'
    if alive:
        return True, f'its session has done nothing for {mins(ts(j.get("updated")))}'
    return True, 'it stopped at the usage limit, which has ended' if until else 'no session is working on it'


def halt(id: str):
    """Stop the board's sessions on a job (each started as a process group of its own: its agents go with it)."""
    for f in sorted(RUNS.glob('*.json'))[-60:]:              # the records themselves: what the page is given leaves out the process
        try:
            r = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if r.get('job') == id and r.get('pid') and working(r):
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(int(r['pid']), sig)
                except (ProcessLookupError, PermissionError, ValueError, TypeError):
                    break
                for _ in range(20):
                    if not working(r):
                        break
                    time.sleep(0.25)
                else:
                    continue
                break
            print(f'{F.now()}  stopped the session on {id} (pid {r["pid"]})', flush=True)


def check_and_continue(id: str) -> tuple[str, bool]:
    """Check and continue: a stuck job is started again from its files (its stuck session stopped first);
    one that isn't is left alone, and the reason says what it is doing."""
    is_stuck, why = stuck(id)
    if not is_stuck:
        return why, False
    halt(id)
    if not session(id, 'pickup', f'resume {id}'):
        return f'Stuck ({why}), but there is no Claude Code on this computer to continue it with.', True
    print(f'{F.now()}  {id} was stuck ({why}): continuing it', flush=True)
    return f'It was stuck: {why}. It is going on again from its files.', True


def stopped() -> dict[str, float]:
    """The jobs on the line whose last session stopped at the usage limit, and when that limit ends. Such a job
    goes on by itself (`feed`), where it used to sit until someone looked."""
    out, last = {}, {}
    for r in runs():
        if r.get('job') and r['job'] != 'new':
            last[r['job']] = r                                # runs() is oldest first: the last one stays
    for j in F.read().get('jobs', []):
        r = last.get(j['id'])
        if j.get('stage') in F.RUNNING and not j.get('paused') and r and not r['working']:
            at = limit_ends(r)
            try:                                              # carried on since from somewhere else (a terminal): not ours to start
                moved = str(j.get('updated') or '') > str(r.get('ended') or '') or any(not a['done'] and a['last'] > r['ended'] for a in F.doing(j['id']))
            except (KeyError, TypeError, ValueError):
                moved = False
            if at and not moved:
                out[j['id']] = at
    return out


# ── a session that stopped its own agent after three hours ─────────────────────────────────────────────────
CUT = re.compile(r"Background tasks still running [^\n]{0,40}after the last turn[^\n]{0,200}stopping them", re.I)
CUTS = 2                                                      # cut off this many times in a row: it waits for the person


def tail(run: dict, n: int = 1500) -> str:
    try:
        log = F.HOME / run['log']
        with log.open('rb') as f:
            f.seek(max(0, log.stat().st_size - n))
            return f.read().decode('utf-8', 'replace')
    except (OSError, KeyError, TypeError):
        return ''


def cut() -> dict[str, int]:
    """The jobs on the line whose last session ended by stopping its own agent, still at work, at config.json's
    `runner_env` ceiling ("Background tasks still running 3h after the last turn … stopping them"), and how many of
    their sessions in a row ended so. Such a job goes on by itself (`feed`), where it used to sit for hours with its
    builder stopped in the middle of the checks. Not a job that moved or had an
    agent at work since (carried on from a terminal)."""
    mine: dict[str, list] = {}
    for r in runs():
        if r.get('job') and r['job'] != 'new':
            mine.setdefault(r['job'], []).append(r)           # runs() is oldest first
    out = {}
    for j in F.read().get('jobs', []):
        rs = mine.get(j['id']) or []
        if j.get('stage') not in F.RUNNING or j.get('paused') or not rs or any(r['working'] for r in rs) or not CUT.search(tail(rs[-1])):
            continue
        last = rs[-1]
        try:
            moved = str(j.get('updated') or '') > str(last.get('ended') or '') or any(not a['done'] and a['last'] > last['ended'] for a in F.doing(j['id']))
        except (KeyError, TypeError, ValueError):
            moved = False
        if moved:
            continue
        n = 0
        for r in reversed(rs):
            if not CUT.search(tail(r)):
                break
            n += 1
        out[j['id']] = n
    return out


# ── a session that ended with its job still on the line ─────────────────────────────────────────────────────
LEFT, LEFT_AFTER = 2, 60                                      # this many times in a row at one step: it waits for the person


def mark(j: dict) -> str:
    """Where a job is on the line: a session that moved it on leaves another mark than the one before."""
    return f"{j.get('stage')} {j.get('round')}"


def left() -> dict[str, int]:
    """The jobs on the line whose last session simply ended, for any reason but the usage limit (`stopped`) and the
    ceiling (`cut`), and how many sessions before it were started again at the same step. Such a job goes on by itself
    (`feed`): a builder that ended its turn to wait for checks it had put in the background left its session with
    nothing it knew of still out, and the session closed under it. Not a job that moved or had an agent at work since
    (carried on from a terminal)."""
    mine: dict[str, list] = {}
    for r in runs():
        if r.get('job') and r['job'] != 'new':
            mine.setdefault(r['job'], []).append(r)           # runs() is oldest first
    out, now = {}, time.time()
    for j in F.read().get('jobs', []):
        rs = mine.get(j['id']) or []
        if j.get('stage') not in F.RUNNING or j.get('paused') or not rs or any(r['working'] for r in rs):
            continue
        last = rs[-1]
        try:
            if now - calendar.timegm(time.strptime(str(last['ended'])[:19], '%Y-%m-%dT%H:%M:%S')) < LEFT_AFTER:
                continue
            if CUT.search(tail(last)) or HIT.search(tail(last, 600)):
                continue
            if str(j.get('updated') or '') > str(last['ended']) or any(not a['done'] and a['last'] > last['ended'] for a in F.doing(j['id'])):
                continue
        except (KeyError, TypeError, ValueError):
            continue
        n = 0
        for r in reversed(rs[:-1]):
            if r.get('left') != mark(j):
                break
            n += 1
        out[j['id']] = n
    return out


def leave_mark(id: str):
    """On the record of a job's last session: where the job was when it was started again."""
    j = next(x for x in F.read()['jobs'] if x['id'] == id)
    with kept:
        for f in sorted(RUNS.glob('*.json'), reverse=True)[:60]:
            try:
                r = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if r.get('job') == id:
                f.write_text(json.dumps({**r, 'left': mark(j)}))
                return


# ── its own code, changed on the base branch ─────────────────────────────────────────────────────────────────
OWN = [Path(__file__).resolve(), Path(F.__file__).resolve(), Path(P.__file__).resolve(), Path(T.__file__).resolve(), Path(S.__file__).resolve(), F.HOME / 'config.json']
stamp = lambda: tuple(p.stat().st_mtime_ns if p.exists() else 0 for p in OWN)
born, seen_own, refused_own = stamp(), stamp(), None


def renew():
    """The board's own code changed in the main checkout (a change landed by hand, `factory.py land`): start again as the new
    code, in place: the same process, the same Terminal window, the same port. Not while a merge is still writing
    the files (they have to be the same twice running), not while a decision is being made, and not onto code
    that doesn't read: then the board stays as it is and says so."""
    global seen_own, refused_own
    now_own = stamp()
    if now_own == born or now_own == refused_own:
        seen_own = now_own
        return
    if now_own != seen_own:                                   # still changing: look again next time round
        seen_own = now_own
        return
    try:
        for p in OWN[:-1]:
            compile(p.read_text(), str(p), 'exec')
        json.loads(OWN[-1].read_text())
    except (OSError, ValueError, SyntaxError) as e:
        refused_own = now_own
        print(f"{F.now()}  the board's own code changed but doesn't read ({e}): carrying on as before", flush=True)
        return
    with one, kept:
        print(f"{F.now()}  the board's own code changed: starting again", flush=True)
        os.execv(sys.executable, [sys.executable, *[a for a in sys.argv if a != '--open']])


def adopt():
    """After starting again in place, the sessions started before are still this process's own: wait for each, so
    one that ends is known to have ended (and with what)."""
    def wait(record: Path, pid: int):
        try:
            _, status = os.waitpid(pid, 0)
        except (ChildProcessError, OSError):
            return                                            # not this process's: found alive or gone by its pid
        with kept:
            try:
                last = json.loads(record.read_text())
            except (OSError, ValueError):
                return
            if not last.get('ended'):
                record.write_text(json.dumps({**last, 'ended': F.now(), 'code': os.waitstatus_to_exitcode(status)}))
    for f in sorted(RUNS.glob('*.json'))[-60:]:
        try:
            run = json.loads(f.read_text())
            if not run.get('ended') and run.get('pid'):
                threading.Thread(target=wait, args=(f, int(run['pid'])), daemon=True).start()
        except (OSError, ValueError, TypeError):
            continue


def feed():
    """Hands work out as there is room for one more job: first a job on hold whose other job is merged (it goes
    back to intake), then the next line of the list that is marked to run."""
    while True:
        time.sleep(3)
        try:
            renew()
            with one:
                S.tick()                                      # questions waiting for the person: Quinn reads them first
                if not (RUNNER and shutil.which(RUNNER[0])):
                    continue
                ended = {id: at for id, at in stopped().items() if at and time.time() > at + 15}
                gone = [id for id in ended if not busy(id) and session(id, 'pickup', f'resume {id}')]      # the usage limit has ended: they go on
                for id in gone:
                    print(f'{F.now()}  the usage limit has ended: picking {id} up again', flush=True)
                if gone:
                    tell(f'The usage limit has ended: {", ".join(i[:3] for i in gone)} going on.')
                for id, n in cut().items():                   # an agent stopped at the session's ceiling, still at work
                    if busy(id) or id in ended:
                        continue
                    if n >= CUTS:
                        if (id, n) not in _told:                  # once for each time it is left
                            _told.add((id, n))
                            print(f'{F.now()}  {id}: its agent was stopped at the session ceiling {n} times in a row: left for a person', flush=True)
                            tell(f'{id[:3]} has been stopped at the 3-hour limit {n} times in a row: Pick it up on the board when you want it to go on.')
                        continue
                    if session(id, 'pickup', f'resume {id}'):
                        print(f'{F.now()}  {id}: its agent was stopped at the session ceiling, still at work: going on from its files', flush=True)
                for id, n in left().items():                  # a session that ended with its job still on the line
                    if busy(id):
                        continue
                    if n >= LEFT:
                        if (id, 'left', n) not in _told:
                            _told.add((id, 'left', n))
                            print(f'{F.now()}  {id}: its session ended {n + 1} times at the same step: left for a person', flush=True)
                            tell(f"{id[:3]}'s session has ended {n + 1} times at the same step: Pick it up on the board when you want it to go on.")
                        continue
                    leave_mark(id)
                    if session(id, 'pickup', f'resume {id}'):
                        print(f'{F.now()}  {id}: its session ended with the job still on the line: going on from its files', flush=True)
                if F.held(F.read()):
                    r = room()
                    for id in F.release(room=max(0, r['of'] - r['running'])):
                        session(id, 'release', f'resume {id}')
                        print(f'{F.now()}  off hold: {id}', flush=True)
                if not any(x['state'] == 'queued' for x in F.backlog_items()):
                    continue
                r = room()
                if r['running'] >= r['of']:
                    continue
                text = F.backlog_next()
                if text and session('new', 'new', f'new {text}', text):
                    print(f'{F.now()}  from the list: {text[:80]}', flush=True)
        except Exception as e:                                # the list is handed out again next time round
            print(f'{F.now()}  the list could not be handed out: {e}', flush=True)


def quinn_answers(id: str, words: str):
    """Quinn's answers, from the person's own words, settle every question a job had: it goes back to intake with them."""
    with one:
        try:
            script('answer', id, '--quinn', words=words)
        except F.Refused as e:
            return print(f'{F.now()}  stand-in {id[:3]}: not answered ({e})', flush=True)
        started = session(id, 'answer', f'resume {id}')
    print(f'{F.now()}  stand-in {id[:3]}: answered for the person' + ('' if started else ' (no session started)'), flush=True)
    if not TEST:
        tell(f"Quinn answered {id[:3]}'s questions for you, from what you've said before: check them on the board.")


def test_feed():
    """A test board hands nothing out, but Quinn still reads questions on it, so standing in can be tried there."""
    while True:
        time.sleep(3)
        try:
            with one:
                S.tick()
        except Exception as e:
            print(f'{F.now()}  stand-in: {e}', flush=True)


def do(what: str, id: str, text: str, body: dict | None = None) -> dict:
    text = text.strip()
    if len(text) > WORDS:
        raise F.Refused(f'That is longer than the {WORDS} characters a note can be')
    if what.startswith('todo-'):
        return todo(what, text, body or {})
    if what.startswith('talk-'):
        return T.do(what, body or {}, text)
    if what.startswith('lesson-'):                            # the person's choice on a lesson: factory.py makes it
        verb = {'lesson-dismiss': 'dismiss', 'lesson-keep': 'keep', 'lesson-restore': 'restore', 'lesson-use': 'use'}.get(what)
        role, label = str((body or {}).get('role') or ''), str((body or {}).get('label') or '')
        if not verb or not F.role_of(role) or not F.kebab(label) or len(label) > 60:
            raise F.Refused('No such lesson')
        return {'said': script('lessons', verb, F.role_of(role), F.kebab(label)).strip().splitlines()[-1]}
    if what == 'new':
        if not text:
            raise F.Refused('Write the request first')
        if not session('new', 'new', f'new {text}', text):
            raise F.Refused('No Claude Code was found on this computer to start the job. In Claude Code: /factory <the request>')
        return {'said': 'Started. It shows up on the board in a moment, at intake.'}
    if what == 'rebuild':
        if TEST:
            raise F.Refused('A board started with --test rebuilds nothing')
        if not F.can_rebuild():
            raise F.Refused("There is nothing to rebuild: config.json's \"rebuild\" has no commands")
        if busy('app'):
            raise F.Refused(f'{F.THING[:1].upper()}{F.THING[1:]} is being rebuilt already')
        start('app', 'rebuild', [sys.executable, str(F.HOME / 'factory.py'), 'rebuild'])
        return {'said': f'Rebuilding {F.THING}. How it went is kept in factory/runs/.'}

    if what in ('standin-on', 'standin-off'):                # Quinn answering for the person: the board's switch
        S.switch(what == 'standin-on')
        return {'said': 'Quinn answers for you again where your own words settle it.' if what == 'standin-on'
                else 'Quinn no longer answers for you: questions wait for you, with Quinn’s suggestion beside them.'}
    if what == 'check-all':                                   # Check and continue, for every job the limit stopped
        out = [f'{i[:3]}: {check_and_continue(i)[0]}' for i in {**capped(), **stopped()}]
        if not out:
            raise F.Refused('Nothing the limit stopped is waiting')
        return {'said': ' · '.join(out)}
    if not JOB.match(id) or not any(j['id'] == id for j in F.read()['jobs']):
        raise F.Refused('No such job')
    if what == 'report':                                      # a problem found in a merged job: a lesson, no session started
        if not text:
            raise F.Refused('Say what went wrong first')
        who = str((body or {}).get('role') or 'unsure')
        if who != 'unsure' and not F.role_of(who):
            raise F.Refused('Which step should have caught it?')
        label = F.kebab(str((body or {}).get('label') or ''))
        return {'said': script('report', id, F.role_of(who) or 'unsure', *(['--label', label] if label else []), words=text).strip().splitlines()[-1]}
    if what == 'hold':                                        # put on hold where it is: its session stopped, nothing restarts it
        halt(id)
        script('hold', id)
        if next(j for j in F.read()['jobs'] if j['id'] == id)['stage'] == 'on-hold':
            return {'said': 'On hold. It stays here when its other job is merged, until you say Go on.'}
        return {'said': 'On hold where it was. Nothing works on it, and nothing is spent, until you say Go on.'}
    if what == 'drop':                                        # given up, wherever it is: its session stopped first
        halt(id)
        script('drop', id)
        return {'said': 'Dropped. Its branch is kept.'}
    if what == 'standin-agree':                               # the person would have answered as Quinn did
        return {'said': script('agree', id).strip().splitlines()[-1]}
    if what == 'standin-overrule':                            # their own answer instead: back to intake if nothing is built on it
        if not text:
            raise F.Refused('Write your own answer first')
        j = next(x for x in F.read()['jobs'] if x['id'] == id)
        back = j['stage'] in ('intake', 'spec') and not j.get('paused')
        if back:
            halt(id)
        out = script('overrule', id, words=text).strip()
        if back and next(x for x in F.read()['jobs'] if x['id'] == id)['stage'] == 'intake':
            if session(id, 'answer', f'resume {id}'):
                return {'said': 'Your answer stands. Intake reads the job again with it.'}
            return {'said': 'Your answer stands, but no Claude Code was found on this computer to carry it on. In Claude Code: /factory resume'}
        return {'said': out.splitlines()[-1] if out else 'Noted for Quinn.'}
    if what == 'go':
        script('go', id)
        if next(j for j in F.read()['jobs'] if j['id'] == id)['stage'] == 'on-hold':   # it waits for its other job again
            return {'said': 'Off hold. It waits for its other job again, and goes on by itself once that is merged.'}
        if session(id, 'pickup', f'resume {id}'):
            return {'said': 'Going on from where it was. A Claude session is picking it up.'}
        return {'said': 'Off hold, but no Claude Code was found on this computer to carry it on. In Claude Code: /factory resume'}
    if next(j for j in F.read()['jobs'] if j['id'] == id).get('paused'):
        raise F.Refused('It is on hold: Go on first')
    if what == 'check':                                       # is it stuck? then it is started again
        said, stuck = check_and_continue(id)
        return {'said': said, 'force': not stuck}
    if what == 'restart':                                     # Restart it anyway: whatever it was doing
        halt(id)
        if not session(id, 'pickup', f'resume {id}'):
            raise F.Refused('No Claude Code on this computer to start a session with')
        return {'said': 'Started again from its files.'}
    if busy(id):
        raise F.Refused('A session started from the board is already working on it')
    if what == 'pickup':
        if next(j for j in F.read()['jobs'] if j['id'] == id)['stage'] not in F.RUNNING:
            raise F.Refused("It isn't on the line: there is nothing to pick up")
    elif what in ('rework', 'answer'):
        if not text:
            raise F.Refused('Write the note first' if what == 'rework' else 'Write the answer first')
        script(what, id, words=text)
    elif what in ('approve', 'retry', 'release'):
        script(what, id)
    else:
        raise F.Refused('No such decision')
    if session(id, what, f'resume {id}'):
        return {'said': 'Done. A Claude session is picking it up.'}
    return {'said': 'Recorded, but no Claude Code was found on this computer to carry it on. In Claude Code: /factory resume'}


def usage() -> dict | None:
    """The plan's usage as Claude Code's status line last saw it (`usage.py`: one record for every project on
    this computer): {at, windows: {five_hour: {used, resets}, seven_day: …}}, or None before any terminal session has had an answer."""
    try:
        u = json.loads((F.floor_home() / 'usage.json').read_text())
        return {'at': int(u['at']), 'windows': {k: {'used': float(w['used']), 'resets': int(w['resets'])} for k, w in u['windows'].items()}}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def secure_at() -> list[str]:
    """Where a paired device opens the board: the encrypted port, by this computer's name (the same on every Wi-Fi, where
    the network lets names be looked up) and by its addresses here."""
    net = network()
    return [f'https://{n}:{SECURE}' for n in ([net['name']] if net['name'] else []) + net['ips']] if SECURE else []


def watched():
    """The models config.json watches (one on a trial, say): tested every few hours with a one-word question, and
    every station spawned on one is checked for which model really answered. Whether it may be used is decided by
    factory.py when a station starts (`why_not`: the test, its date, its cap); this only keeps that up to date and
    tells the person when it changes."""
    was = {}
    while True:
        try:
            for line in F.test_watched():
                print(f'{F.now()}  tested {line}', flush=True)
            for why in F.ran_as_asked(F.read()):
                print(f'{F.now()}  {why}', flush=True)
            for alias in F.CONFIG['watch']:
                why = F.why_not(alias)
                if alias in was and bool(why) != bool(was[alias]):
                    say = (f'{alias.title()} is not used for now ({why}): its stations go to the next model down.' if why
                           else f'{alias.title()} is used again for its stations.')
                    print(f'{F.now()}  {say}', flush=True)
                    tell(say)
                was[alias] = why
        except Exception as e:                                # a test that can't run is tried at the next one
            print(f'{F.now()}  the models config.json watches could not be checked: {e}', flush=True)
        time.sleep(60)


_eta: dict = {}
_learnt: dict = {}


def lessons(brief: bool = False) -> dict:
    """What the factory learnt (`factory.py` `relearn`, worked out without writing), again only when the log, the
    lessons or the board changed: the board's Lessons view, and in every state a count for the bar."""
    try:
        key = tuple(p.stat().st_mtime_ns if p.exists() else 0 for p in (F.OBSERVED, F.LEARNT, F.BOARD))
        if _learnt.get('key') != key:
            d = F.relearn(write=False)
            roles = d.get('roles') or {}
            _learnt.update(key=key, v=d, brief={
                'active': sum(len(r.get('active') or []) + len(r.get('permanent') or []) for r in roles.values()),
                'not_helping': sum(1 for r in roles.values() for k in ('active', 'permanent') for l in r.get(k) or [] if l.get('not_helping')),
                'labels': [x['label'] for x in (d.get('labels') or [])[:F.knob('labels_shown')]]})
    except Exception as e:                                    # a help, never a reason for the board not to answer
        print(f'{F.now()}  the lessons could not be read: {e}', flush=True)
        _learnt.setdefault('v', {}), _learnt.setdefault('brief', {})
    return _learnt['brief'] if brief else {**_learnt['v'], 'names': F.ROLE_NAME, 'roles_order': F.ROLES,
                                            'knobs': {k: F.knob(k) for k in F.LEARNING}}


def lessons_brief() -> dict:
    return lessons(brief=True)


def etas(halted: dict, dozing: list) -> dict:
    """About when each job on the line will be merged (`factory.py` `eta`), worked out again every 30 s and
    whenever the board changes: the page shows it on the cards, in a job's *In short* and on the floor's board."""
    try:
        changed = F.BOARD.stat().st_mtime
    except OSError:
        changed = 0
    if _eta.get('at', 0) > time.time() - 30 and _eta.get('board') == changed:
        return _eta['v']
    try:
        v = F.etas(F.read(), {k: at for k, at in halted.items() if at}, set(dozing))
    except Exception as e:
        print(f'{F.now()}  the estimates could not be worked out: {e}', flush=True)
        v = _eta.get('v', {})
    _eta.update(at=time.time(), board=changed, v=v)
    return v


def state(here: bool = True, device: dict | None = None, mark: str = '') -> dict:
    halted, dozing = {**capped(), **stopped()}, asleep()
    talked = F.talk_lines()                                   # a line that came from a talk says which
    out = {'key': KEY, 'runs': runs(), 'claude': bool(RUNNER and shutil.which(RUNNER[0])), 'rebuild': F.can_rebuild() and not TEST,
           'name': F.NAME, 'base': F.BASE, 'rebuild_name': F.CONFIG['rebuild_name'], 'can_rebuild': F.can_rebuild() and not TEST, 'port': PORT, 'shared': not LOCAL,
           'ident': F.IDENT, 'version': F.version(),
           'todo': [{**{k: x[k] for k in ('line', 'state', 'text')}, 'talk': (talked.get(x['text']) or {}).get('talk')} for x in F.backlog_items()],
           'talk': T.summary(), 'test': TEST, 'room': room(), 'asleep': dozing,
           'eta': etas(halted, dozing), 'estimates': {k: F.ledger().get(k) for k in ('levels', 'accuracy')},
           'stopped': {id: at and time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(at)) for id, at in halted.items()},
           'usage': usage(), 'watched': {m: F.why_not(m) for m in F.CONFIG['watch']}, 'lessons': lessons_brief(),
           'standin': S.brief()}
    if not LOCAL and here:                                    # where other devices find the board, and the code: told here only
        net = network()
        s = share()
        own = isinstance(s.get('own'), dict)
        on, mine = net['on'], nets()
        name = next((x['name'] for x in mine if on and x['id'] == on['id']), None)
        out['share'] = {'at': [f'http://{n}:{PORT}' for n in ([net['name']] if net['name'] else []) + net['ips']],
                        'code': None if own else s['code'], 'own': own, 'hours': HOURS,
                        'net': on and {'trusted': name, 'hotspot': on['hotspot']},
                        'networks': [{'id': x['id'], 'name': x['name'], 'here': bool(on and x['id'] == on['id'])} for x in mine],
                        'devices': P.devices(), 'secure': secure_at(), 'pairs': bool(SECURE and P.ready())}
    elif not LOCAL:
        out['away'] = True
        out['paired'] = device['name'] if device else None
        out['paired_here'] = next((d['name'] for d in P.devices() if mark and d['serial'] == mark), None)      # on the old address: it has a key
        out['pairs'] = bool(SECURE and P.ready())
        out['secure'] = secure_at()
    return out


# ── the server ───────────────────────────────────────────────────────────────────────────────────────────────
class Secure(http.server.ThreadingHTTPServer):
    """The encrypted port: TLS that asks for a paired device's key before anything else. A device without one, or
    with one that was removed, gets a failed handshake or a closed connection and nothing more. Nothing listens
    behind it until a device has been paired."""

    def finish_request(self, request, client_address):
        net = network()
        ctx = P.context([n for n in {net['name'].lower(), socket.gethostname().lower()} if n], [*net['ips'], '127.0.0.1'])
        if not ctx:
            return
        try:
            request.settimeout(15)
            tls = ctx.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            return
        try:
            if (d := P.known(tls.getpeercert())):
                P.saw(d['serial'])
                tls.settimeout(120)
                self.RequestHandlerClass(tls, client_address, self)
        except (ssl.SSLError, OSError):
            pass
        finally:
            try:
                tls.close()
            except OSError:
                pass


class Board(http.server.SimpleHTTPRequestHandler):
    server_version = 'factory'

    def names(self) -> set[str]:
        port = self.server.server_address[1]
        return {f'{n}:{port}' for n in ('127.0.0.1', 'localhost', *(() if LOCAL else network()['names']))}

    def mine(self) -> bool:
        """Addressed to this computer by one of its own names: a page elsewhere whose name was made to point here isn't."""
        return (self.headers.get('Host') or '').lower() in self.names()

    def here(self) -> bool:
        """Asked from this computer itself."""
        a = self.client_address[0]
        return a in ('127.0.0.1', '::1') or (not LOCAL and a in network()['ips'])

    def handle(self):
        if not self.away():                                   # before a byte of the request is read: no answer, whatever it is
            super().handle()

    def setup(self):
        super().setup()
        self.device = P.known(self.request.getpeercert()) if isinstance(self.request, ssl.SSLSocket) else None

    def may(self) -> bool:
        return self.here() or bool(self.device) or (not LOCAL and signed(self.headers.get('Cookie')))

    def private(self) -> bool:
        """A file the board keeps to itself (its code), whoever asks; the talks, read only through /api/talk; and what Quinn
        keeps of the person (standin/), only through /api/standin."""
        asked = urllib.parse.unquote(self.path.split('?')[0].split('#')[0])
        if '\0' in asked or any(p.startswith('.') for p in asked.split('/')):
            return True
        home = os.path.realpath(F.HOME)                       # where it really is, however it was spelled (//, another case, a link)
        at = os.path.realpath(self.translate_path(self.path))
        if at != home and not at.startswith(home + os.sep):
            return True
        while at != home:
            if os.path.basename(at).startswith('.') or any(os.path.isdir(d) and os.path.exists(at) and os.path.samefile(at, d) for d in (F.TALKS, F.STANDIN)):
                return True
            at = os.path.dirname(at)
        return False

    def answer(self, code: int, what: dict, more: tuple = ()):
        body = json.dumps(what).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        for k, v in more:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def go(self, where: str):
        self.send_response(302)
        self.send_header('Location', where)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'SAMEORIGIN')     # nobody else's page frames the board
        if re.match(r'/+(jobs|runs|lessons)(/|$)', urllib.parse.unquote(getattr(self, 'path', '') or ''), re.I):
            self.send_header('Content-Security-Policy', 'sandbox')     # what agents wrote is read, never run as the board's page
        super().end_headers()

    def away(self) -> bool:
        """Another device, not on a network the person trusts and not paired: it gets nothing, not even a refusal."""
        if self.here() or self.device or (not LOCAL and reaches(self.client_address[0])):
            return False
        self.close_connection = True
        return True

    def do_GET(self):
        if self.away():
            return
        if not self.mine():
            return self.send_error(403, 'Not addressed to this computer')
        if self.private():
            return self.send_error(404)
        path = self.path.split('?')[0]
        if not self.may():                                    # not signed in: the sign-in page and nothing else
            if path == '/signin.html':
                return super().do_GET()
            if path == '/' or path.endswith('.html'):
                return self.go('/signin.html')
            return self.answer(401, {'error': "Sign in first"})
        if path == '/api/state':
            mark = cookie(self.headers.get('Cookie'), device_cookie())
            if self.device and mark != self.device['serial']:  # a device paired before the mark: its page on the old address knows too
                mark = self.device['serial']
                return self.answer(200, state(self.here(), self.device, mark),
                                   (('Set-Cookie', f'{device_cookie()}={mark}; Max-Age={2 * 365 * 86400}; Path=/; HttpOnly; SameSite=Strict'),))
            return self.answer(200, state(self.here(), self.device, mark))
        if path == '/api/profile':                            # a paired device's settings profile, fetched once
            got = P.take((urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get('t') or [''])[0])
            if not got:
                return self.answer(410, {'error': 'That link has been used or is too old: pair the device again.'})
            body, name = got
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-apple-aspen-config')
            self.send_header('Content-Disposition', f'attachment; filename="{P.SLUG} board - {re.sub(r"[^A-Za-z0-9 .-]", "", name) or "device"}.mobileconfig"')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if path in ('/api/talks', '/api/talk'):              # the talks with Quinn: through here only, never as files
            if path == '/api/talks':
                return self.answer(200, {'talks': T.listing(), **T.summary()})
            id = (urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get('id') or [''])[0]
            try:
                return self.answer(200, T.one(id))
            except F.Refused as e:
                return self.answer(404, {'error': str(e)})
        if path == '/api/standin':                            # what Quinn answered for the person, and knows of them
            return self.answer(200, S.full())
        if path == '/api/lessons':
            return self.answer(200, lessons())
        if path == '/api/doing':
            asked = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            id, steps = (asked.get('job') or [''])[0], (asked.get('steps') or ['0'])[0]
            if not JOB.match(id):
                return self.send_error(400)
            return self.answer(200, {'job': id, 'doing': F.doing(id, min(60, int(steps)) if steps.isdigit() else 0)})
        if path in ('/', '/signin.html'):
            return self.go('/dashboard.html')
        super().do_GET()

    def do_HEAD(self):
        if self.away():
            return
        if not self.mine():
            return self.send_error(403, 'Not addressed to this computer')
        if self.private() or not self.may():
            return self.send_error(404)
        super().do_HEAD()

    def signin(self, body: dict):
        client = self.client_address[0]
        if LOCAL:
            return self.send_error(404)
        if limited(client):
            return self.answer(429, {'error': 'Too many tries. Wait ten minutes, then try again.'})
        if right(str(body.get('code') or '')[:200]):
            until = int(time.time()) + HOURS * 3600
            print(f'{F.now()}  signed in: {client}', flush=True)
            return self.answer(200, {'ok': True}, (('Set-Cookie', f'{session_cookie()}={ticket(until)}; Max-Age={HOURS * 3600}; Path=/; HttpOnly; SameSite=Strict'),))
        with tried:
            fails.setdefault(client, []).append(time.time())
        print(f'{F.now()}  a wrong code from {client}', flush=True)
        self.answer(401, {'error': "That isn't the board's passcode." if share().get('own') else "That isn't the board's code."})

    def do_POST(self):
        if self.away():
            return
        host = (self.headers.get('Host') or '').lower()
        if not self.mine() or (self.headers.get('Origin') or '').lower() != f'{"https" if self.device else "http"}://{host}':
            return self.send_error(403, "Only the board's own page decides")
        path = self.path.split('?')[0]
        if path not in ('/api/do', '/api/signin', '/api/signout'):
            return self.send_error(404)
        if not (self.headers.get('Content-Type') or '').startswith('application/json'):
            return self.send_error(415)
        try:
            n = int(self.headers.get('Content-Length') or 0)
            if not 0 < n <= 4 * WORDS + 1000:
                return self.send_error(413)
            body = json.loads(self.rfile.read(n))
            what, id, text = str(body.get('do') or ''), str(body.get('job') or ''), str(body.get('text') or '')
        except (ValueError, AttributeError):
            return self.send_error(400)
        if path == '/api/signin':
            return self.signin(body)
        if path == '/api/signout':
            return self.answer(200, {'ok': True}, (('Set-Cookie', f'{session_cookie()}=; Max-Age=0; Path=/; HttpOnly; SameSite=Strict'),))
        if not self.may():
            return self.answer(401, {'error': "Sign in first"})
        if not hmac.compare_digest(self.headers.get('X-Factory') or '', KEY):
            return self.answer(403, {'error': 'The board was restarted since this page was loaded: load the page again'})
        if what == 'new-code':                                # made at this computer only: it signs every other device out
            if LOCAL or not self.here():
                return self.answer(403, {'error': 'A new code is made at the computer the factory runs on'})
            had = bool(share().get('own'))
            share(new=True)
            print(f'{F.now()}  a new code', flush=True)
            return self.answer(200, {'said': ('Your passcode is gone: devices sign in with this code now. ' if had else 'A new code. ')
                                     + 'Every other device has to sign in again.'})
        if what == 'pair':                                    # this device or one to AirDrop to: from here, or a device signed in on a network the person trusts
            if LOCAL or not (SECURE and P.ready()):
                return self.answer(409, {'error': 'Pairing needs the board shared on the network, and openssl on this computer'})
            if self.device:
                return self.answer(409, {'error': f'This device is paired already, as “{self.device["name"]}”.'})
            before = '' if self.here() else cookie(self.headers.get('Cookie'), device_cookie())      # the same device again: its new key replaces the old
            token, serial = P.pair(text, F.now(), before)
            print(f'{F.now()}  a device paired: {P.devices()[-1]["name"]}' + (' (its old key replaced)' if before else ''), flush=True)
            return self.answer(200, {'said': 'Its key is ready: install the profile, then turn on its certificate.', 'link': f'api/profile?t={token}', 'secure': secure_at()},
                               () if self.here() else (('Set-Cookie', f'{device_cookie()}={serial}; Max-Age={2 * 365 * 86400}; Path=/; HttpOnly; SameSite=Strict'),))
        if what == 'unpair':
            if LOCAL or not self.here():
                return self.answer(403, {'error': 'A device is removed at the computer the factory runs on'})
            if not P.forget(text):
                return self.answer(409, {'error': 'No paired device has that key'})
            print(f'{F.now()}  a paired device removed', flush=True)
            return self.answer(200, {'said': 'Removed: its key opens nothing now. You can delete its profile on the device too.'})
        if what in ('trust', 'forget'):                       # which networks are the person's: at this computer only
            if LOCAL or not self.here():
                return self.answer(403, {'error': 'Networks are trusted at the computer the factory runs on'})
            with trusting:
                mine, on = nets(), where()
                if what == 'forget':
                    keep_nets([x for x in mine if x['id'] != text])
                    _net['at'] = 0
                    print(f'{F.now()}  a network forgotten', flush=True)
                    return self.answer(200, {'said': 'Forgotten: devices on that network can’t reach the board any more.'})
                if not on:
                    return self.answer(409, {'error': 'This computer can’t tell which network it is on, so it can’t trust it.'})
                name = ' '.join(text.split())[:40] or ('My phone’s hotspot' if on['hotspot'] else 'A network of mine')
                keep_nets([x for x in mine if x['id'] != on['id']] + [{'id': on['id'], 'name': name, 'at': F.now()}])
                _net['at'] = 0
            print(f'{F.now()}  a network trusted: {name}', flush=True)
            return self.answer(200, {'said': f'Trusted as “{name}”: your other devices on it can reach the board now.'})
        if what == 'passcode':                                # set at this computer only, as a new code is
            if LOCAL or not self.here():
                return self.answer(403, {'error': 'A passcode is set at the computer the factory runs on'})
            wrong = passcode_ok(text.strip())
            if wrong:
                return self.answer(409, {'error': wrong})
            had = bool(share().get('own'))
            share(new=True, own=text.strip())
            print(f'{F.now()}  a passcode ' + ('changed' if had else 'set'), flush=True)
            return self.answer(200, {'said': ('Passcode changed.' if had else 'Passcode set: other devices sign in with it from now on.')
                                     + ' Every other device has to sign in again.'})
        try:
            with one:
                out = do(what, id, text, body)
            print(f'{F.now()}  {what} {id}'.rstrip(), flush=True)
            self.answer(200, out)
        except F.Refused as e:
            self.answer(409, {'error': str(e)})

    def log_message(self, *args):                             # the page asks every two seconds: only decisions are printed
        pass


def main():
    global LOCAL, SECURE, PORT
    if F.unsupported():
        sys.exit(F.unsupported())
    if F.CONFIG_ERROR:
        sys.exit(F.CONFIG_ERROR)
    ap = argparse.ArgumentParser(description="The factory's board: on this computer, and, when it is shared, on the local network with the board's code.")
    ap.add_argument('--port', type=int, help=f"config.json's `port` unless said ({F.CONFIG['port']}); the next one is for paired devices, when it is shared")
    ap.add_argument('--open', action='store_true', help='open the page in the browser once it is up')
    who = ap.add_mutually_exclusive_group()
    who.add_argument('--share', action='store_true', help="on the local network too, with the board's code (config.json's `share`)")
    who.add_argument('--local', action='store_true', help='this computer only: other devices on the network get no answer')
    ap.add_argument('--test', action='store_true', help="a board of its own to try things on: this copy's factory/ folder, this computer only, "
                    'no sessions started, no model tested, never started again as newer code')
    args = ap.parse_args()
    port, LOCAL = args.port or F.CONFIG['port'], args.local or args.test or not (args.share or F.CONFIG['share'] is True)
    if TEST and not args.port:
        sys.exit('--test needs a --port of its own')
    if TEST and args.port == F.CONFIG['port']:
        sys.exit(f"--test needs a --port of its own: {args.port} is the real board's")
    PORT = port
    try:
        server = http.server.ThreadingHTTPServer(('127.0.0.1' if LOCAL else '', port), functools.partial(Board, directory=str(F.HOME)))
    except (OSError, OverflowError) as e:
        if args.open and F.who_listens(port)[0] == 'ours':    # it is up already: show it
            import webbrowser
            webbrowser.open(f'http://127.0.0.1:{port}/dashboard.html')
        sys.exit(f"The board can't listen on port {port} ({getattr(e, 'strerror', None) or e}). Is a board already running there?")
    print(f"{F.NAME}: the factory's board is at http://127.0.0.1:{port}/dashboard.html", flush=True)
    if not LOCAL:
        net = network()
        at = [f'http://{n}:{port}' for n in ([net['name']] if net['name'] else []) + net['ips']]
        share()
        print(f"On the local network: {' or '.join(at) or 'no network found yet'}, with the code under Other devices on the board"
              + ('' if trusted() else " (only on a network you trust: this one isn't)"), flush=True)
        if not P.ready():
            print('No openssl on this computer: devices can sign in, but not be paired.', flush=True)
    if not LOCAL and P.ready():                               # a paired device, on any network
        try:
            secure = Secure(('', port + 1), functools.partial(Board, directory=str(F.HOME)))
            SECURE = port + 1
            threading.Thread(target=secure.serve_forever, daemon=True).start()
            print(f"Paired devices, on any network: {' or '.join(secure_at())}" + ('' if P.devices() else ' (none paired yet)'), flush=True)
        except OSError as e:
            print(f"Paired devices can't be let in: port {port + 1} is taken ({e.strerror})", flush=True)
    if not TEST and not (RUNNER and shutil.which(RUNNER[0])):
        print("No Claude Code found for config.json's `runner`: decisions are recorded, and a session has to pick them up (/factory resume).", flush=True)
    adopt()
    T.adopt()                                                 # a talk's answer under way when the server stopped: finished
    S.TEST = TEST
    S.act = quinn_answers
    S.adopt()                                                 # Quinn reading a job's questions when the server stopped: finished
    if TEST:                                                  # nothing handed out, no model tested, no starting again as newer code
        threading.Thread(target=test_feed, daemon=True).start()
        print(f'A test board, of {F.HOME}: it starts no sessions, tests no model and never starts again by itself (Quinn still reads '
              'the questions of jobs on it, at the price of a turn each).', flush=True)
    else:
        threading.Thread(target=feed, daemon=True).start()
        threading.Thread(target=watched, daemon=True).start()
    if args.open:
        import webbrowser
        webbrowser.open(f'http://127.0.0.1:{port}/dashboard.html')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
