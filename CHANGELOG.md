# Changelog

## 0.1.0 (2026-12-08)

First release. A rewrite of [forjd/better-writing](https://github.com/forjd/better-writing) from scratch.

- `SKILL.md` gives the goal, the reasons, and the completion check, and leaves the method to the model. Six modes, from proofread to review, with the lightest one chosen by default.
- A catalogue of 70 patterns in eight families, each with a stable ID, a fix, and when to leave it alone.
- Genre cards for 14 genres, and a guide to voice matching, drafting from notes, and fact safety.
- `bluepencil.py`: `scan` for artefacts, pattern hits, clusters, and rhythm notes; `compare` for facts dropped or added and voice drift; `profile` for a writer's voice. Thresholds set against 306,000 words of public-domain prose.
- Fourteen eval fixtures with reference answers, a checker, a runner that installs the skill as a Claude Code plugin, and an invented-claims judge.
