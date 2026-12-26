# Contributing

Thanks for helping. The most useful contributions are false-positive reports, new patterns with real examples, and fixtures that catch a failure the current set misses.

## Layout

| Path | What it is |
| --- | --- |
| `skills/blue-pencil/SKILL.md` | The skill: the job, the modes, how to judge, and when the work is done |
| `skills/blue-pencil/references/patterns.md` | The pattern catalogue, with stable IDs |
| `skills/blue-pencil/references/genres.md` | One card per genre: register, common patterns, exemptions |
| `skills/blue-pencil/references/voice.md` | Voice matching, drafting from notes, fact safety |
| `skills/blue-pencil/scripts/bluepencil.py` | The scan, compare, and profile script. Standard library only |
| `evals/` | Fixtures, reference answers, the checker, and the runner |
| `scripts/calibrate.py` | Measures the scan on public-domain human prose |
| `scripts/brand.py` | Rebuilds the logo, banner, and social preview in `assets/` |
| `tests/` | Unit and repository tests |

When a new fixture requires a skill-specific marker that its brief does not mention, exclude it from blind ballots in `evals/blind.py`. Add a test in `tests/test_runners.py` so the marker cannot reveal the group to readers.

## Principles for changes to the skill

- **Give the reason, not just the rule.** Current models follow a rule better when they know why it exists and when it applies. Avoid emphasis words such as MUST and NEVER in capitals; a test rejects them in `SKILL.md`.
- **Keep `SKILL.md` short.** Index each pattern family by its ID range. Put the rules in the references.
- **Keep the guides in sync.** `scan --guide` uses the first word of each genre heading as its key. Keep those keys unique and list them in `SKILL.md`. Reserve `none` for mode rules without a genre card. Keep aliases distinct from card keys.
- **Every pattern says when to leave it alone.** A pattern without false positives is rare.
- **No invented facts in examples.** Examples in the references are written for this project. Do not paste examples from other projects or from Wikipedia.

## Adding or changing a pattern

1. Add the entry to `patterns.md` with the next free ID in its family. IDs never change once released. Match the heading to the scanner rule name when one exists.
2. Extend the family range in the pattern index in `SKILL.md`.
3. If a script can find it reliably, add a rule to `bluepencil.py` and a sample sentence to `SAMPLES` in `tests/test_scan.py`. Prefer multi-word phrases; single words are usually fine on their own.
4. Run `python3 scripts/calibrate.py`. If the new rule fires more than a few times on the human corpus, tighten it or leave it to judgement.

## Commit messages and releases

PR titles follow [Conventional Commits](https://www.conventionalcommits.org), and a check fails the PR if one does not. PRs are squash-merged, so the title becomes the commit message on `main`, and [release-please](https://github.com/googleapis/release-please) reads those messages to choose the next version and write the changelog.

| Type | Use it for | Release |
| --- | --- | --- |
| `feat` | a new pattern, mode, genre card, or script feature | minor |
| `fix` | a false positive, a wrong instruction, a script bug | patch |
| `perf` | a faster script with the same output | patch |
| `revert` | undoing an earlier change; rename GitHub's `Revert "..."` title to `revert: ...` | patch |
| `docs`, `test`, `ci`, `build`, `refactor`, `style`, `chore` | changes that do not alter what the skill does | none |

Add `!` after the type, as in `feat!: rename the modes`, for a change that breaks how people call the skill or read its output. Before 1.0 a breaking change bumps the minor version, as `feat` does, and the changelog marks it as breaking. Do not edit version numbers or `CHANGELOG.md` by hand; the release PR does both.

The release PR is opened with the workflow's `GITHUB_TOKEN`, and GitHub does not start workflows for events from that token, so CI and the PR title check do not test the release PR. Instead, the release workflow runs CI on each push to `main` before it updates the release PR, and tests the tagged commit again before it attaches the zip. To see checks on the release PR itself, close it and open it again just before you merge it; a later push to `main` updates the PR without new checks.

When release-please opens the release PR, GitHub still creates a CI run and a PR title run for it, with `github-actions[bot]` as the actor. These runs have no jobs. They wait while the PR is open, and when the PR merges or closes they end as failed, with "This run likely failed because of a workflow file issue." These runs are expected and harmless: no job ran, the workflow files are fine, and the release itself is the Release run on `main`.

## Before you open a pull request

```bash
python3 scripts/check.py
```

This runs the quick suite, checks the reference rewrites and scans the README for artefacts as CI does. It stops at the first failed command. It needs only Python 3.9 or later and runs offline. See [AGENTS.md](AGENTS.md) for focused test commands.

`python3 scripts/test.py` runs the tests in parallel, one process per CPU. It uses 1/20 of the usual input sizes for the speed tests and checks paragraph hits instead of the timing ratio. It can miss slowdowns. For full inputs, run `python3 scripts/test.py -v`. The timing ratio in `TestScaling` runs alone after the other tests finish. The other speed tests limit CPU time, so they can share the machine. CI sets `BLUE_PENCIL_STRESS` to `0` for small inputs or `1` for full inputs. Filters such as `-k test_closed_pipe` run in one process. An empty selection exits with status 5.

Calibration uses up to eight processes. Use `python3 scripts/calibrate.py --jobs 1` for a serial run.

Each PR runs full stress tests on Ubuntu with Python 3.9 and 3.13. Ubuntu 3.10 and Windows 3.13 use the smaller samples. The release workflow tests all five combinations at full size, including Windows 3.10, which needs a separate Python download. It also tests the tagged commit at full size.

If you changed `SKILL.md` or a reference, also run the affected fixtures through a model (`python3 evals/run.py <names>`) and say in the PR what changed in the results.
