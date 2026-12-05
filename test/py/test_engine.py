"""The factory's engine, each test in a project of its own: a temporary git repository with template/factory copied into it,
the agents' files written by the test, a fake `claude` on the PATH, and a home folder of its own.

    python3 -m unittest discover -s test/py
"""
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATIONS = ['intake', 'spec-writer', 'builder', 'review-security', 'review-code', 'review-ux', 'review-ui', 'approver', 'producer', 'stand-in']
CHECKS = textwrap.dedent('''\
    #!/usr/bin/env bash
    set -euo pipefail
    echo "base=$FACTORY_BASE full=${FACTORY_FULL:-}"
    echo "== app: lint"
    if [ -f BAD-LINT ]; then echo "lint is unhappy"; exit 1; fi
    echo "== app: unit tests (quick)"
    if [ -f BAD-TEST ]; then exit 1; fi
    if [ -n "${FACTORY_FULL:-}" ]; then
      echo "== app: whole suite"
      if [ -f BAD-SUITE ]; then exit 1; fi
    fi
    ''')


def free_port():
    while True:                                               # the board's, and the next for paired devices
        with socket.socket() as a, socket.socket() as b:
            a.bind(('127.0.0.1', 0))
            p = a.getsockname()[1]
            try:
                b.bind(('127.0.0.1', p + 1))
                if p < 65000:
                    return p
            except OSError:
                pass


