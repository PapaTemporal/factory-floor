"""Paired devices: the board over an encrypted connection, on any network, to a device that holds its key.

A list of trusted MAC addresses wouldn't do it: one is sent in the clear and copied in one command, and a phone shows
a different one on each Wi-Fi. So a known device here proves itself the way a Wi-Fi password does: with a secret.
Pairing gives a device its own key (a client certificate, signed by a certificate authority made on this computer and
kept here, one for each project), in a settings profile it installs once; the board then listens on a second port with
TLS that asks for that key before anything else, so a device without it gets a failed handshake and nothing more (no
sign-in page, no guessing a passcode, nothing read on the way). A device is removed by forgetting its certificate's
serial number: its key then opens nothing.

Everything is made with openssl: macOS's own (/usr/bin/openssl) there, the one on the PATH elsewhere. Without one,
nothing can be paired and the rest of the board works. The profile is one iPhones, iPads and Macs take.
The files are in `factory/.pairing/` (a folder the board never serves, not in git): the authority's key never
leaves it, and a device's key is only in the profile handed to it, never kept here.
"""
from __future__ import annotations

import json
import os
import plistlib
import re
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import factory as F

DIR = F.HOME / '.pairing'
OPENSSL = '/usr/bin/openssl' if sys.platform == 'darwin' and Path('/usr/bin/openssl').exists() else shutil.which('openssl') or ''
SLUG = ' '.join(re.sub(r'[^A-Za-z0-9 .-]', ' ', F.NAME).split())[:20].strip(' .-') or 'Factory'       # the project, in letters a certificate takes
NAME = f'{SLUG} board'                                        # what the authority and the profile are called on the phone
WHOSE = f'{NAME} {F.IDENT}'                                   # … and for certain: two projects may have the same name
IDENTIFIER = f'factory.board.{F.IDENT}'                       # the profiles': one project's never takes another's place
lock = threading.Lock()
_ctx: dict = {'names': None, 'ctx': None}
_tokens: dict[str, dict] = {}                                 # a profile to fetch once: token → {profile, until}


def ready() -> bool:
    return bool(OPENSSL) and os.access(OPENSSL, os.X_OK)


def _run(*args: str, cwd: Path):
    subprocess.run([OPENSSL, *args], cwd=cwd, check=True, capture_output=True, timeout=60)


def _private(path: Path, data: bytes | str):
    tmp = path.with_name(path.name + '.tmp')
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'wb') as f:
        f.write(data.encode() if isinstance(data, str) else data)
    os.replace(tmp, path)


def _authority():
    """The certificate authority every key here is signed by, made once."""
    DIR.mkdir(mode=0o700, exist_ok=True)
    if (DIR / 'ca.crt').exists() and (DIR / 'ca.key').exists():
        return
    (DIR / 'ca.cnf').write_text('[req]\ndistinguished_name = dn\nprompt = no\n[dn]\nCN = ' + WHOSE + '\n'
                                '[ext]\nbasicConstraints = critical, CA:TRUE, pathlen:0\nkeyUsage = critical, keyCertSign, cRLSign\n'
                                'subjectKeyIdentifier = hash\n')
    _run('req', '-x509', '-new', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-days', '3650', '-keyout', 'ca.key',
         '-out', 'ca.crt', '-config', 'ca.cnf', '-extensions', 'ext', cwd=DIR)
    os.chmod(DIR / 'ca.key', 0o600)


def _cn(text: str) -> str:
    """A name as a certificate takes it: plain letters, nothing openssl's settings would read as theirs, 64 at most."""
    return ' '.join(re.sub(r"[^A-Za-z0-9 .:'()-]", ' ', text).split())[:64].strip() or NAME


def _sign(name: str, ext: str, days: int, key: str, out: str, cwd: Path):
    """A certificate for `name` with the extensions `ext`, signed by the authority, written to `out`."""
    cnf = cwd / f'{out}.cnf'
    cnf.write_text(f'[req]\ndistinguished_name = dn\nprompt = no\n[dn]\nCN = {_cn(name)}\n[ext]\n{ext}\n')
    _run('req', '-new', '-key', key, '-out', f'{out}.csr', '-config', cnf.name, cwd=cwd)
    _run('x509', '-req', '-in', f'{out}.csr', '-CA', str(DIR / 'ca.crt'), '-CAkey', str(DIR / 'ca.key'),
         '-set_serial', '0x' + secrets.token_hex(12), '-days', str(days), '-sha256', '-extfile', cnf.name, '-extensions', 'ext',
         '-out', out, cwd=cwd)
    (cwd / f'{out}.csr').unlink(missing_ok=True)
    cnf.unlink(missing_ok=True)


def _serial(cert: Path) -> str:
    out = subprocess.run([OPENSSL, 'x509', '-in', str(cert), '-noout', '-serial'], capture_output=True, text=True, check=True).stdout
    return out.strip().split('=', 1)[1].upper().lstrip('0')


# ── the devices ──────────────────────────────────────────────────────────────────────────────────────────────
def devices() -> list[dict]:
    """Every paired device: [{serial, name, at}]."""
    try:
        d = json.loads((DIR / 'devices.json').read_text())
        return [x for x in d if isinstance(x, dict) and isinstance(x.get('serial'), str)] if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def known(cert: dict | None) -> dict | None:
    """The paired device a peer's certificate (ssl `getpeercert()`) belongs to, if it is still paired."""
    serial = str((cert or {}).get('serialNumber') or '').upper().lstrip('0')
    return next((d for d in devices() if serial and d['serial'] == serial), None)


_seen: dict[str, float] = {}


