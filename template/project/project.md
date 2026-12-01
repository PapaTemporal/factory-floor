# {{name}}, for the factory

<!-- FACTORY-PLACEHOLDER: run /factory-setup in Claude Code to fill this in, or write it yourself and take this line out -->

Every agent of the factory reads this first. Keep it short and true: what isn't here, they work out from the code or guess.

## What it is

One or two sentences: what {{name}} does, and for whom.

## Who uses it

Each kind of person (or program) that meets it: who they are, what they are in the middle of, on what device. Which of
them are not trusted.

## How it is made

{{parts}}

Where things are, in a line each: the folders that matter and what each holds.

## How it is run and checked

- A fresh checkout is ready after: …
- Run it (a spare port, throwaway data): …
- One test file: …
- Everything: `factory/checks.sh` is what the factory runs.

## Rules

What every change here must keep to (how people's words are written, where settings live, what must have a test, what is
documented and where).

## Look

Where the colours, fonts, spacing and shared components live, and what the look is. (Leave out if it has no screens.)

## Security

Who may do what and where that is enforced; what personal data there is; what leaves the computer.

## What is hard here

Parts where a wrong guess is costly and no test would show it.

## Always ask a person

What must never be merged without someone looking.

## Leave alone

Data, accounts, services and files a job must never touch.