class Project:
    def __init__(self, config=None, base='main', prefix='factory-'):
        self.tmp = Path(tempfile.mkdtemp(prefix='factory-test-')).resolve()
        self.dir, self.base = self.tmp / 'my-project', base
        self.home, self.floor, self.bin = self.tmp / 'home', self.tmp / 'floor', self.tmp / 'bin'
        for d in (self.dir, self.home, self.bin):
            d.mkdir()
        fake = self.bin / 'claude'
        fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{self.tmp}/claude-was-run"\nexit 0\n')
        fake.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'FACTORY_', 'CLAUDE'))}
        self.env.update(HOME=str(self.home), FACTORY_FLOOR_HOME=str(self.floor), PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                        GIT_CONFIG_NOSYSTEM='1', PYTHONDONTWRITEBYTECODE='1')
        shutil.copytree(ROOT / 'template' / 'factory', self.dir / 'factory', ignore=shutil.ignore_patterns('vendor', '__pycache__', 'config.json', 'checks.sh'))
        (self.dir / 'factory' / 'gitignore').rename(self.dir / 'factory' / '.gitignore')
        (self.dir / 'factory' / 'config.json').write_text(json.dumps(config if config is not None else {'base': base}))
        (self.dir / 'factory' / 'checks.sh').write_text(CHECKS)
        (self.dir / 'factory' / 'checks.sh').chmod(0o755)
        (self.dir / 'factory' / 'project.md').write_text('# A project\n')
        agents = self.dir / '.claude' / 'agents'
        agents.mkdir(parents=True)
        for s in STATIONS:
            (agents / f'{prefix}{s}.md').write_text(f'---\nname: {prefix}{s}\n---\nYou are the {s}.\n')
        (self.dir / 'src').mkdir()
        (self.dir / 'src' / 'app.py').write_text('one\ntwo\nthree\nfour\nfive\nsix\nseven\n')
        (self.dir / 'README.md').write_text('hello\n')
        self.git('init', '-q', '-b', base)
        self.git('config', 'user.name', 'A Tester')
        self.git('config', 'user.email', 'tester@example.com')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'start')

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *a, where=None, check=True):
        r = subprocess.run(['git', '-C', str(where or self.dir), *a], capture_output=True, text=True, env=self.env)
        if check and r.returncode:
            raise AssertionError(f'git {a}: {r.stderr}')
        return r.stdout.strip()

    def f(self, *a, words='', ok=True, env=None):
        r = subprocess.run([sys.executable, str(self.dir / 'factory' / 'factory.py'), *a], input=words, capture_output=True, text=True,
                           env={**self.env, **(env or {})}, cwd=self.dir)
        if ok is not None and (r.returncode == 0) != ok:
            raise AssertionError(f'factory.py {a} → {r.returncode}\n{r.stdout}\n{r.stderr}')
        return r.stdout + r.stderr

    def py(self, code):
        """Code run beside the engine, in a process of its own; what it prints, as JSON."""
        r = subprocess.run([sys.executable, '-c', 'import sys; sys.path.insert(0, sys.argv[1])\n' + textwrap.dedent(code), str(self.dir / 'factory')],
                           capture_output=True, text=True, env=self.env, cwd=self.dir, timeout=60)
        if r.returncode:
            raise AssertionError(r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def board(self):
        return json.loads((self.dir / 'factory' / 'board.json').read_text())

    def job(self, id):
        return next(j for j in self.board()['jobs'] if j['id'].startswith(id))

    def folder(self, id):
        return self.dir / 'factory' / 'jobs' / self.job(id)['id']

    def tree(self, id):
        return self.dir / '.claude' / 'worktrees' / f"factory-{self.job(id)['id']}"

    # ── what the agents do
    def open(self, words='a change', request='Change it.'):
        return self.f('open', words, words.capitalize(), words=request)

    def intake(self, id, decision='ACCEPT', more='', station='intake', surfaces='ui'):
        (self.folder(id) / 'intake.md').write_text(f'DECISION: {decision}\n{more}SIZE: small\nRISK: none\nSURFACES: {surfaces}\nPOINTS: 2\nAREA: app\n\n## Summary\n- fine\n')
        return self.f('step', id, station)

    def spec(self, id, station='spec-writer'):
        (self.folder(id) / 'spec.md').write_text('# Spec\n\n## Acceptance criteria\n1. src/app.py changes\n')
        return self.f('step', id, station)

    def build(self, id, station='builder', path='src/app.py', text='ONE\ntwo\nthree\nfour\nfive\nsix\nseven\n', message='Change it'):
        w = self.tree(id)
        (w / path).parent.mkdir(parents=True, exist_ok=True)
        (w / path).write_text(text)
        self.git('add', '-A', where=w)
        self.git('commit', '-q', '-m', message, where=w)
        return self.ready(id, station)

    def ready(self, id, station='builder'):
        (self.folder(id) / 'build.md').write_text(f"STATUS: READY\nROUND: {self.job(id)['round']}\n\n## Summary\n- built\n")
        return self.f('step', id, station)

    def review(self, id, r, text='VERDICT: PASS\nReviewed it.\n\n## Summary\n- fine\n', station=None):
        (self.folder(id) / f"round-{self.job(id)['round']}" / f'review-{r}.md').write_text(text)
        return self.f('step', id, station or f'factory-review-{r}')

    def decide(self, id, text='APPROVE\nApproved: it changes the first line.\n\n## Summary\n- fine\n', station='factory-approver'):
        (self.folder(id) / 'decision.md').write_text(text)
        return self.f('step', id, station)

    def to_review(self, id='001', reviewers=('security', 'code', 'ux', 'ui')):
        self.intake(id)
        self.spec(id)
        self.build(id)
        self.f('gate', id)
        return self.f('step', id)

    def to_merge(self, id='001'):
        self.to_review(id)
        for r in self.job(id)['reviewers']:
            self.review(id, r)
        return self.decide(id)


class Case(unittest.TestCase):
    def project(self, *a, **k):
        p = Project(*a, **k)
        self.addCleanup(p.close)
        return p

    def started(self, *a, **k):
        p = self.project(*a, **k)
        p.f('models', 'opus', 'sonnet')
        return p


class Loop(Case):
    def test_a_whole_job_onto_trunk(self):
        p = self.started({'base': 'trunk', 'name': 'My Project'}, base='trunk')
        before = p.git('rev-parse', 'trunk')
        out = p.open()
        self.assertTrue(out.startswith('001-a-change\n'), out)
        self.assertIn('SPAWN factory-intake model=opus effort=medium description="001 intake"', out)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith('    ')]), 7, 'the prompt is seven lines')
        self.assertIn('SPAWN factory-spec-writer', p.intake('001', station='factory-intake'))
        out = p.spec('001')
        self.assertIn('SPAWN factory-builder model=sonnet effort=medium', out)
        self.assertNotIn('left:', out)
        self.assertIn('RUN ', p.build('001', station='factory-builder'))
        self.assertIn('GATE: PASS', p.f('gate', '001'))
        self.assertIn('base=trunk full=\n', (p.folder('001') / 'round-1' / 'checks.log').read_text())
        out = p.f('step', '001')
        for r in ('security', 'code', 'ux', 'ui'):
            self.assertIn(f'SPAWN factory-review-{r} ', out)
        self.assertIn('WAIT review-', p.review('001', 'security'))
        p.review('001', 'code', station='review-code')
        p.review('001', 'ux', station='ux')
        self.assertIn('SPAWN factory-approver', p.review('001', 'ui'))
        out = p.decide('001')
        self.assertIn('gate 001-a-change --full', out)
        self.assertIn('GATE: PASS', p.f('gate', '001', '--full'))
        head = p.git('rev-parse', 'factory/001-a-change')
        out = p.f('step', '001')
        self.assertIn('is merged', out)
        self.assertNotIn('rebuild', out)
        self.assertEqual(p.git('rev-parse', 'trunk'), head)
        self.assertEqual(p.git('rev-list', '--merges', '--count', 'trunk'), '0')
        self.assertEqual(p.git('rev-parse', 'trunk~1'), before)
        self.assertEqual(p.git('status', '--porcelain'), '')
        self.assertNotIn('factory/001', p.git('branch'))
        self.assertFalse((p.dir / '.claude' / 'worktrees' / 'factory-001-a-change').exists())
        j = p.job('001')
        self.assertEqual((j['stage'], j['cost_usd']), ('merged', None))
        self.assertFalse(p.board().get('rebuild'))
        self.assertFalse((p.tmp / 'claude-was-run').exists())

    def test_changes_go_back_to_the_builder_and_are_learnt(self):
        p = self.started()
        p.open()
        p.to_review()
        for r in ('security', 'ux', 'ui'):
            p.review('001', r)
        out = p.review('001', 'code', 'VERDICT: CHANGES\nReviewed abc1234 - the error is swallowed\nLABELS: swallowed error, wrong-type\n'
                                      'LESSON factory-builder: check every except\n\n## Must fix\n1. it\n')
        self.assertIn('SPAWN factory-builder', out)
        self.assertIn('code asked for changes', out)
        self.assertIn('left: 1 commit on the branch since main', out)
        self.assertEqual((p.job('001')['stage'], p.job('001')['round']), ('build', 2))
        seen = [json.loads(l) for l in (p.dir / 'factory' / 'lessons' / 'observations.jsonl').read_text().splitlines()]
        self.assertEqual([(o['who'], o['kind'], o['labels']) for o in seen], [('review-code', 'catch', ['swallowed-error', 'wrong-type'])])
        self.assertEqual(seen[0]['lessons'], {'builder': 'check every except'})
        self.assertIn('labels: when you write CHANGES', p.f('lessons', 'for', '001', 'factory-review-code'))
        # its builder answers, the same builder by its name
        p.f('builder', '001', 'agent-7')
        p.build('001', path='src/new.py', text='x\n', message='Answer the review')
        p.f('gate', '001')
        self.assertIn('SPAWN factory-review-security', p.f('step', '001'))

    def test_a_failed_check_is_labelled_by_its_heading(self):
        p = self.started()
        p.open()
        p.intake('001')
        p.spec('001')
        p.f('builder', '001', 'agent-7')
        p.build('001', path='BAD-TEST', text='x\n')
        self.assertIn('GATE: FAIL', p.f('gate', '001', ok=False))
        self.assertIn('LABELS: app-unit-tests\n', (p.folder('001') / 'round-1' / 'checks.md').read_text())
        out = p.f('step', '001')
        self.assertIn('SEND agent-7', out)
        self.assertIn('model=sonnet', out)
        seen = [json.loads(l) for l in (p.dir / 'factory' / 'lessons' / 'observations.jsonl').read_text().splitlines()]
        self.assertEqual((seen[0]['who'], seen[0]['labels']), ('checks', ['app-unit-tests']))
        said = p.py('''
            import json, factory as F
            print(json.dumps([F.failed_check(x) for x in ['', 'no headings', '== pages: type check\\n', '== a\\n== b ==\\nboom', '== web/app: lint\\n',
                                                        '== tests (quick) [3 of 4]: tests/test_a.py\\n', '==== not one\\n']]))''')
        self.assertEqual(said, ['checks', 'checks', 'pages-type-check', 'b', 'lint', 'tests', 'checks'])

    def test_a_branch_that_touches_what_is_protected_fails(self):
        for path in ('factory/checks.sh', '.claude/agents/factory-builder.md', '.claude/skills/factory/SKILL.md', '.claude/skills/factory-setup/a/b.md',
                     'factory/café.py', 'Factory/serve.py'):
            with self.subTest(path=path):
                p = self.started()
                p.open()
                p.intake('001')
                p.spec('001')
                p.build('001', path=path, text='echo fine\n')
                self.assertIn('GATE: FAIL', p.f('gate', '001', ok=False))
                self.assertIn('LABELS: protected-files', (p.folder('001') / 'round-1' / 'checks.md').read_text())
        p = self.started()                                    # an agent of the project's own isn't protected
        p.open()
        p.intake('001')
        p.spec('001')
        p.build('001', path='.claude/agents/mine.md', text='x\n')
        self.assertIn('GATE: PASS', p.f('gate', '001'))
        self.assertEqual(p.py('import json, factory as F\nprint(json.dumps([F.matches(f, F.CONFIG["protected"]) for f in '
                              '("Factory/serve.py", ".claude/\u017fkills/factory/SKILL.md", ".Claude/agents/FACTORY-x.md", "src/factory/a.py", ".claude/skills/mine/SKILL.md")]))'),
                         [True, True, True, False, False])

    def test_no_config_at_all(self):
        p = self.started({})
        out = p.open()
        self.assertIn('SPAWN factory-intake model=opus', out)
        p.to_merge()
        p.f('gate', '001', '--full')
        self.assertIn('is merged', p.f('step', '001'))
        self.assertIn('There is nothing to rebuild', p.f('rebuild'))
        for cmd in ('show', 'queue', 'backlog', 'lessons', 'estimates', 'machine', 'probe'):
            p.f(cmd)
        self.assertNotIn('behind', p.f('show'))
        (p.dir / 'factory' / 'config.json').unlink()
        p.f('show')
        (p.dir / 'factory' / 'config.json').write_text(json.dumps({k: 7 for k in (
            'name', 'base', 'agent_prefix', 'ladder', 'tiers', 'watch', 'routing', 'reviewers', 'surfaces', 'links', 'notes', 'protected', 'lessons', 'runner', 'talk',
            'rebuild', 'app_paths', 'runner_env', 'prices_usd_per_mtok', 'needs_strong', 'escalate_up_to')}))
        p.f('show')
        (p.dir / 'factory' / 'config.json').write_text('{ not json')
        self.assertIn("can't be read", p.f('show', ok=False))
        self.assertIn("can't be read", p.f('doctor', ok=False))

    def test_any_ladder(self):
        for conf, models in (({'ladder': ['opus']}, ['opus']), ({'ladder': ['a', 'b', 'c', 'd']}, ['b', 'd']),
                             ({'ladder': ['opus', 'sonnet'], 'tiers': {'top': 'opus', 'strong': 'opus', 'standard': 'sonnet'}}, ['sonnet']),
                             ({'ladder': ['x', 'y'], 'tiers': {'top': 'gone'}, 'escalate_up_to': 'nonsense', 'routing': {'builder': {'small': 'weird'}}}, ['y'])):
            p = self.project(conf)
            p.f('models', *models)
            p.open()
            self.assertIn('SPAWN factory-spec-writer', p.intake('001', more=''))
            self.assertEqual(p.job('001')['stage'], 'spec')

    def test_another_prefix_and_a_reviewer_of_its_own(self):
        p = self.started({'agent_prefix': 'ff-', 'reviewers': {'code': 'always', 'speed-2': 'always'}}, prefix='ff-')
        self.assertIn('SPAWN ff-intake', p.open())
        p.intake('001', station='ff-intake')
        p.spec('001', station='ff-spec-writer')
        p.build('001', station='ff-builder')
        p.f('gate', '001')
        out = p.f('step', '001')
        self.assertIn('SPAWN ff-review-speed-2 model=sonnet effort=high', out)
        p.review('001', 'speed-2', station='ff-review-speed-2')
        self.assertIn('SPAWN ff-approver', p.review('001', 'code', station='ff-review-code'))
        self.assertIn('speed-2', p.f('lessons', 'for', '001', 'ff-approver'))

    def test_hold_and_release(self):
        p = self.started()
        p.open('first')
        p.intake('001')
        p.open('second')
        out = p.intake('002', 'HOLD', 'AFTER: 001-first\n')
        self.assertIn('002-second is on hold', out)
        self.assertEqual((p.job('002')['stage'], p.job('002')['after']), ('on-hold', ['001-first']))
        self.assertIn('nothing on hold can go on yet', p.f('release'))
        p.spec('001')
        p.build('001')
        p.f('gate', '001')
        p.f('step', '001')
        for r in p.job('001')['reviewers']:
            p.review('001', r)
        p.decide('001')
        p.f('gate', '001', '--full')
        self.assertIn('was on hold for this', p.f('step', '001'))
        out = p.f('release')
        self.assertIn('SPAWN factory-intake', out)
        self.assertIn('main has it now', (p.folder('002') / 'answers.md').read_text())
        p.intake('002', 'HOLD', 'AFTER: 009-nothing\n')       # a hold that names nothing being made is refused
        self.assertEqual(p.job('002')['stage'], 'intake')
        p.open('third')
        p.intake('003', 'HOLD', 'AFTER: 002\n')
        self.assertIn('SPAWN factory-intake', p.f('release', '003'))      # a person doesn't want to wait
        self.assertIn("don't hold for that again", (p.folder('003') / 'answers.md').read_text())

    def test_hold_go_and_drop(self):
        p = self.started()
        p.open()
        p.intake('001')
        p.f('hold', '001')
        self.assertIn('WAIT 001-a-change is on hold', p.f('step', '001', 'factory-spec-writer'))
        self.assertIn('goes on from spec', p.f('go', '001'))
        self.assertIn('SPAWN factory-spec-writer', p.f('step', '001', '--resume'))
        self.assertIn("isn't on hold", p.f('go', '001', ok=False))
        p.f('drop', '001')
        self.assertEqual(p.job('001')['stage'], 'dropped')
        self.assertIn('factory/001-a-change', p.git('branch'))
        self.assertIn('not a move', p.f('approve', '001', ok=False))

    def test_questions_rework_and_a_persons_yes(self):
        p = self.started()
        p.open()
        self.assertIn('has questions', p.intake('001', 'NEEDS-INFO'))
        self.assertIn('SPAWN factory-intake', p.f('answer', '001', words='Blue.'))
        p.to_review()
        for r in p.job('001')['reviewers']:
            p.review('001', r)
        self.assertIn('needs a person', p.decide('001', 'ESCALATE\nIs blue right?\n\n## Summary\n'))
        self.assertIn('rework.md', p.f('rework', '001', words='Make it green.'))
        p.build('001', text='GREEN\ntwo\nthree\nfour\nfive\nsix\nseven\n')
        p.f('gate', '001')
        p.f('step', '001')
        for r in p.job('001')['reviewers']:
            p.review('001', r)
        p.decide('001', 'ESCALATE\nIs green right?\n\n## Summary\n')
        self.assertIn('--full', p.f('approve', '001'))
        p.f('gate', '001', '--full')
        self.assertIn('is merged', p.f('step', '001'))
        self.assertIn('as [too-green]', p.f('report', '001', 'factory-review-ux', '--label', 'too green', words='It is too green.'))

    def test_the_base_moves_on(self):
        p = self.started({'base': 'trunk', 'notes': ['*.md', 'manual/*']}, base='trunk')
        p.open('one')
        p.to_review('001')
        p.open('two')
        p.intake('002')
        p.spec('002')
        p.build('002', text='one\ntwo\nthree\nfour\nfive\nsix\nSEVEN\n')
        p.f('gate', '002')
        p.f('step', '002')
        for id in ('001', '002'):
            for r in p.job(id)['reviewers']:
                p.review(id, r)
        # a note changed on trunk by hand wakes nobody: the script replays the branch itself
        (p.dir / 'manual').mkdir()
        (p.dir / 'manual' / 'a.txt').write_text('x\n')
        p.git('add', '-A')
        p.git('commit', '-q', '-m', 'A note')
        self.assertIn('--full', p.decide('001'))
        self.assertIn("001-one has the merge turn", p.decide('002'))
        p.f('gate', '001', '--full')
        self.assertIn('is merged', p.f('step', '001'))
        p.git('merge-base', '--is-ancestor', 'trunk~1', 'trunk')
        # the same file changed by another job does: its builder is told what trunk brought
        out = p.f('step', '002')
        self.assertIn('SPAWN factory-builder', out)
        self.assertRegex(out, r"trunk has moved\. Since your branch's base .*: 1 commit in files you change too \(src/app\.py\), from 001-one")
        p.git('rebase', 'trunk', where=p.tree('002'))
        p.ready('002')
        p.f('gate', '002', '--full')
        self.assertIn('is merged', p.f('step', '002'))
        self.assertEqual((p.dir / 'src' / 'app.py').read_text(), 'ONE\ntwo\nthree\nfour\nfive\nsix\nSEVEN\n')
        self.assertEqual(p.git('rev-list', '--merges', '--count', 'trunk'), '0')

    def test_the_whole_suite_failing_before_the_merge(self):
        p = self.started()
        p.open()
        p.intake('001')
        p.spec('001')
        p.build('001', path='BAD-SUITE', text='x\n')
        p.f('gate', '001')
        p.f('step', '001')
        for r in p.job('001')['reviewers']:
            p.review('001', r)
        p.decide('001')
        p.f('gate', '001', '--full', ok=False)
        self.assertIn('The whole suite fails', p.f('step', '001'))
        self.assertEqual(p.job('001')['stage'], 'needs-human')

    def test_a_worktrees_links_are_not_changes(self):
        p = self.started({'links': ['node_modules', '../outside', '/etc']})
        (p.dir / 'node_modules').mkdir()
        (p.dir / '.gitignore').write_text('node_modules/\n')  # a folder's pattern: a worktree's link isn't one
        p.git('add', '.gitignore')
        p.git('commit', '-q', '-m', 'ignore')
        p.open()
        w = p.tree('001')
        self.assertTrue((w / 'node_modules').is_symlink())
        self.assertFalse((w.parent / 'outside').exists())
        self.assertEqual(p.git('status', '--porcelain', where=w), '')
        self.assertEqual(p.git('status', '--porcelain'), '')


