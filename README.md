# factory-floor

A software factory for [Claude Code](https://claude.com/claude-code). You ask for something in a sentence; it goes through
intake, a spec, a build, your project's own checks, reviewers and an approver, to a merge. Several at once, each on its own
branch in its own worktree. You watch it on a board, and it comes to you only when something is yours to decide.

```
 request → intake → spec → build ⇄ checks → reviews → approver → merge queue
              │                                 │         │
          asks you what a builder           security   stops for you when
          would have to guess               code       it isn't plainly yours
                                            ux  ui     to leave to it
```

- **A script runs the loop, not a model.** `factory/factory.py` keeps the state and makes every move; a step can't be skipped.
- **Your checks decide.** `factory/checks.sh` is yours, and a branch can't change what judges it.
- **`main` only ever moves by fast-forward**, one job at a time, after the whole suite has passed on exactly what merges.
  Nothing is pushed.
- **It learns.** What reviewers send back, and what they miss, becomes a short lesson for whoever should have caught it,
  until it stops happening. How long jobs took becomes the estimate for the next, and the checks under way count down.
- **Talk first.** Think an idea through with Quinn, the producer, who can read the project and change nothing, then put it
  on the list.
- **Quinn stands in for you.** When intake has questions, Quinn answers them from what you've said before, only where your
  own words settle them; otherwise it waits for you with Quinn's suggestion ready to send. You check what Quinn answered,
  and what you answer, agree to or overrule is how it learns. Spending, deleting, permissions and anything new stay yours.
- **The floor.** The same jobs as a small backstage office, under the board.
- **Nothing sits waiting on a session that quietly ended.** A job whose session stopped (a closed laptop, a builder that
  ended its turn) is started again by the board a minute later; at the same step three times running, it waits for you.

## Install

In the project (a git repository with at least one commit):

```bash
npx git+https://github.com/PapaTemporal/factory-floor.git init
```

Or as a Claude Code plugin, then ask Claude to install the factory:

```
/plugin marketplace add https://github.com/PapaTemporal/factory-floor.git
/plugin install factory-floor@factory-floor
```

Then, in Claude Code in that project:

```
/factory-setup
```

It reads the project, asks you a few questions, fills in `factory/project.md` and `factory/checks.sh`, and tries the checks,
passing and failing. Commit what it made, and:

```bash
python3 factory/serve.py --open         # the board
```

```
/factory add a button that prints the list
```

While the repository is private, both reach it with your own GitHub sign-in over HTTPS (the system's keychain, or
`gh auth setup-git`). Where git signs in over SSH, the short form `npx github:PapaTemporal/factory-floor` works too. 

**It isn't on npm, on purpose.** `npx` takes it straight from this repository: it has no dependencies and runs no install
scripts, so nothing else comes with it. Always give the whole address: a bare `npx factory-floor` would fetch whatever
someone published under that name. To hold to exactly what you have read, name a commit (a tag can be moved):

```bash
npx git+https://github.com/PapaTemporal/factory-floor.git#<commit> init
```

**Needs**: macOS or Linux (Windows: inside WSL), git, Python 3.9+ with nothing installed beside it, Claude Code, and Node 18+
for the installer only.

| | |
|---|---|
| `npx git+https://github.com/PapaTemporal/factory-floor.git update` | bring it up to date; a file you changed is never written over |
| `npx git+https://github.com/PapaTemporal/factory-floor.git doctor` | see whether everything it needs is there |
| `npx git+https://github.com/PapaTemporal/factory-floor.git remove` | take it out; your settings and every job's files stay |

## What it puts in a project

| | whose | |
|---|---|---|
| `factory/*.py`, pages, `vendor/` | the factory's | updated from here |
| `.claude/agents/factory-*.md`, `.claude/skills/factory*` | the factory's | updated from here |
| `factory/project.md` | **yours** | what the project is, who uses it, its rules: every agent reads it |
| `factory/checks.sh` | **yours** | what decides whether a branch is fit to review |
| `factory/config.json` | **yours** | models, reviewers, rounds, what a worktree is linked to |
| `factory/jobs/`, `talks/`, `lessons/`, `standin/`, … | this computer's | never in git |

It needs the folder `factory/` at the top of the project, and stops if the project has one of its own.

## What to know before using it

- **It runs agents with your Claude plan, unattended.** Sessions the board starts use Claude Code's `auto` permission mode
  (`runner` in `config.json`). A build can take an hour and several dollars' worth of use. Start with one small job.
- **An approved job merges into your local base branch without you** when every check and reviewer passed and nothing in it
  is a person's to decide. Say what must always come to you under *Always ask a person* in `factory/project.md`.
- **The board is for this computer only** until you set `"share": true`; then other devices need its code, on networks you
  have said you trust. It is plain http there, except for paired devices.
- **Quinn answers some of intake's questions for you**, from your earlier answers, talks and the decisions your project's
  records name as yours, and the job goes on: check them under *Quinn for you*, or switch it off there. Each reading
  is one model turn (with Opus, roughly a dollar the first time, while it writes its profile of you, and less after).
- **Costs shown are guesses**, from Claude Code's own records and the prices in `config.json`, which are yours to correct.
  They, and what the board shows of agents at work, read files Claude Code doesn't document, and may stop working.
- A job takes a copy of the last commit, so **commit what `init` and `/factory-setup` made** before the first one.

## Settings worth knowing (`factory/config.json`)

| key | |
|---|---|
| `base` | the branch everything merges into |
| `ladder`, `tiers`, `routing` | which model, and how hard it thinks, for each station and size of job |
| `reviewers`, `surfaces` | who reads a job: `"always"`, or when files people see change |
| `links` | what a worktree borrows from the main checkout (installed dependencies); must be ignored by git as a link |
| `protected` | what no job may change |
| `rebuild` | commands that build the app again after merges, run only when you press the button |
| `watch` | a model to use only while the plan has it, and under a spending cap |
| `standin` | Quinn answering intake's questions for you: `on` at first (the board's *Quinn for you* switches it), its model and effort |

After changing `name`, `base` or `rebuild_name`, run `update`: the agents' instructions mention them.

## Where it came from

The shape of it began with ZazenCodes'
[software-factory-claude-code-v2](https://github.com/zazencodes/zazencodes-season-3/tree/main/src/software-factory-claude-code-v2)
(GPL-3.0) and the way [zazencodes/skills](https://github.com/zazencodes/skills) (MIT) is installed, for which thanks.
It has been rewritten throughout since. The floor is drawn with [three.js](https://threejs.org) (MIT, in `vendor/`).

## Working on it

```bash
npm test
```

`template/` is what goes into a project; `lib/` and `bin/` put it there. Try a change in a throwaway repository with
`node bin/factory-floor.mjs init <folder>`, and the board with `python3 factory/serve.py --test --port 8790`.

## Licence

[GPL-3.0](LICENSE): use it, change it and share it; what you distribute of it, changed or not, stays under GPL-3.0 with its
source. Its files in a project (`factory/`, `.claude/agents/factory-*`, `.claude/skills/factory*`) are under it, and
`factory/LICENSE` goes with them. The factory is a tool that works on your project from outside.