def saw(serial: str):
    """A paired device came in: when, kept with it (written at most every ten minutes), so the list says which
    pairing is in use and which was left over."""
    now = time.time()
    last = _seen.get(serial, 0)
    _seen[serial] = now
    if now - last < 600:
        return
    with lock:
        d = devices()
        for x in d:
            if x['serial'] == serial:
                x['seen'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now))
        _private(DIR / 'devices.json', json.dumps(d, indent=1))


def forget(serial: str) -> bool:
    with lock:
        before = devices()
        after = [d for d in before if d['serial'] != serial]
        _private(DIR / 'devices.json', json.dumps(after, indent=1))
        return len(after) < len(before)


def pair(name: str, now: str, instead: str = '') -> tuple[str, str]:
    """A new device: its key and certificate, put into a settings profile with the authority, the device recorded
    (in place of `instead`, the key the same device had before, which then opens nothing). Returns a one-time token
    the profile is fetched by (ten minutes) and the new key's serial; the key itself is kept nowhere else."""
    name = ' '.join(re.sub(r'[^\w .\'’-]', '', name).split())[:40] or 'My phone'
    with lock:
        _authority()
        with tempfile.TemporaryDirectory(dir=DIR) as t:
            tmp = Path(t)
            _run('genrsa', '-out', 'device.key', '2048', cwd=tmp)
            _sign(f'{NAME}: {name}', 'basicConstraints = critical, CA:FALSE\nkeyUsage = critical, digitalSignature, keyEncipherment\n'
                  'extendedKeyUsage = clientAuth', 825, 'device.key', 'device.crt', tmp)
            password = secrets.token_urlsafe(18)
            # 3DES and SHA-1, which every device's profile installer reads: what newer openssls choose, older ones can't
            _run('pkcs12', '-export', '-inkey', 'device.key', '-in', 'device.crt', '-name', _cn(f'{NAME}: {name}'),
                 '-keypbe', 'PBE-SHA1-3DES', '-certpbe', 'PBE-SHA1-3DES', '-macalg', 'sha1',
                 '-passout', f'pass:{password}', '-out', 'device.p12', cwd=tmp)
            serial = _serial(tmp / 'device.crt')
            p12 = (tmp / 'device.p12').read_bytes()
        ca = (DIR / 'ca.crt').read_bytes()
        _private(DIR / 'devices.json', json.dumps([*(d for d in devices() if d['serial'] != instead), {'serial': serial, 'name': name, 'at': now}], indent=1))
    profile = plistlib.dumps({
        'PayloadType': 'Configuration', 'PayloadVersion': 1, 'PayloadUUID': str(uuid.uuid4()).upper(),
        'PayloadIdentifier': f'{IDENTIFIER}.{serial.lower()}', 'PayloadDisplayName': f'{NAME}: {name}',
        'PayloadDescription': f'Lets this device open {NAME} on the computer it was paired with, over an encrypted connection, on any Wi-Fi.',
        'PayloadContent': [
            {'PayloadType': 'com.apple.security.root', 'PayloadVersion': 1, 'PayloadUUID': str(uuid.uuid4()).upper(),
             'PayloadIdentifier': f'{IDENTIFIER}.{serial.lower()}.authority', 'PayloadDisplayName': f'{NAME} (its computer)',
             'PayloadCertificateFileName': 'factory-board.cer', 'PayloadContent': _der(ca)},
            {'PayloadType': 'com.apple.security.pkcs12', 'PayloadVersion': 1, 'PayloadUUID': str(uuid.uuid4()).upper(),
             'PayloadIdentifier': f'{IDENTIFIER}.{serial.lower()}.key', 'PayloadDisplayName': f'{NAME}: {name}',
             'PayloadCertificateFileName': 'factory-board.p12', 'PayloadContent': p12, 'Password': password},
        ],
    })
    token = secrets.token_urlsafe(24)
    with lock:
        for k in [k for k, v in _tokens.items() if v['until'] < time.time()]:
            del _tokens[k]
        _tokens[token] = {'profile': profile, 'until': time.time() + 600, 'name': name}
    return token, serial


def take(token: str) -> tuple[bytes, str] | None:
    """The profile a token was made for, once."""
    with lock:
        t = _tokens.pop(token, None)
    return (t['profile'], t['name']) if t and t['until'] > time.time() else None


def _der(pem: bytes) -> bytes:
    return ssl.PEM_cert_to_DER_cert(pem.decode())


# ── the board's side of the connection ───────────────────────────────────────────────────────────────────────
def context(names: list[str], ips: list[str]) -> ssl.SSLContext | None:
    """The TLS the second port speaks: this computer's certificate for the names and addresses it has now (made again
    when they change: a laptop's address is a new one on each Wi-Fi), and a device's key asked for, required, and
    checked against the authority. None until a device has been paired."""
    if not ready() or not devices():
        return None
    want = (tuple(sorted(names)), tuple(sorted(ips)))
    with lock:
        if _ctx['names'] == want and _ctx['ctx']:
            return _ctx['ctx']
        _authority()
        if not (DIR / 'server.key').exists():
            _run('genrsa', '-out', 'server.key', '2048', cwd=DIR)
            os.chmod(DIR / 'server.key', 0o600)
        alt = ', '.join([*(f'DNS:{n}' for n in want[0]), *(f'IP:{i}' for i in want[1])])
        _sign(want[0][0] if want[0] else NAME, 'basicConstraints = critical, CA:FALSE\nkeyUsage = critical, digitalSignature, keyEncipherment\n'
              f'extendedKeyUsage = serverAuth\nsubjectAltName = {alt}', 365, 'server.key', 'server.crt', DIR)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(DIR / 'server.crt', DIR / 'server.key')
        ctx.load_verify_locations(DIR / 'ca.crt')
        ctx.verify_mode = ssl.CERT_REQUIRED
        _ctx.update(names=want, ctx=ctx)
        return ctx
