# Changelog

## [0.7.1](https://github.com/danjdewhurst/blue-pencil/compare/v0.7.0...v0.7.1) (2027-01-01)


### Fixes

* catch missed fact changes in compare and skipped text in scan ([#41](https://github.com/danjdewhurst/blue-pencil/issues/41)) ([083b428](https://github.com/danjdewhurst/blue-pencil/commit/083b42846f848870d191df6062162c2763f8bdd8))
* tell agents to act on every compare warning ([#42](https://github.com/danjdewhurst/blue-pencil/issues/42)) ([7ba8029](https://github.com/danjdewhurst/blue-pencil/commit/7ba8029ec9ab21c5334516e18052f902a35c42ac))

## [0.7.0](https://github.com/danjdewhurst/blue-pencil/compare/v0.6.0...v0.7.0) (2026-12-26)


### Features

* **compare:** flag changed links, currencies, nouns and subjects ([#33](https://github.com/danjdewhurst/blue-pencil/issues/33)) ([e734404](https://github.com/danjdewhurst/blue-pencil/commit/e7344044a6d83edbd2ea8abbf3b3e8a125a58eb1))
* **compare:** flag changes between before and after a date ([#29](https://github.com/danjdewhurst/blue-pencil/issues/29)) ([602115a](https://github.com/danjdewhurst/blue-pencil/commit/602115a1acbe2c4ef22e37128ba1301a52e5e034))
* **compare:** flag changes between if and unless ([#32](https://github.com/danjdewhurst/blue-pencil/issues/32)) ([952cf31](https://github.com/danjdewhurst/blue-pencil/commit/952cf31aa2da42be4f9aaa1680c5843e02551977))
* **compare:** flag changes between must and should ([#28](https://github.com/danjdewhurst/blue-pencil/issues/28)) ([ccd50b9](https://github.com/danjdewhurst/blue-pencil/commit/ccd50b9abde999e580f59cc07a3e4568f3e3e56f))
* **compare:** flag changes between only if and if ([#37](https://github.com/danjdewhurst/blue-pencil/issues/37)) ([8b2edb4](https://github.com/danjdewhurst/blue-pencil/commit/8b2edb437e4a9eb438e9df1dc27e421458e5e373))
* **compare:** flag changes between possible and certain claims ([#35](https://github.com/danjdewhurst/blue-pencil/issues/35)) ([c03e1bf](https://github.com/danjdewhurst/blue-pencil/commit/c03e1bf41654e0b5363c1a7ce29d1487a351a37b))
* **compare:** flag lost or added negation after pronouns ([#30](https://github.com/danjdewhurst/blue-pencil/issues/30)) ([78acb37](https://github.com/danjdewhurst/blue-pencil/commit/78acb37a3896cb83515af10ad0b922a8e6fd3738))
* **scan:** include mode and genre guides and halve instruction tokens ([#23](https://github.com/danjdewhurst/blue-pencil/issues/23)) ([6356f2f](https://github.com/danjdewhurst/blue-pencil/commit/6356f2fa6f94bdec871fc70bf8772bbb40b68452))


### Fixes

* **compare:** flag negation changes in contracted verbs ([#25](https://github.com/danjdewhurst/blue-pencil/issues/25)) ([cb2d940](https://github.com/danjdewhurst/blue-pencil/commit/cb2d940e00c93eed5b7850810d1231f75324c262))
* **compare:** flag reversals of direct instructions ([#27](https://github.com/danjdewhurst/blue-pencil/issues/27)) ([3c95e9d](https://github.com/danjdewhurst/blue-pencil/commit/3c95e9dd9d11e7f1b0a7b6aa7bf83daf92eea7e6))
* **compare:** preserve names and numbers and expand the eval suite ([#24](https://github.com/danjdewhurst/blue-pencil/issues/24)) ([b359bac](https://github.com/danjdewhurst/blue-pencil/commit/b359bac165cbfb26d3a76c5717824956477a4f62))
* **skill:** halve instruction tokens and preserve edit safeguards ([#21](https://github.com/danjdewhurst/blue-pencil/issues/21)) ([049f130](https://github.com/danjdewhurst/blue-pencil/commit/049f13084f247cc7d43b42baef09a48ebc9c7cb8))


### Performance

* reuse scan results and parallelize calibration and tests ([#31](https://github.com/danjdewhurst/blue-pencil/issues/31)) ([f1256d8](https://github.com/danjdewhurst/blue-pencil/commit/f1256d83b43ff32b4112685e9f448603c0c27ec8))
* run the full test suite 3 times faster and shorten CI ([#38](https://github.com/danjdewhurst/blue-pencil/issues/38)) ([040767d](https://github.com/danjdewhurst/blue-pencil/commit/040767d2a90c1a2723a4f8e0f6bee2017d7f7add))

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
