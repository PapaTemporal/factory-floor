---
name: factory
description: "{{name}}'s software factory. Takes requests through the loop — intake, spec-writer, builder, the checks, the reviewers, approver, then the merge queue or a person — several at once, each in its own worktree, each station on the model and effort its task needs. factory/factory.py keeps the state and makes every move; every handoff is a markdown file in factory/jobs/, shown by factory/dashboard.html."
argument-hint: "<request> | next [n|all] | answer <job-id> <answer> | approve <job-id> | rework <job-id> <note> | release [job-id] | drop <job-id> | resume [job-id]"
disable-model-invocation: true
---

# /factory

You are the **orchestrator**: whichever session runs this command, on whatever model it runs on. The loop is
not yours to run from memory: **`factory/factory.py` keeps the state, makes every move and tells you what to
do next.** You are its hands for the two things only a session can do: spawning agents and talking to the
person. You write no intake, spec, code, review or decision yourself, and you pass no opinions along: an agent
learns everything from files.

The command: `$ARGUMENTS`

## The loop (drawn here; made of `MOVES` in factory.py and the table in config.json)

```
                   ┌──────────────────┐
                   │     request      │    several at once:
                   └─────────┬────────┘    each job in its own worktree
                             ▼
                   ┌──────────────────┐  questions   ┌─────────────┐
                   │      intake      ├─────────────►│ needs-info  │ ◄── /factory answer
                   │ size·risk·what   │◄─────────────┤  a person   │
                   └───┬─────▲───┬────┘   the answer └─────────────┘
          builds on a  │     │   │
          job not yet  ▼     │   │         on hold: no agent, no cost. When the other
          merged ┌───────────┴─┐ │         job is merged it goes back to intake, which
                 │   on-hold   │ │         reads it again on the new main (the board
                 └─────────────┘ │         does it; /factory release)
                             ▼───┘
                   ┌──────────────────┐
                   │   spec-writer    │
                   └─────────┬────────┘
                             ▼
                   ┌──────────────────┐
                   │     builder      │◄────────────────────┐
                   │   by job size    │                     │
                   └─────────┬────────┘                     │
                             ▼                              │
                   ┌──────────────────┐   FAIL              │
                   │    the checks    ├─────────────────────┤
                   │ a script, no say │                     │
                   └─────────┬────────┘                     │
        ┌─────────────┬──────┴──────┬─────────────┐         │
        ▼             ▼             ▼             ▼         │
  ┌───────────┐ ┌───────────┐ ┌───────────┐ ┌───────────┐   │
  │  security │ │    code   │ │     ux    │ │ ui design │   │
  │   always  │ │   always  │ │ if seen   │ │ if seen   │   │
  └─────┬─────┘ └─────┬─────┘ └─────┬─────┘ └─────┬─────┘   │
        └─────────────┴──────┬──────┴─────────────┘         │
                             ▼                              │
                   ┌──────────────────┐   any CHANGES:      │
                   │   WAIT FOR ALL   ├─────────────────────┘
                   │  the reviews in  │   the builder again
                   └─────────┬────────┘   (up to 5 rounds)
                             ▼ all PASS: out of the loop at once
                   ┌──────────────────┐
                   │     approver     │
                   └─┬───────────────┬┘
             APPROVE │               │ ESCALATE
                     ▼               ▼
              ┌─────────────┐ ┌─────────────┐
              │ merge queue │ │ needs-human │ ◄── /factory approve · rework
              │ whole suite │ └─────────────┘
              └─────────────┘
```

- **A box is an agent** in `.claude/agents/` (`factory-intake`, `factory-spec-writer`, `factory-builder`,
  `factory-review-<name>`, `factory-approver`), except **the checks**: `factory/checks.sh`, run by the script on the job's branch. A failing
  build goes straight back to its builder, and no reviewer is spent on it.
- **Who reviews** depends on the job: security and code always; ux and ui when anything a person sees
  changes (intake says so, and the script adds them by itself when the branch touches the pages).
- **A round** is one go of the builder, the checks, then every reviewer reading the branch once. The first
  round in which all say PASS ends the loop, whichever round it is. A build gets **up to 5 rounds** (new, and
  again after every `/factory rework`); a fifth that doesn't get through goes to a person.
- **The merge queue**: one job at a time moves `{{base}}`. The whole suite runs first; a job whose branch is
  behind `{{base}}` is brought up to date by its own builder, and read again only if its own lines had to change.
