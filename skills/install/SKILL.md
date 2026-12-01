---
name: install
description: Installs the software factory (factory-floor) into the project open in this session, or brings an installed one up to date. Use when the person asks to install, set up, update or remove the factory in a project.
---

# Install the factory

This plugin carries the factory; it is installed **into** a project, because it keeps that project's jobs, settings and
checks beside its code. The command is `bin/factory-floor.mjs`, two folders above this skill's own folder (the "Base
directory for this skill" line gives it). Call it `FF`, written out in full each time, quoted.

1. `node "FF" init --dry-run` from the project's folder. Show the person what it found: the name, the branch everything
   merges into, the board's port. If it stops, say why in plain words and stop too: never move or delete what it names.
2. On their yes: `node "FF" init` (with `--name`, `--base` or `--port` where they want another).
   Already installed: `node "FF" update --dry-run`, then `node "FF" update`. To take it out: `node "FF" remove --dry-run`
   first, and only on their yes `remove`.
3. Then read `.claude/skills/factory-setup/SKILL.md` in the project and do what it says: that is what fits it to the project.
   (A skill installed in this session may not be offered as a command until the next one.)

Never commit without being asked.
