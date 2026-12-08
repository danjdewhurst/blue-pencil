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
| `tests/` | Unit and repository tests |

## Principles for changes to the skill

- **Give the reason, not just the rule.** Current models follow a rule better when they know why it exists and when it applies. Avoid emphasis words such as MUST and NEVER in capitals; a test rejects them in `SKILL.md`.
- **Keep `SKILL.md` short.** Detail belongs in the references. The pattern index in `SKILL.md` lists every catalogue ID and nothing more.
- **Every pattern says when to leave it alone.** A pattern without false positives is rare.
- **No invented facts in examples.** Examples in the references are written for this project. Do not paste examples from other projects or from Wikipedia.

## Adding or changing a pattern

1. Add the entry to `patterns.md` with the next free ID in its family. IDs never change once released.
2. Add the ID to the index in `SKILL.md`.
3. If a script can find it reliably, add a rule to `bluepencil.py` and a sample sentence to `SAMPLES` in `tests/test_scan.py`. Prefer multi-word phrases; single words are usually fine on their own.
4. Run `python3 scripts/calibrate.py`. If the new rule fires more than a few times on the human corpus, tighten it or leave it to judgement.

## Before you open a pull request

```bash
python3 -m unittest discover -s tests
python3 evals/check.py --all evals/examples
```

If you changed `SKILL.md` or a reference, also run the affected fixtures through a model (`python3 evals/run.py <names>`) and say in the PR what changed in the results.