class Sessions(Case):
    """A session that just ended with its job still on the line is started again; a builder waits for its checks."""

    def test_a_builder_is_told_to_stay_and_await_waits(self):
        p = self.started()
        p.open()
        p.intake('001')
        out = p.spec('001')
        self.assertIn('stay: never end your turn to wait for a command in the background', out)
        self.assertIn('await <pid>', out)
        pid = subprocess.run(['sh', '-c', 'sleep 2 >/dev/null 2>&1 & echo $!'], capture_output=True, text=True).stdout.strip()
        t = time.time()                                       # not this test's child: a builder's background command isn't the builder's
        self.assertIn(f'{pid} ended', p.f('await', pid))
        self.assertGreater(time.time() - t, 1)
        self.assertIn('a number', p.f('await', 'x', ok=False))

    def test_a_number_given_to_another_process_is_not_the_session(self):
        out = self.project().py('''
            import json, os, time, serve
            now = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
            long_ago = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - 86400))
            print(json.dumps([serve.same_process({'pid': os.getpid(), 'started': now}),
                              serve.same_process({'pid': os.getpid(), 'started': long_ago}),
                              serve.same_process({'pid': 'nope', 'started': now})]))''')
        self.assertEqual(out, [True, False, True])

    def test_a_session_that_ended_is_started_again_then_left_for_a_person(self):
        p = self.started()
        p.open()
        id = p.job('001')['id']
        runs = p.dir / 'factory' / 'runs'
        runs.mkdir(exist_ok=True)
        ended = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - 120))

        def run(name, left=None):
            (runs / f'{name}.log').write_text('the session said nothing\n')
            rec = {'job': id, 'what': 'pickup', 'pid': 1, 'started': ended, 'ended': ended, 'code': 0, 'log': f'runs/{name}.log'}
            (runs / f'{name}.json').write_text(json.dumps({**rec, **({'left': left} if left else {})}))
        with open(p.dir / 'factory' / 'board.json') as f:
            b = json.load(f)
        b['jobs'][0]['updated'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - 600))
        (p.dir / 'factory' / 'board.json').write_text(json.dumps(b))
        run('20260101-000001-pickup')
        self.assertEqual(p.py('import json, serve\nprint(json.dumps(serve.left()))'), {id: 0})
        p.py(f'import json, serve\nserve.leave_mark({id!r})\nprint(json.dumps(serve.mark(serve.F.job(serve.F.read(), {id!r}))))')
        run('20260101-000002-pickup')
        self.assertEqual(p.py('import json, serve\nprint(json.dumps(serve.left()))'), {id: 1})
        (runs / '20260101-000002-pickup.log').write_text("You've hit your limit · resets 3pm\n")
        self.assertEqual(p.py('import json, serve\nprint(json.dumps(serve.left()))'), {}, 'the usage limit is not this rule')


