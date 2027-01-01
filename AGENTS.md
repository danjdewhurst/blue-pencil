# Working on Blue Pencil

The instructions in [SKILL.md](skills/blue-pencil/SKILL.md) are for the installed
editor. Only `skills/blue-pencil/` ships in the skill zip. Keep development tools
and test data outside it. The CLI supports Python 3.9 and uses the standard library.

## Find the right test

Run commands from the repository root. Plain `python3 -m unittest` finds no tests.
Use `python3 scripts/test.py -k test_closed_pipe` to run one case. Replace
`test_closed_pipe` with a substring from a module, class or method name.

| Change | Start with |
| --- | --- |
| Scan, profile or CLI | `-k test_scan` |
| Meaning changes between drafts | `-k test_compare`. Include a pair that should pass unchanged and a pair that should trigger a warning. If you add or change a warning, update [docs/compare.md](docs/compare.md). |
| Skill, references, docs, manifests or workflows | `-k test_repo` |
| Fixture or reference answer | `python3 evals/check.py --all evals/examples` and `-k test_fixture_facts -k test_evals` |
| Fixture checker | `-k test_evals` |
| Model runner or blind ballots | `-k test_runners -k test_evals` |
| Calibration | `-k test_calibrate` |

## Before a PR

Run `python3 scripts/check.py` for the offline checks. For speed or scaling
changes, also run `python3 scripts/test.py -v` on a quiet machine with
`BLUE_PENCIL_STRESS` unset. The quick run skips the timing ratio.

See [CONTRIBUTING.md](CONTRIBUTING.md) for pattern IDs, genre keys and release
rules. Rule or threshold changes need calibration, which downloads books on
first use. Skill or reference edits need affected [model evals](evals/README.md).
Those call a signed-in model and judge. Report any checks you could not run.
Keep version and changelog edits for release-please.
