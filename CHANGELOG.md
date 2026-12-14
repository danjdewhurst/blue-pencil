# Changelog

## [0.7.0](https://github.com/danjdewhurst/blue-pencil/compare/v0.6.0...v0.7.0) (2026-12-14)


### Features

* **scan:** include mode and genre guides and halve instruction tokens ([#23](https://github.com/danjdewhurst/blue-pencil/issues/23)) ([6356f2f](https://github.com/danjdewhurst/blue-pencil/commit/6356f2fa6f94bdec871fc70bf8772bbb40b68452))


### Fixes

* **compare:** flag negation changes in contracted verbs ([#25](https://github.com/danjdewhurst/blue-pencil/issues/25)) ([cb2d940](https://github.com/danjdewhurst/blue-pencil/commit/cb2d940e00c93eed5b7850810d1231f75324c262))
* **compare:** preserve names and numbers and expand the eval suite ([#24](https://github.com/danjdewhurst/blue-pencil/issues/24)) ([b359bac](https://github.com/danjdewhurst/blue-pencil/commit/b359bac165cbfb26d3a76c5717824956477a4f62))
* **skill:** halve instruction tokens and preserve edit safeguards ([#21](https://github.com/danjdewhurst/blue-pencil/issues/21)) ([049f130](https://github.com/danjdewhurst/blue-pencil/commit/049f13084f247cc7d43b42baef09a48ebc9c7cb8))

## [0.6.0](https://github.com/danjdewhurst/blue-pencil/compare/v0.5.0...v0.6.0) (2026-12-13)


### Features

* **compare:** flag added or removed negations in matched clauses ([#19](https://github.com/danjdewhurst/blue-pencil/issues/19)) ([0f23897](https://github.com/danjdewhurst/blue-pencil/commit/0f23897aabda33181f1727ee7a441cb4836fda3b))

## [0.5.0](https://github.com/danjdewhurst/blue-pencil/compare/v0.4.0...v0.5.0) (2026-12-12)


### Features

* compare edits across agents and check for changed facts ([#17](https://github.com/danjdewhurst/blue-pencil/issues/17)) ([254a2e3](https://github.com/danjdewhurst/blue-pencil/commit/254a2e32440933d90b87dec75947dfb26541fdf3))

## [0.4.0](https://github.com/danjdewhurst/blue-pencil/compare/v0.3.0...v0.4.0) (2026-12-11)


### Features

* flag quantity changes and measure edit consistency ([#13](https://github.com/danjdewhurst/blue-pencil/issues/13)) ([b90ab05](https://github.com/danjdewhurst/blue-pencil/commit/b90ab057f87bca3f2b4e5d43549be61118209281))

## [0.3.0](https://github.com/danjdewhurst/blue-pencil/compare/v0.2.2...v0.3.0) (2026-12-10)


### Features

* add Codex, Cursor and Gemini plugin manifests ([#11](https://github.com/danjdewhurst/blue-pencil/issues/11)) ([fca5206](https://github.com/danjdewhurst/blue-pencil/commit/fca5206540887ef22d91566954cbfb9f08f7c97a))

## [0.2.2](https://github.com/danjdewhurst/blue-pencil/compare/v0.2.1...v0.2.2) (2026-12-10)


### Fixes

* **compare:** catch changed months, units, and heading names ([#9](https://github.com/danjdewhurst/blue-pencil/issues/9)) ([5065b60](https://github.com/danjdewhurst/blue-pencil/commit/5065b60f3b2a4f58c786703611691c8c68911761))
* **evals:** close check gaps that let wrong edits pass ([#7](https://github.com/danjdewhurst/blue-pencil/issues/7)) ([11a167f](https://github.com/danjdewhurst/blue-pencil/commit/11a167f3eb903fdb21cc5e2d0ed1e8bd6d0d3c01))
* **scan:** remove quadratic slowdowns and fix rule misses ([#8](https://github.com/danjdewhurst/blue-pencil/issues/8)) ([9f18a2f](https://github.com/danjdewhurst/blue-pencil/commit/9f18a2fcb389818bae953bb298cffa9fb053905b))
* **skill:** resolve conflicting rules and wrong README claims ([#5](https://github.com/danjdewhurst/blue-pencil/issues/5)) ([c57bfbb](https://github.com/danjdewhurst/blue-pencil/commit/c57bfbb5bb762083764c56cb17be9337c5529a86))

## [0.2.1](https://github.com/danjdewhurst/blue-pencil/compare/v0.2.0...v0.2.1) (2026-12-09)


### Fixes

* close fact-check, scan and eval gaps found in a repo review ([#3](https://github.com/danjdewhurst/blue-pencil/issues/3)) ([d0df4a4](https://github.com/danjdewhurst/blue-pencil/commit/d0df4a4591d82f1e8415b064ea12eea41aac26ee))

## [0.2.0](https://github.com/danjdewhurst/blue-pencil/compare/v0.1.0...v0.2.0) (2026-12-09)


### Features

* add release automation, conventional commits, and brand assets ([#1](https://github.com/danjdewhurst/blue-pencil/issues/1)) ([ac118d2](https://github.com/danjdewhurst/blue-pencil/commit/ac118d2d2c8a8676c3073c8cc34b2f9354a8b220))

## 0.1.0 (2026-12-08)

First release. A rewrite of [forjd/better-writing](https://github.com/forjd/better-writing) from scratch.

- `SKILL.md` gives the goal, the reasons, and the completion check, and leaves the method to the model. Six modes, from proofread to review, with the lightest one chosen by default.
- A catalogue of 70 patterns in eight families, each with a stable ID, a fix, and when to leave it alone.
- Genre cards for 14 genres, and a guide to voice matching, drafting from notes, and fact safety.
- `bluepencil.py`: `scan` for artefacts, pattern hits, clusters, and rhythm notes; `compare` for facts dropped or added and voice drift; `profile` for a writer's voice. Thresholds set against 306,000 words of public-domain prose.
- Fourteen eval fixtures with reference answers, a checker, a runner that installs the skill as a Claude Code plugin, and an invented-claims judge.