class StandIn(Case):
    """Quinn answers intake's questions from the person's own words where they settle them, suggests otherwise, and learns
    from what the person answers, agrees to and overrules. Quinn's model turn is stood in for by a reply written here."""
    QUESTIONS = 'DECISION: NEEDS-INFO\nSIZE: small\nRISK: none\nSURFACES: none\nPOINTS: 2\nAREA: app\n\n## Summary\n- two things\n\n## Questions\n1. Build the slice first? — or I will.\n2. One for all, or each its own? — or each its own.\n'

    def asking(self, p, words):
        p.open(words)
        id = p.board()['jobs'][-1]['id']
        (p.dir / 'factory' / 'jobs' / id / 'intake.md').write_text(self.QUESTIONS)
        p.f('step', id, 'intake')
        self.assertEqual(p.job(id)['stage'], 'needs-info')
        return id

    def quinn(self, p, id, answers):
        """Quinn's turn, as if its run had just ended with this reply; what the board then does is the real code's."""
        reply = 'Read them.\n<answers>' + json.dumps(answers) + '</answers>\n<profile>\n# How the person decides\n\n## What matters most to them\n- small first — job 001\n</profile>'
        return p.py(f'''
            import json, subprocess, sys, standin as S, factory as F
            d = F.folder({id!r})
            S.BUSY.mkdir(parents=True, exist_ok=True); S.TURNS.mkdir(parents=True, exist_ok=True)
            (S.TURNS / 'x.json').write_text(json.dumps({{'result': {reply!r}, 'total_cost_usd': 0.5}}))
            (S.BUSY / ({id!r} + '.json')).write_text(json.dumps({{'pid': 999999, 'name': 'x', 'key': F.intake_key(d), 't': 0}}))
            said = []
            def act(i, w):
                said.append(w)
                subprocess.run([sys.executable, str(F.HOME / 'factory.py'), 'answer', i, '--quinn'], input=w, text=True, capture_output=True, check=True)
            S.act = act
            S.finish({id!r})
            print(json.dumps({{'standin': F.stood_in(d), 'said': said, 'due': S.due(F.read()), 'profile': S.PROFILE.exists()}}))''')

    def evidence(self, p):
        f = p.dir / 'factory' / 'standin' / 'evidence.jsonl'
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def test_a_suggestion_when_their_words_dont_settle_it(self):
        p = self.started()
        id = self.asking(p, 'first')
        out = self.quinn(p, id, [{'n': 1, 'answer': 'Build the slice first', 'covered': True, 'because': '"small first" — job 001'},
                                 {'n': 2, 'answer': 'Each its own', 'covered': False, 'because': 'never said', 'teach': 'Per thing or for all, usually?'}])
        self.assertEqual(out['standin']['kind'], 'SUGGESTED')
        self.assertEqual(out['said'], [], 'nothing is answered for them')
        self.assertEqual(out['due'], [], 'read once for these questions')
        self.assertTrue(out['profile'])
        self.assertEqual(p.job(id)['stage'], 'needs-info')
        text = (p.folder(id) / 'standin.md').read_text()
        self.assertIn('nothing you\'ve said settles question 2', text)
        self.assertIn('- Per thing or for all, usually?', text)
        p.f('answer', id, words=out['standin']['answer'])         # sent as Quinn suggested it
        e = self.evidence(p)
        self.assertEqual([x['kind'] for x in e], ['agreed'])
        self.assertEqual(e[0]['questions'][0], 'Build the slice first? — or I will.')
        self.assertEqual(e[0]['teach'], ['Per thing or for all, usually?'])

    def test_theirs_alone_waits_for_them(self):
        p = self.started()
        id = self.asking(p, 'second')
        out = self.quinn(p, id, [{'n': 1, 'answer': 'Yes', 'covered': True, 'because': 'q'},
                                 {'n': 2, 'answer': 'A new paid service', 'covered': True, 'yours': True, 'because': 'it spends more'}])
        self.assertEqual(out['standin']['kind'], 'SUGGESTED')
        self.assertIn('question 2 is yours to decide', (p.folder(id) / 'standin.md').read_text())
        p.f('answer', id, words='No: keep it free')
        self.assertEqual(self.evidence(p)[-1]['kind'], 'answered')
        self.assertFalse((p.folder(id) / 'standin.md').exists(), 'its reading is set aside once answered')

    def test_answered_for_them_then_agreed_or_overruled(self):
        p = self.started()
        settled = [{'n': 1, 'answer': 'Build the slice first', 'covered': True, 'because': 'q'},
                   {'n': 2, 'answer': 'Each its own', 'covered': True, 'because': 'q'}]
        a = self.asking(p, 'agreed one')
        out = self.quinn(p, a, settled)
        self.assertEqual(out['standin']['kind'], 'ANSWERED')
        self.assertEqual(len(out['said']), 1)
        self.assertEqual(p.job(a)['stage'], 'intake')
        self.assertIn(', Quinn for you\n', (p.folder(a) / 'answers.md').read_text())
        self.assertIn('agree', p.f('agree', a))
        self.assertIn('still to check', p.f('agree', a, ok=False))
        b = self.asking(p, 'overruled one')
        self.quinn(p, b, settled)
        p.intake(b)                                               # intake took Quinn's answer; the spec is being written
        self.assertEqual(p.job(b)['stage'], 'spec')
        (p.folder(b) / 'spec.md').write_text('# Spec\n')
        p.f('overrule', b, words='No: all of it in one')
        self.assertEqual(p.job(b)['stage'], 'intake', 'back to intake with their answer')
        self.assertTrue((p.folder(b) / 'spec-1.md').exists())
        self.assertIn('overruling Quinn', (p.folder(b) / 'answers.md').read_text())
        kinds = [(x['kind'], x['person'], x['quinn']) for x in self.evidence(p)]
        self.assertEqual(kinds[0], ('agreed', '(the same)', '1. Build the slice first\n2. Each its own'))
        self.assertEqual(kinds[1], ('overruled', 'No: all of it in one', '1. Build the slice first\n2. Each its own'))
        self.assertEqual(self.evidence(p)[1]['questions'][1], 'One for all, or each its own? — or each its own.')
        full = p.py('import json, standin\nprint(json.dumps(standin.full()))')
        self.assertEqual(full['answered'], [], 'both checked')
        self.assertEqual(full['evidence']['count'], 2)

    def test_switched_off_it_only_suggests(self):
        p = self.started()
        id = self.asking(p, 'off')
        p.py('import json, standin\nstandin.switch(False)\nprint(json.dumps(standin.on()))')
        out = self.quinn(p, id, [{'n': 1, 'answer': 'Yes', 'covered': True, 'because': 'q'}, {'n': 2, 'answer': 'Each', 'covered': True, 'because': 'q'}])
        self.assertEqual(out['standin']['kind'], 'SUGGESTED')
        self.assertEqual(out['said'], [])


