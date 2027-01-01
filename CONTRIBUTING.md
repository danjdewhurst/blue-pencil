# Contributing

Thanks for helping. The most useful contributions are false-positive reports, new patterns with real examples, and fixtures that catch a failure the current set misses.

## Layout

| Path | What it is |
| --- | --- |
| `skills/blue-pencil/SKILL.md` | The skill: the job, the modes, how to judge, and when the work is done |
| `skills/blue-pencil/references/patterns.md` | The pattern catalogue, with stable IDs |
| `skills/blue-pencil/references/genres.md` | One card per genre: register, common patterns, exemptions |
| `skills/blue-pencil/references/voice.md` | Voice matching, drafting from notes, fact safety |
| `skills/blue-pencil/references/sources.md` | Credits and licences for the projects and papers behind the ideas |
| `skills/blue-pencil/scripts/bluepencil.py` | The scan, compare, and profile script. Standard library only |
| `skills/blue-pencil/agents/openai.yaml` | The skill's name, icon and default prompt for Codex |
| `docs/compare.md` | What each compare warning catches and misses, and the script options |
| `evals/` | Fixtures, reference answers, the checker, and the runner |
| `scripts/check.py` | Runs the offline checks for a pull request |
| `scripts/test.py` | Runs the tests in parallel, or a selection with `-k` |
| `scripts/calibrate.py` | Measures the scan on public-domain human prose |
| `scripts/brand.py` | Rebuilds the logo, banner, and social preview in `assets/` |
| `tests/` | Unit and repository tests |
| `plugin.json`, `gemini-extension.json`, `.claude-plugin/`, `.cursor-plugin/`, `.agents/plugins/` | Plugin manifests and marketplace listings for each agent |
| `release-please-config.json` | Changelog sections and the files that carry the version |

To add a test case for the model, follow [Adding a fixture](evals/README.md#adding-a-fixture).

## Principles for changes to the skill

- **Give a reason where the rule is not obvious.** Current models follow a rule better when they know why it exists and when it applies. Avoid emphasis words such as MUST and NEVER in capitals; a test rejects them in `SKILL.md`.
- **Keep `SKILL.md` short.** Index each pattern family by its ID range. Put the rules in the references.
- **Keep the guides in sync.** `scan --guide` uses the first word of each genre heading as its key. Keep those keys unique and list them in `SKILL.md`. Reserve `none` for mode rules without a genre card. Keep aliases distinct from card keys.
- **State an exception where a pattern has a common legitimate use.**
- **Keep each pattern entry to a line or two.** Agents load the entries on each rewrite.
- **No invented facts in examples.** Examples in the references are written for this project. Do not paste examples from other projects or from Wikipedia.

## Adding or changing a pattern

1. Add the entry to `patterns.md` with the next free ID in its family. IDs never change once released. Match the heading to the scanner rule name when one exists.
2. Extend the family range in the pattern index in `SKILL.md`.
3. If a script can find it reliably, add a rule to `bluepencil.py` and a sample sentence to `SAMPLES` in `tests/test_scan.py`. Prefer multi-word phrases; single words are usually fine on their own. The sample test only asks for one sentence per ID, so a second regex under an existing ID needs its own sample and test.
4. If a genre uses the pattern for good reason, add the exemption to its card in `genres.md`.
5. Run `python3 scripts/calibrate.py`. If the new rule fires more than a few times on the human corpus, tighten it or leave it to judgement.

## Adding a compare warning

1. Index the claim in `_claim_indexes` in `bluepencil.py`. Use `_put`, which marks a repeated key as ambiguous.
2. Add the kind to the results in `_claim_warnings`, and to `_WORD_CLAIMS` if the two clauses differ in one word. The order matters: a clause that explains one change is not reported again under a later kind. The JSON key and the text output follow from the kind.
3. In `tests/test_compare.py`, add pairs that should warn and pairs that should not. Test both directions.
4. Add a row to [docs/compare.md](docs/compare.md) with the known misses. Update the order of precedence there.
5. Run `python3 scripts/check.py`. It fails if a reference edit in `evals/examples/` gives a warning or the new key is not in the docs table.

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

The release PR is opened with the workflow's `GITHUB_TOKEN`, and GitHub does not start workflows for events from that token, so CI and the PR title check do not test the release PR. Instead, the release workflow runs CI on each push to `main` before it updates the release PR, and tests the tagged commit again before it attaches the zip. `main` accepts a PR only when its checks pass, so close the release PR and open it again just before you merge it. That starts the checks. A later push to `main` updates the PR without new checks, so you then need to close and reopen it again.

When release-please opens the release PR, GitHub still creates a CI run and a PR title run for it, with `github-actions[bot]` as the actor. These runs have no jobs. They wait while the PR is open, and when the PR merges or closes they end as failed, with "This run likely failed because of a workflow file issue." These runs are expected and harmless: no job ran, the workflow files are fine, and the release itself is the Release run on `main`.

## Before you open a pull request

```bash
python3 scripts/check.py
```

This runs the quick suite, checks the reference rewrites and scans the README for artefacts as CI does. It stops at the first failed command. It needs only Python 3.9 or later and runs offline. See [AGENTS.md](AGENTS.md) for focused test commands.

`python3 scripts/test.py` runs the tests in parallel, one process per CPU. It uses 1/20 of the usual input sizes for the speed tests and checks paragraph hits instead of the timing ratio. It can miss slowdowns. For full inputs, run `python3 scripts/test.py -v`. The timing ratio in `TestScaling` runs alone after the other tests finish. The other speed tests limit CPU time, so they can share the machine. CI sets `BLUE_PENCIL_STRESS` to `0` for small inputs or `1` for full inputs. Filters such as `-k test_closed_pipe` run in one process. An empty selection exits with status 5.

Calibration uses up to eight processes. Use `python3 scripts/calibrate.py --jobs 1` for a serial run.

Each PR runs full stress tests on Ubuntu with Python 3.9 and 3.13. Ubuntu 3.10 and Windows 3.13 use the smaller samples. The release workflow tests all five combinations at full size, including Windows 3.10, which needs a separate Python download. It also tests the tagged commit at full size.

The repository ruleset for `main` lists each required check by name. If you rename a CI job or change the test matrix, update the ruleset too. Otherwise, PRs wait for a check that never runs.

If you changed `SKILL.md` or a reference, also run the affected fixtures through a model (`python3 evals/run.py --repeat 3 <names>`) and say in the PR what changed in the results.