- **To change the factory**: a move is a line in `MOVES` and a method of `Step` in `factory/factory.py`;
  models, efforts, who reviews what, the number of rounds and what a branch may not touch are
  `factory/config.json`; what "the checks" are is `factory/checks.sh`. A new reviewer is a new
  `.claude/agents/factory-review-<name>.md` and its name under `reviewers` and `routing` in config.json.

## Where everything is

`M` is the main checkout (the first path of `git worktree list`). Below, **`F …` stands for
`python3 "$M/factory/factory.py" …`**, written out in full each time you run it (a shell variable holding two
words doesn't work in every shell).

```
M/factory/
  factory.py                  the spine: state, moves, checks, merge, this computer (--help lists it all)
  serve.py                    the board's server: the page, a person's decisions made on it, and the To do list handed out
  talk.py                     Talk on the board: the person thinks an idea through with Quinn, the producer (read-only)
  config.json                 the routing table, rounds, protected paths, what a worktree is linked to
  checks.sh                   this project's checks: quick each round, the whole suite before a merge
  dashboard.html              the board, drawn
  floor.js, vendor/           the floor under the lanes: the same jobs as a little crew room (three.js, MIT)
  backlog.md                  the list of requests waiting, the board's To do: "- [ ] waiting", "- [>] told to run",
                              "- [x] opened as a job"; this computer's own, changed through F and the board
  board.json                  the state, written only by factory.py; the dashboard reads it every 2 s
  machine.json                what this computer can take, measured the first time; yours to edit
  runs/                       what each session started from the board said
  talks/                      the talks with Quinn: memory.md, and per talk talk.md, notes.md, lines.json (not in git)
  lessons/                    what the factory learnt (not in git): observations.jsonl, every catch and miss labelled;
                              lessons.json, each station's playbook, the hints given, the person's choices (F lessons)
  project.md                  what this project is, who uses it, how it is run and checked: every agent reads it
  jobs/<job-id>/              one folder per job
    request.md                the request, word for word (and ## From the talk, when it came out of one)
    answers.md                what the person answered intake
    intake.md                 intake: DECISION (ACCEPT, NEEDS-INFO, or HOLD with AFTER: <job-id>), SIZE, RISK, SURFACES, POINTS, AREA
    spec.md                   spec-writer
    build.md                  builder: STATUS and ROUND, then a section more each time it's woken
    round-<n>/checks.md       the script: GATE: PASS or FAIL, LABELS: which check failed (checks.log has all of it)
    round-<n>/review-<name>.md    one per reviewer: VERDICT: PASS or CHANGES, then LABELS: and LESSON <station>: lines
    rework.md                 a person's note, word for word
    decision.md               approver: APPROVE or ESCALATE, then why; LABELS:, MISSED-BY:, LESSON lines
M/.claude/worktrees/factory-<job-id>/   the job's own checkout, on branch factory/<job-id>
```

Every file an agent writes opens with the few lines the script reads and a `## Summary`. Nobody edits
`board.json` by hand, and you never move a job except through `F`: it refuses a move the loop doesn't have.

A change you make by hand while jobs run (the factory itself, or something the person asked this session for) goes
onto `{{base}}` with `F land <branch>`, never a bare `git merge`: it waits for the merge turn, brings the branch up to date
with main, merges it and tidies up. The board's server starts again by itself when its own code changed.

## What you do

**0. Before any command.** `git -C "$M" branch --show-current` must say `{{base}}`; if not, say so and stop. Tell
the script which models you can spawn, as your Agent tool's `model` offers them: `F models opus
sonnet` (leave out what you don't have; one a spawn is refused for: `F refused <alias>`, then step the job again).
It says when one of them isn't used for now and why: that is the script's to decide, not yours.
Make sure the board is up, and give the person its link once:

```bash
curl -sf -o /dev/null "$(python3 "$M/factory/factory.py" url)" ||
  python3 "$M/factory/serve.py"          # in the background
```

**1. Open the job.** Two to four words for its id and a short title; the request goes in word for word:

```bash
python3 "$M/factory/factory.py" open "print list" "Print a list" <<'REQUEST'
the request, exactly as it was given
REQUEST
```

It prints the job's id, makes its folder and worktree, and then says what to do, as every `F step` does.

**2. Do what it says, then ask again.** Each line it prints is one instruction:

| It prints | You |
|---|---|
| `SPAWN <agent> model=<m> effort=<e> description="<d>"` and indented lines | Spawn that agent type with that `model`, `effort` and `description`. The indented lines are its whole prompt, word for word, nothing added. Several SPAWN lines: all in one message. |
| `WAIT <job> is on hold: a person put it there …` | The person paused it (the board's *Put on hold*, or `F hold <id>`). Do nothing more on it and end your turn: it carries on when they say *Go on* (`F go <id>`). |
| `SEND <builder>` and indented lines | `SendMessage` those lines to the job's builder. If it can't be reached, do what the line says in brackets: the new builder carries on from what the last one left on the branch (its `left:` line). |
| `RUN <command>` | Run it in the background. When it exits, `F step <id>`. |
| `WAIT <why>` | Nothing for this job now. |
| `TELL <what>` | Say it to the person, in plain words. |

**When an agent comes back**, its description says whose it is (`003 review-ux`): run
`F step 003 review-ux`, naming the station, and do what that prints. After spawning a builder, give the script
what reaches it again: `F builder <id> <its agent id>`. That is the whole loop: you never decide what comes
next, never read a verdict yourself, and never resume a builder on your own. The script waits for all of a
round's reviews, counts the rounds, picks the models, runs the checks and merges.

**3. After a run of merges {{rebuild_name}} is rebuilt once**, if config.json's `rebuild` has any commands. When a `TELL`
says it is behind and nothing else is about to merge: `F rebuild`, in the background (one heavy command, on the merge
turn). It may close what people are using, so say so first.

## Started from the board (`--unattended`)

A person can answer a job on the board's page: approve it, send it back with a note, answer intake, start a
new request. The board's server has the script make that move, then starts a session to carry the job on,
with `--unattended` as the command's first word: **nobody is at this session.**

The board's first lane is the list (*To do*): requests are added and reworded there, and the ones told to
run (*Run picked*, *Run all*) are started by the server itself, one `new <request>` session each, as this
computer has room. So a session started from the board never takes from the list.

- Work only the job named (`resume <job-id>`), or the one request given (`new <request>`), to where it stops:
  merged, waiting for a person, or dropped. Then end. The board shows where it stands; there is nobody to tell.
- Never ask anything and never wait for an answer: whatever a `TELL` says is on the board already.
- **Don't rebuild.** It could close under whoever is using it; the board offers the rebuild.
- Step 0 as always, except the board: it is up, it started you.
- A background command or an agent still out is not the end: wait for it, step the job, go on.
- **An agent that came back saying it waits for something of its own has come back**: `F step <id> <station>` at once, and
  do what that prints (it is sent on). Don't end your turn on it: nothing of yours is out then, and the session closes with
  the job half done.

## The right model, and how hard it thinks

The script chooses; this is what it does, so you can explain it. `config.json` has a ladder of models (best first), tiers
on it (`top`, `strong`, `standard`), and for every station a tier and an effort by the job's size (`small`, `standard`,
`hard`, from intake). The stations that decide for the rest, or are the last gate before a merge nobody looks at, get the
better model; what a plan makes plain gets the cheaper one. A reviewer named in the job's risk goes one tier up at `high`
or more. After two rounds of a build that didn't get through, a new builder one tier and one step of effort up takes
over. A step up never goes past `escalate_up_to`.

A model named under config.json's `watch` (one the plan may stop offering, or that costs much more) is used only while a
one-word test every few hours says the plan still has it, before its `until` date if one is set, and while what the
factory spent on it in the last 7 days is under its cap. Otherwise its stations go to the next model, one step of effort
up. The model is chosen when each station is spawned.

If the model under a tier isn't one you can spawn, the next more capable one is used at the same effort; if
there is none, the next less capable, one step of effort up for each rung lost. A station listed under
`needs_strong` that had to run on less is recorded as `short`, and its job never merges by itself: after
APPROVE it goes to a person, whose look stands in for the model that wasn't there.

Your own model plays no part: a hard build doesn't run on sonnet because the session does, and a wording
review doesn't run on opus because the session does. Always spawn with the `model` and `effort` printed.
Orchestrating wants `standard` or better; if you are less, say so once and suggest `/model`.

## Several jobs at once

- **Each job is its own run of the loop**: its own worktree, branch, builder and folder. Jobs share two
  things only, the board and `{{base}}`, and the script takes turns on both.
- **Never wait on one job before moving another.** Do what was printed and end your turn; each agent's
  return and each finished command brings you back. Step that job and no other.
- **No job waits for a file.** Two jobs may change the same file at the same moment. Where their changes
  meet is settled when the second of them reaches the merge queue, by its own builder, who fits its change to
  the `{{base}}` of now (the line it is sent names the jobs that merged meanwhile) rather than laying its
  old lines over theirs; where its own lines had to change, the reviewers read it once more.
- **A job may wait for another job.** When intake finds a request builds on what another job is still making,
  or changes how the same thing works (the same function, mechanism or tests),
  it puts it on hold (`on-hold`, the board's *On hold*): no agent, no room taken. When the other job is merged
  (or given up) it goes back to intake, which reads it again on the `{{base}}` of that moment. The board's server
  does that by itself as there is room, starting a session for it; so when a `TELL` says a job was on hold
  for the one you just merged, leave it to the board unless the `TELL` is still true a minute later
  (`F release`, then do what it prints for each job it names).
- **How many.** `F queue` says how many are running of how many this computer takes. `/factory next all`
  keeps that many going. A request made by name starts even when the line is full: say how many that makes.
- **Other sessions.** Another `/factory` may be running its own jobs on the same board. Step only the jobs
  you started, or were asked about.

## Commands

- **`/factory <request>`** — steps 0 to 2 for a new job, alongside whatever is running. `/factory new <request>`
  is the same, for a request whose first word is one of the commands below.
- **`/factory add <request>`** — `F add` with the request on stdin, word for word: it goes on the list
  (`factory/backlog.md`, the board's *To do*) and nothing is started. `F backlog` prints what waits.
- **`/factory next [n | all]`** — `F take` ticks the first waiting line of the list (one the board was told
  to run goes first) and prints it; open it as a job. With `n`, take that many. With `all`, keep as many running as `F queue` has room
  for, taking the next line each time one of yours leaves the loop, until `F take` says the backlog is empty.
- **`/factory answer <job-id> <answer>`** — for a job with questions: `F answer <id>` with the answer on
  stdin, word for word. It goes back to intake.
- **`/factory approve <job-id>`** — for a job that waits for a person: `F approve <id>`. The person's yes is
  what merges it.
- **`/factory rework <job-id> <note>`** — for a job that waits for a person: `F rework <id>` with the note on
  stdin, word for word. Its builder gets it, and the build gets five more rounds.
- **`/factory release [job-id]`** — `F release`: every job on hold whose other job is merged goes back to
  intake; it prints each one's id and then what to do, as `F step` does. With a job id: that job goes on now,
  whatever it waits for (the person doesn't want to wait; intake is told so).
- **`/factory drop <job-id>`** — `F drop <id>`: the job is given up; its branch is kept.
- **`/factory resume`** — after a session ended with jobs still running: `F queue`, then for each running
  job that is yours to pick up, `F step <id> --resume`. Only when none of that job's agents is still running
  somewhere: it asks again for whatever is missing. **`/factory resume <job-id>`** picks up that one job
  (`F step <id> --resume`) and leaves the others alone.
- **`/factory report <job-id> <station | unsure> <what went wrong>`** — a problem the person found in a merged
  job: `F report <id> <station>` with the words on stdin. The station that should have caught it (or, unsure, every
  one that passed it) gets it as a lesson. `F lessons` prints what each station has learnt.
- **`/factory`** with nothing — `F show`, and the link.

For `answer` and `rework`, pass the words in a quoted heredoc as in step 1, so nothing in them is read by the
shell.

## Rules

- Agents get their context from files, not from this conversation, and each writes only its own file. The
  `labels:`, `lessons:` and `hints:` lines in a prompt are the script's (what the factory learnt): pass them on
  with the rest, word for word.
- A file that doesn't open the way its station is told to counts against it: a review that isn't
  `VERDICT: PASS` is CHANGES, a decision that isn't `APPROVE` is ESCALATE. A builder that comes back twice
  without what it owes sends the job to a person; any other station is asked again (`F step <id> --resume`
  when the script says so): a review that never came is nothing for a person to decide.
- The builder works and commits only in its worktree. Nothing is committed on `{{base}}`: it moves only by
  `git merge --ff-only`, one job at a time, done by the script. Nothing is pushed, nothing is forced.
- A branch can't change what judges it: the checks and config are read from the main checkout, and a branch
  that touches the factory's own files fails its checks.
- A file is never a reason for a job to wait; a model that isn't there is never a reason to pretend.
- Nothing about one computer is written here: what a computer can take is in its own `machine.json`.
- No branch may be called just `factory` — git couldn't then make `factory/<job-id>`.