class Estimates(Case):
    """The last checks before a merge count down from when they started, timed by the newest runs; a job behind one that
    changes the same code files has its catch-up counted ahead."""

    def test_the_last_checks_count_down_and_a_catch_up_is_seen_coming(self):
        p = self.started()
        for n, secs in enumerate([3000] * 12 + [600] * 10):     # checks made faster: only the newest ten count
            d = p.dir / 'factory' / 'jobs' / f'old-{n:02d}' / 'round-1'
            d.mkdir(parents=True)
            (d / 'merge-checks.md').write_text(f'GATE: PASS\n\n## Summary\n- passed, in {secs} s\n')
            os.utime(d / 'merge-checks.md', (1000 + n, 1000 + n))
        p.open('first')
        p.to_merge('001')
        p.open('second')
        p.to_merge('002')
        b = p.board()
        self.assertEqual(b['turn']['job'], p.job('001')['id'])
        started = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - 4 * 60))
        b['jobs'][0]['merge_gate'] = {'started': started}           # its last checks began four minutes ago
        (p.dir / 'factory' / 'board.json').write_text(json.dumps(b))
        e = p.py('''
            import json, factory as F
            b = F.read()
            print(json.dumps({j['id'][:3]: F.eta(j, b, [], None, False) for j in b['jobs']}))''')
        first, second = e['001'], e['002']
        self.assertEqual(first['left'][0][0], 'The last checks, then the merge')
        self.assertAlmostEqual(first['left'][0][1], 6, delta=0.6, msg='ten minutes, four of them gone')
        steps = [k for k, _ in second['left']]
        self.assertEqual(steps[:3], ['Another job merges first', 'The builder catches up with main', 'The last checks, then the merge'], steps)
        self.assertAlmostEqual(second['left'][0][1], 6, delta=0.6, msg='the job ahead, counted down too')
        self.assertTrue(any('catches up with what 001 merges first' in w and 'src/app.py' in w for w in second['why']), second['why'])


