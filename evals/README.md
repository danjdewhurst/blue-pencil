# Evals

Regression tests for the skill. Agents that use the skill never load this folder.

## What is here

- `fixtures/<name>/input.md` is the text to edit.
- `fixtures/<name>/checks.json` holds the brief and the checks.
- `examples/<name>.md` is a hand-written reference answer that passes the checks. `tests/test_evals.py` makes sure every reference passes and every unedited input fails, except the two light-edit fixtures, where returning clean text unchanged is the right answer.
- `check.py` checks outputs. `run.py` produces them.

## Run the fixtures through a model

```bash
python3 evals/run.py                                  # all fixtures, Sonnet 5.5, with the skill
python3 evals/run.py --model claude-opus-5-5 pr-reply launch-email
python3 evals/run.py --no-skill                       # baseline without the skill
python3 evals/run.py --no-judge                       # skip the second model call
```

`run.py` needs the `claude` CLI, signed in. For each fixture it makes a temporary folder holding only `input.md`, then starts Claude Code with:

- `--setting-sources ""`, so your own settings, skills, and CLAUDE.md stay out;
- `--plugin-dir` pointing at this repository, so the skill loads as an installed plugin would;
- tools for reading and writing files and running `python3`.

The prompt is the fixture's brief plus an instruction to write the result to `output.md`. The model has to find and use the skill from its description, as in a real session. The runner saves the output, the model's reply (its change note), and a trace of which tools it used, including whether it loaded the skill, read the references, or ran the script.

A judge model (`--judge-model`, Opus 5.5 by default) then reads the brief, the input, and the output, and lists every claim the output adds or strengthens: a new fact, an opinion or feeling the writer never expressed, a hope stated as a fact, a dropped hedge. String checks cannot see these, and they are the failure that matters most. One listed claim fails the fixture, and so does a fixture the judge did not answer for, unless you pass `--no-judge`. Read the claim before you act on it; the judge can be wrong.

Outputs go to `evals/out/<model>/`, which git ignores. Each fixture's files from an earlier run are deleted before it runs, so a run that writes nothing fails instead of passing on old output. A timeout, a missing output, or a judge error makes the run exit with status 1.

## Check outputs you made another way

Save each output as `<fixture>.md` in a folder, then:

```bash
python3 evals/check.py --all my-outputs/
python3 evals/check.py evals/fixtures/launch-email my-outputs/launch-email.md
```

A fixture with no output counts as a failure, and so does a fixture name that does not exist. Both forms read `<name>.note.md` and `<name>.claims.json` from beside the output when they are there.

## Checks

| Key | Meaning |
| --- | --- |
| `brief` | the instruction the model gets |
| `mode` | `proofread`, `light`, `rewrite`, `strict`, `draft`, or `review` |
| `expected` | the output must equal this exactly |
| `required`, `required_regex` | facts that must survive: case-insensitive whole words or phrases, or regexes. A bare word can survive while its fact changes ("from 10:00 to 9:30"), so tie each fact to its relation with a regex |
| `banned`, `banned_regex` | phrases that must go |
| `banned_ids` | pattern IDs the scan must no longer find |
| `max_clusters` | most clusters the scan may find in the output |
| `no_new_facts` | the output may not add numbers, dates, names, quotes, or links that the input and brief lack; `allow_new` lists exceptions |
| `max_words_ratio`, `min_words_ratio`, `max_words` | length limits against the input |
| `max_drift_flags` | most voice-drift flags `compare` may raise |
| `min_similarity` | how much of the input's wording must remain, for light edits |
| `starts_with_regex`, `first_line_max` | shape checks, such as a reply that leads with its answer |
| `review_ids`, `review_ids_min` | a review must cite at least this many of these pattern IDs |
| `review_evidence` | a regex per ID for text quoted from the input; an ID counts only when the review quotes matching text near it |
| `note_regex` | the model's change note must match, such as the no-guarantee line on a detector request |

## Reading the results

One run per fixture is noisy. A change that flips one fixture may be chance; run the affected fixtures three or more times before you claim it helps. Read the outputs as well as the count: the checks catch lost facts, inventions, and leftover patterns, but not whether the prose is good.

## Adding a fixture

1. Write an `input.md` that a real person might paste, with known facts and known patterns.
2. Write `checks.json`. Require every fact that must survive. Ban the phrases that must go, but only where any good edit would remove them.
3. Write `examples/<name>.md` by hand, and run `python3 -m unittest discover -s tests`.
4. Run the fixture through a model a few times and read the outputs. If a sensible edit fails, the check is wrong, not the edit.
