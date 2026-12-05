# Changelog

## Unreleased

- The board's time for the last checks before a merge counts down from when they started, for the job that has the
  merge turn and for those behind it, and is taken from the newest ten such runs, so checks made faster are followed. A
  job behind one that changes the same code files has its builder's catch-up counted ahead, and says so.
- Quinn stands in for the person on intake's questions: where their own earlier words (answers on the board, talks,
  decisions the project's records name as theirs) settle every question, Quinn answers for them and the job goes on,
  to be checked under *Quinn for you* (*That's right*, or their own answer: before the build it goes back to intake);
  otherwise the job waits for them with Quinn's suggestion. It learns only from what they answer, agree to and
  overrule, and keeps a profile of how they decide. config.json `standin`; `factory.py agree`, `overrule`,
  `answer --quinn`.
- A job whose session ended with the job still on the line is started again by the board a minute later; ended so at the
  same step three times running, it waits for you, with a notice. A builder waits for its own checks with
  `factory.py await <pid>` instead of ending its turn on them. After the computer has been off, a session's old process
  number given to another program no longer counts as the session at work (macOS and Linux).

## 0.1.1

Released under GPL-3.0. Every command the installer prints is the whole address, never a bare name npm could be asked for.
A protected file is recognised however its name is spelled.

## 0.1.0

The first version that isn't one project's own: an installer (`npx`, or a Claude Code plugin), checks written from what is
found in the project, `factory/project.md` for what every agent should know of it, any base branch, a port and cookies per
project, the board for this computer only until shared, macOS and Linux.