class ByHand(Case):
    def test_land(self):
        p = self.started({'base': 'trunk', 'rebuild': ['touch built'], 'rebuild_name': 'The site', 'app_paths': ['src/']}, base='trunk')
        p.git('worktree', 'add', '-q', str(p.tmp / 'w'), '-b', 'by-hand')
        (p.tmp / 'w' / 'src' / 'new.py').write_text('x\n')
        p.git('add', '-A', where=p.tmp / 'w')
        p.git('commit', '-q', '-m', 'By hand', where=p.tmp / 'w')
        (p.dir / 'README.md').write_text('hello again\n')
        p.git('commit', '-q', '-a', '-m', 'Meanwhile')
        out = p.f('land', 'by-hand')
        self.assertIn('brought up to date with trunk', out)
        self.assertIn('by-hand is on trunk', out)
        self.assertEqual(p.git('log', '--format=%s', '-2'), 'By hand\nMeanwhile')
        self.assertFalse((p.tmp / 'w').exists())
        self.assertNotIn('by-hand', p.git('branch'))
        self.assertIsNone(p.board().get('turn'))
        self.assertIn('the site is behind trunk', p.f('show'))
        self.assertIn('the site is rebuilt from trunk', p.f('rebuild'))
        self.assertTrue((p.dir / 'built').exists())
        self.assertNotIn('behind', p.f('show'))
        self.assertIn("isn't a change made by hand", p.f('land', 'trunk', ok=False))
        self.assertIn('no branch', p.f('land', '--upload-pack=x', ok=False))
        # the same lines on both sides: nothing is merged, and it says which files
        p.git('branch', 'clash')
        (p.dir / 'README.md').write_text('theirs\n')
        p.git('commit', '-q', '-a', '-m', 'Theirs')
        p.git('worktree', 'add', '-q', str(p.tmp / 'c'), 'clash')
        (p.tmp / 'c' / 'README.md').write_text('ours\n')
        p.git('commit', '-q', '-a', '-m', 'Ours', where=p.tmp / 'c')
        self.assertIn('README.md', p.f('land', 'clash', ok=False))
        self.assertEqual(p.git('log', '--format=%s', '-1'), 'Theirs')
        p.git('switch', '-q', '-c', 'elsewhere')
        self.assertIn("isn't on trunk", p.f('land', 'clash', ok=False))

    def test_nothing_is_behind_without_a_rebuild(self):
        p = self.started({'app_paths': ['src/']})
        p.git('switch', '-q', '-c', 'by-hand')
        (p.dir / 'src' / 'new.py').write_text('x\n')
        p.git('add', '-A')
        p.git('commit', '-q', '-m', 'By hand')
        p.git('switch', '-q', 'main')
        p.f('land', 'by-hand')
        self.assertFalse(p.board().get('rebuild'))

    def test_heavy_commands_take_turns_across_projects(self):
        a, b = self.project(), self.project()
        b.env['FACTORY_FLOOR_HOME'] = a.env['FACTORY_FLOOR_HOME']
        for p in (a, b):
            (p.dir / 'factory' / 'machine.json').write_text(json.dumps({'jobs': 1, 'heavy': 1}))
        first = subprocess.Popen([sys.executable, str(a.dir / 'factory' / 'factory.py'), 'heavy', 'sh', '-c', f'echo go; sleep 2; echo a >> {a.tmp}/order'],
                                 env=a.env, stdout=subprocess.PIPE, text=True)
        self.assertEqual(first.stdout.readline().strip(), 'go')
        out = b.f('heavy', '--', 'sh', '-c', f'echo b >> {a.tmp}/order')
        first.wait()
        first.stdout.close()
        self.assertIn('waiting for room', out)
        self.assertEqual((a.tmp / 'order').read_text().split(), ['a', 'b'])
        self.assertEqual(oct((a.floor).stat().st_mode & 0o777), '0o700')
        b.f('heavy', sys.executable, str(b.dir / 'factory' / 'factory.py'), 'heavy', 'true')      # one inside another doesn't wait for itself
        m = json.loads(a.f('machine', '--again'))
        self.assertTrue(m['jobs'] >= 1 and m['heavy'] >= 1 and m['memory_gb'])

    def test_usage_is_kept_for_every_project(self):
        p = self.project()
        line = json.dumps({'model': {'display_name': 'M'}, 'rate_limits': {'five_hour': {'used_percentage': 12.34, 'resets_at': int(time.time()) + 3600}}})
        r = subprocess.run([sys.executable, str(p.dir / 'factory' / 'usage.py')], input=line, capture_output=True, text=True, env=p.env)
        self.assertIn('session 12%', r.stdout)
        self.assertEqual(json.loads((p.floor / 'usage.json').read_text())['windows']['five_hour']['used'], 12.3)
        self.assertEqual(p.py('import json, serve\nprint(json.dumps(serve.usage()["windows"]["five_hour"]["used"]))'), 12.3)
        for bad in ('', 'nope', '[]'):
            self.assertEqual(subprocess.run([sys.executable, str(p.dir / 'factory' / 'usage.py')], input=bad, capture_output=True, text=True, env=p.env).returncode, 0)
        (p.floor / 'usage.json').unlink()
        self.assertIsNone(p.py('import json, serve\nprint(json.dumps(serve.usage()))'))

    def test_version(self):
        p = self.project()
        (p.dir / 'factory' / 'VERSION').write_text('1.2.3\n')
        self.assertEqual(p.f('--version'), '1.2.3\n')
        (p.dir / 'factory' / 'VERSION').unlink()
        self.assertEqual(p.f('--version'), 'unknown\n')


class Doctor(Case):
    def test_all_is_well(self):
        p = self.project({'port': free_port()})
        out = p.f('doctor')
        self.assertNotRegex(out, r'(?m)^(PROBLEM|WARN)')
        self.assertIn('Ready.', out)
        (p.dir / 'factory' / 'checks.sh').write_text('#!/bin/sh\n# FACTORY-PLACEHOLDER\nexit 1\n')
        (p.dir / 'factory' / 'project.md').write_text('<!-- FACTORY-PLACEHOLDER -->\n')
        out = p.f('doctor')
        self.assertEqual(len(re.findall(r'(?m)^WARN', out)), 2, out)

    def test_what_is_wrong(self):
        p = self.project({'port': free_port(), 'base': 'trunk'})
        self.assertIn('there is no branch trunk', p.f('doctor', ok=False))
        p = self.project({'port': free_port()})
        p.git('switch', '-q', '-c', 'factory')
        (p.dir / '.claude' / 'agents' / 'factory-approver.md').unlink()
        (p.dir / 'factory' / 'checks.sh').chmod(0o644)
        (p.dir / 'factory' / '.gitignore').unlink()
        p.git('config', '--unset', 'user.email')
        p.env['PATH'] = os.pathsep.join(d for d in p.env['PATH'].split(os.pathsep) if not (Path(d) / 'claude').exists())
        out = p.f('doctor', ok=False)
        for s in ('main checkout is on factory, not main', 'called just "factory"', 'factory-approver.md', 'not executable', 'does not ignore',
                  'does not know who commits', 'claude is not on the PATH'):
            self.assertIn(s, out)
        self.assertIn('fix: ', out)
        shutil.rmtree(p.dir / '.git')
        self.assertIn('is not a git repository', p.f('doctor', ok=False))
        p.git('init', '-q')
        self.assertIn('no commit yet', p.f('doctor', ok=False))

    def test_a_taken_port(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            s.listen()
            p = self.project({'port': s.getsockname()[1]})
            self.assertIn('is taken', p.f('doctor', ok=False))


class Board(Case):
    def serve(self, p, *a):
        port = free_port()
        s = subprocess.Popen([sys.executable, str(p.dir / 'factory' / 'serve.py'), '--port', str(port), *a], cwd=p.dir, env=p.env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(s.stdout.close)
        self.addCleanup(s.wait)
        self.addCleanup(s.kill)
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', port), timeout=1).close()
                return port
            except OSError:
                if s.poll() is not None:
                    self.fail(s.stdout.read())
                time.sleep(0.1)
        self.fail('the board never came up')

    def ask(self, port, path, method='GET', body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=20)
        try:
            c.putrequest(method, path, skip_host=True)
            h = {'Host': f'127.0.0.1:{port}', **(headers or {})}
            data = json.dumps(body).encode() if body is not None else b''
            if data:
                h.setdefault('Content-Type', 'application/json')
                h['Content-Length'] = str(len(data))
            for k, v in h.items():
                c.putheader(k, v)
            c.endheaders(data or None)
            r = c.getresponse()
            return r.status, r.read(), dict(r.getheaders())
        finally:
            c.close()

    def test_the_state_and_what_is_refused(self):
        p = self.started({'name': 'A <b>&"name"\n', 'base': 'trunk', 'rebuild': ['true'], 'rebuild_name': 'The site'}, base='trunk')
        p.open()
        (p.dir / 'factory' / 'talks').mkdir()
        (p.dir / 'factory' / 'talks' / 'memory.md').write_text('secret\n')
        (p.dir / 'factory' / 'standin').mkdir()
        (p.dir / 'factory' / 'standin' / 'profile.md').write_text('# How the person decides\nsecret\n')
        (p.dir / 'factory' / '.board-share.json').write_text('{"code": "secret"}')
        (p.tmp / 'outside.txt').write_text('secret\n')
        os.symlink(p.tmp / 'outside.txt', p.dir / 'factory' / 'jobs' / 'link.txt')
        port = self.serve(p, '--test')
        code, body, heads = self.ask(port, '/api/state')
        s = json.loads(body)
        self.assertEqual(code, 200)
        self.assertEqual({k: s.get(k) for k in ('name', 'base', 'rebuild_name', 'can_rebuild', 'port', 'shared', 'test')},
                         {'name': 'A <b>&"name"', 'base': 'trunk', 'rebuild_name': 'The site', 'can_rebuild': False, 'port': port, 'shared': False, 'test': True})
        self.assertNotIn('share', s)
        self.assertEqual(heads['Content-Type'], 'application/json')
        self.assertEqual(s['standin'], {'on': True, 'busy': [], 'check': []})
        code, body, _ = self.ask(port, '/api/standin')
        self.assertEqual((code, json.loads(body)['profile']), (200, '# How the person decides\nsecret'), 'through the API, at this computer')
        for path in ('/talks/memory.md', '//talks/memory.md', '/Talks/memory.md', '/%74alks/memory.md', '/talks', '/talks/', '/talks#x', '/./talks/memory.md',
                     '/jobs/../talks/memory.md', '/standin/profile.md', '/Standin/profile.md', '/%73tandin/profile.md', '/standin/', '/.board-share.json', '/%2eboard-share.json', '/jobs//..//.board-share.json', '/.pairing/ca.key',
                     '/../README.md', '/%2e%2e/README.md', '/..%2fREADME.md', '/jobs/../../README.md', '/jobs/link.txt', '/talk%C5%BF/memory.md', '/x%00y'):
            code, body, _ = self.ask(port, path)
            self.assertEqual(code, 404, path)
            self.assertNotIn(b'secret', body)
        code, _, heads = self.ask(port, '/jobs/001-a-change/request.md')
        self.assertEqual((code, heads.get('Content-Security-Policy')), (200, 'sandbox'))
        self.assertEqual(self.ask(port, '/board.json')[0], 200)
        # a decision: only from the board's own page, with its key, as JSON, addressed to this computer
        o, do = {'Origin': f'http://127.0.0.1:{port}'}, {'do': 'todo-add', 'text': 'One more'}
        key = {'X-Factory': s['key']}
        self.assertEqual(self.ask(port, '/api/do', 'POST', do, key)[0], 403)
        self.assertEqual(self.ask(port, '/api/do', 'POST', do, o)[0], 403)
        self.assertEqual(self.ask(port, '/api/do', 'POST', do, {**o, 'X-Factory': 'wrong'})[0], 403)
        self.assertEqual(self.ask(port, '/api/do', 'POST', do, {**key, 'Origin': 'http://evil.example'})[0], 403)
        self.assertEqual(self.ask(port, '/api/do', 'POST', do, {**key, 'Origin': f'http://127.0.0.1:{port + 1}'})[0], 403)      # another project's board
        self.assertEqual(self.ask(port, '/api/do', 'POST', do, {**key, 'Host': f'evil.example:{port}', 'Origin': f'http://evil.example:{port}'})[0], 403)
        self.assertEqual(self.ask(port, '/api/do', 'POST', do, {**key, **o, 'Content-Type': 'text/plain'})[0], 415)
        self.assertEqual(self.ask(port, '/api/state', headers={'Host': f'evil.example:{port}'})[0], 403)
        self.assertEqual(self.ask(port, '/api/do', 'POST', do, {**key, **o})[0], 200)
        self.assertIn('One more', p.f('backlog'))
        self.assertEqual(self.ask(port, '/api/do', 'POST', {'do': 'rebuild'}, {**key, **o})[0], 409)
        self.assertEqual(self.ask(port, '/api/do', 'POST', {'do': 'hold', 'job': '../../x'}, {**key, **o})[0], 409)
        self.assertEqual(self.ask(port, '/api/doing?job=001-a-change%0a')[0], 400)
        self.assertEqual(self.ask(port, '/api/do', 'POST', {'do': 'hold', 'job': '001-a-change'}, {**key, **o})[0], 200)
        self.assertTrue(p.job('001').get('paused'))
        self.assertFalse((p.tmp / 'claude-was-run').exists())

    def test_this_computer_only_unless_shared(self):
        p = self.project({'port': free_port()})
        port = self.serve(p)
        s = json.loads(self.ask(port, '/api/state')[1])
        self.assertEqual((s['shared'], s['can_rebuild'], s['base'], s['name'], s['rebuild_name']), (False, False, 'main', 'my-project', 'the app'))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            try:
                u.connect(('10.255.255.255', 1))
                lan = u.getsockname()[0]
            except OSError:
                lan = '127.0.0.1'
        if not lan.startswith('127.'):
            with self.assertRaises(OSError):
                socket.create_connection((lan, port), timeout=3).close()
        (p.dir / 'factory' / 'config.json').write_text(json.dumps({'port': port}))
        self.assertIn('the board is up', p.f('doctor'))
        other = self.project({'port': port, 'name': 'Other'})
        self.assertIn('by the board of my-project', other.f('doctor', ok=False))

    def test_test_needs_a_port_of_its_own(self):
        p = self.project({'port': 8799})
        for a in ([], ['--port', '8799']):
            r = subprocess.run([sys.executable, str(p.dir / 'factory' / 'serve.py'), '--test', *a], capture_output=True, text=True, env=p.env)
            self.assertIn('port of its own', r.stderr)
        r = subprocess.run([sys.executable, str(p.dir / 'factory' / 'serve.py'), '--share', '--local'], capture_output=True, text=True, env=p.env)
        self.assertNotEqual(r.returncode, 0)

    def test_another_device(self):
        """The server as another device meets it, without listening on the network: every request is taken as not from here."""
        p = self.project()
        out = p.py('''
            import functools, http.client, http.server, json, socket, threading, time
            import factory as F, serve as S
            S.LOCAL = False
            on = {'id': '10.0.0.1 aa:bb:cc:dd:ee:ff', 'net': '127.0.0.0/8', 'iface': 'x', 'hotspot': False}
            net = {'at': 0, 'ips': [], 'names': set(), 'name': '', 'on': None}
            S.network = lambda: net
            S.Board.here = lambda self: False
            server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(S.Board, directory=str(F.HOME)))
            S.PORT = port = server.server_address[1]
            threading.Thread(target=server.serve_forever, daemon=True).start()
            def ask(method, path, body=None, **h):
                s = socket.create_connection(('127.0.0.1', port), timeout=10)
                data = json.dumps(body).encode() if body is not None else b''
                head = {'Host': f'127.0.0.1:{port}', 'Content-Length': str(len(data)), 'Content-Type': 'application/json', 'Origin': f'http://127.0.0.1:{port}', **h}
                s.sendall(f"{method} {path} HTTP/1.0\\r\\n".encode() + ''.join(f"{k}: {v}\\r\\n" for k, v in head.items()).encode() + b"\\r\\n" + data)
                got = b''
                try:
                    while True:
                        x = s.recv(65536)
                        if not x:
                            break
                        got += x
                except ConnectionResetError:
                    pass
                s.close()
                return got.decode('utf-8', 'replace')
            out = {}
            out['unknown network'] = [ask(m, '/dashboard.html') for m in ('GET', 'HEAD', 'OPTIONS', 'NONSENSE')] + [ask('POST', '/api/signin', {'code': S.share()['code']})]
            net['on'] = on
            out['not trusted'] = ask('GET', '/dashboard.html')
            S.keep_nets([{'id': on['id'], 'name': 'Home', 'at': F.now()}])
            out['trusted'] = [ask('GET', x).split('\\r\\n')[0:] for x in ('/dashboard.html', '/api/state', '/board.json')]
            out['wrong'] = ask('POST', '/api/signin', {'code': 'nope'})
            out['in'] = ask('POST', '/api/signin', {'code': S.share()['code'].lower()})
            ticket = out['in'].split('Set-Cookie: ')[1].split(';')[0]
            out['ticket'] = ticket.split('=')[0]
            out['state'] = json.loads(ask('GET', '/api/state', Cookie=ticket).split('\\r\\n\\r\\n', 1)[1])
            out['other port'] = ask('GET', '/api/state', Cookie=ticket.replace(str(port), '1234')).split('\\r\\n')[0]
            out['here only'] = [ask('POST', '/api/do', {'do': d, 'text': 'abcdefgh'}, Cookie=ticket, **{'X-Factory': S.KEY}).split('\\r\\n')[0] for d in ('new-code', 'passcode', 'trust', 'forget', 'unpair')]
            for _ in range(9):
                last = ask('POST', '/api/signin', {'code': 'nope'})
            out['limited'] = last.split('\\r\\n')[0]
            out['cookies'] = [S.session_cookie(), S.device_cookie()]
            out['port'] = port
            print(json.dumps(out))''')
        self.assertEqual(out['unknown network'], [''] * 5)
        self.assertEqual(out['not trusted'], '')
        self.assertIn('302', out['trusted'][0][0])
        self.assertTrue(any(l == 'Location: /signin.html' for l in out['trusted'][0]))
        self.assertIn('401', out['trusted'][1][0])
        self.assertIn('401', out['trusted'][2][0])
        self.assertIn('401', out['wrong'])
        self.assertEqual(out['cookies'], [f"factory_board_{out['port']}", f"factory_device_{out['port']}"])
        self.assertEqual(out['ticket'], f"factory_board_{out['port']}")
        self.assertIn('HttpOnly; SameSite=Strict', out['in'])
        self.assertTrue(out['state']['shared'] and out['state']['away'])
        self.assertNotIn('share', out['state'])               # the code and the networks are told at the computer itself only
        self.assertIn('401', out['other port'])
        for line in out['here only']:
            self.assertIn('403', line)
        self.assertIn('429', out['limited'])

    def test_which_network_on_linux_and_macos(self):
        p = self.project()
        out = p.py('''
            import json, subprocess, sys, types
            import serve as S
            said, out = {}, []
            S.subprocess = types.SimpleNamespace(run=lambda a, **k: types.SimpleNamespace(stdout=said.get(a[0] + ' ' + (a[2] if a[0] == 'ip' and a[2] != '-o' else a[3] if a[0] == 'ip' else ''), '')),
                                                 SubprocessError=subprocess.SubprocessError)
            def at(platform, **k):
                said.clear()
                said.update(k)
                S.sys = types.SimpleNamespace(platform=platform)
                out.append(S.where())
            good = {'ip route': 'default via 192.168.1.1 dev wlan0 proto dhcp metric 600\\n', 'ip addr': '3: wlan0    inet 192.168.1.23/24 brd 192.168.1.255 scope global wlan0\\n',
                    'ip neigh': '192.168.1.1 dev wlan0 lladdr AA:bb:cc:dd:ee:0f REACHABLE\\n'}
            at('linux', **good)
            at('linux', **{**good, 'ip neigh': '192.168.1.1 dev wlan0  FAILED\\n'})
            at('linux', **{**good, 'ip route': ''})
            at('linux', **{**good, 'ip neigh': '192.168.1.1 dev wlan0 lladdr 00:00:00:00:00:00 NOARP\\n'})
            at('linux', **{**good, 'ip addr': '3: wlan0    inet 8.8.8.8/24 scope global wlan0\\n'})
            mac = {'route ': '   gateway: 192.168.1.1\\n  interface: en0\\n', 'ifconfig ': 'inet 192.168.1.23 netmask 0xffffff00 broadcast 192.168.1.255\\n', 'arp ': '? (192.168.1.1) at a:bb:cc:dd:ee:f on en0 ifscope [ethernet]\\n'}
            at('darwin', **mac)
            at('darwin', **{**mac, 'arp ': '? (192.168.1.1) at (incomplete) on en0\\n'})
            def none(a, **k):
                raise FileNotFoundError(a[0])
            S.subprocess.run = none
            at('linux')
            print(json.dumps(out))''')
        self.assertEqual(out[0], {'id': '192.168.1.1 aa:bb:cc:dd:ee:0f', 'net': '192.168.1.0/24', 'iface': 'wlan0', 'hotspot': False})
        self.assertEqual(out[1:5], [None] * 4)
        self.assertEqual(out[5]['id'], '192.168.1.1 0a:bb:cc:dd:ee:0f')
        self.assertEqual(out[6:], [None, None])

    def test_pairing_is_each_projects_own(self):
        a, b = self.project({'name': 'Same "name"\n[x]'}), self.project({'name': 'Same "name"\n[x]'})
        got = [p.py('''
            import json, plistlib, pairing as P
            if not P.ready():
                print('null')
            else:
                token, serial = P.pair('My phone', '2030-01-01T00:00:00Z')
                profile, _ = P.take(token)
                x = plistlib.loads(profile)
                print(json.dumps([P.NAME, P.WHOSE, x['PayloadIdentifier'], [c['PayloadIdentifier'] for c in x['PayloadContent']], P.take(token) is None,
                                  P.context(['localhost'], ['127.0.0.1']) is not None, oct(P.DIR.stat().st_mode & 0o777)]))''') for p in (a, b)]
        if got[0] is None:
            self.skipTest('no openssl here')
        self.assertNotEqual(got[0][1], got[1][1])
        self.assertNotEqual(got[0][2].split('.')[:3], got[1][2].split('.')[:3])
        self.assertEqual((got[0][0], got[0][4], got[0][5], got[0][6]), ('Same name x board', True, True, '0o700'))
        off = a.py('import json, pairing as P\nP.OPENSSL = ""\nprint(json.dumps([P.ready(), P.context([], []) is None]))')
        self.assertEqual(off, [False, True])

    def test_a_session_is_started_with_the_runner(self):
        p = self.started({'port': free_port()})
        port = self.serve(p)
        s = json.loads(self.ask(port, '/api/state')[1])
        self.assertTrue(s['claude'])
        code, body, _ = self.ask(port, '/api/do', 'POST', {'do': 'new', 'text': 'Do $(touch x) "this"'}, {'Origin': f'http://127.0.0.1:{port}', 'X-Factory': s['key']})
        self.assertEqual(code, 200, body)
        for _ in range(50):
            if (p.tmp / 'claude-was-run').exists():
                break
            time.sleep(0.1)
        self.assertEqual((p.tmp / 'claude-was-run').read_text().splitlines()[0],
                         '-p /factory --unattended new Do $(touch x) "this" --permission-mode auto --model sonnet --effort medium')


if __name__ == '__main__':
    unittest.main()
