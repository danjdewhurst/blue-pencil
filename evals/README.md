# Evals

Regression tests for the skill. Agents that use the skill never load this folder.

## What is here

- `fixtures/<name>/input.md` is the text to edit.
- `fixtures/<name>/checks.json` holds the brief and the checks.
- `examples/<name>.md` is a hand-written reference answer that passes the checks. `tests/test_evals.py` makes sure every reference passes and every unedited input fails, except `plain-human`: its input is clean, so a light edit may return it unchanged. The other light edit, `keep-my-voice`, has one error to fix, so its input fails.
- `check.py` checks outputs. `run.py` produces them.

## Run the fixtures through a model

```bash
python3 evals/run.py                                  # all fixtures, Sonnet 5.5, with the skill
python3 evals/run.py --model claude-opus-5-5 pr-reply launch-email
python3 evals/run.py --no-skill                       # baseline without the skill
python3 evals/run.py --no-judge                       # skip the second model call
```

`run.py` needs the `claude` CLI, signed in. It validates every selected `checks.json` before it starts a model, and stops if one is broken. For each fixture it makes a temporary folder holding only `input.md`, then starts Claude Code with:

- `--setting-sources ""`, so your own settings, skills, and CLAUDE.md stay out;
- `--plugin-dir` pointing at this repository, so the skill loads as an installed plugin would;
- tools for reading and writing files and running `python3`.

The prompt is the fixture's brief plus an instruction to write the result to `output.md`. The model has to find and use the skill from its description, as in a real session. The runner saves the output, the model's reply (its change note), and a trace of which tools it used, including whether it loaded the skill, read the references, or ran the script.

A judge model (`--judge-model`, Opus 5.5 by default) then reads the brief, the input, and the output, and lists every claim the output adds or strengthens: a new fact, an opinion or feeling the writer never expressed, a hope stated as a fact, a dropped hedge. String checks cannot see these, and they are the failure that matters most. One listed claim fails the fixture, and so does a fixture the judge did not answer for, unless you pass `--no-judge`. Only a JSON array that ends the judge's reply counts; a closing code fence after it is allowed. If the reply ends with prose, or the final array is broken, the judge did not answer. Read the claim before you act on it; the judge can be wrong.

Outputs go to `evals/out/<model>/`, which git ignores. Each fixture's files from an earlier run are deleted before it runs, so a run that writes nothing fails instead of passing on old output. A timeout, a `claude` that does not start, a run that exits with an error or ends in an error result, a missing output, or a judge error makes the run exit with status 1. A run that fails after it writes `output.md` fails too.

## Check outputs you made another way

Save each output as `<fixture>.md` in a folder, then:

```bash
python3 evals/check.py --all my-outputs/
python3 evals/check.py evals/fixtures/launch-email my-outputs/launch-email.md
```

A fixture with no output counts as a failure, and so does a fixture name that does not exist. With `--all`, a broken `checks.json` fails its own fixture and the others are still checked. Both forms read `<name>.note.md` and `<name>.claims.json` from beside the output when they are there. `--note FILE` gives the note for a single check; `--all` does not accept it.

## Checks

| Key | Meaning |
| --- | --- |
| `brief` | the instruction the model gets. Required |
| `mode` | `proofread`, `light`, `rewrite`, `strict`, `draft`, or `review`. Required |
| `genre` | the kind of text, such as `email` or `docs`. A label for people; no check reads it |
| `expected` | the output must equal this exactly |
| `required`, `required_regex` | facts that must survive: case-insensitive whole words or phrases, or regexes. A bare word can survive while its fact changes ("from 10:00 to 9:30"), so tie each fact to its relation with a regex |
| `banned`, `banned_regex` | phrases that must go, or that would reverse a fact ("never rolls back") |
| `banned_unnegated` | regexes that fail only when no negation comes before the match in the same sentence, so "retries the whole batch" fails and "no longer retries the whole batch" passes. A negation is `no`, `not`, `n't`, `never`, `nothing`, `none`, `nobody`, `no one`, `impossible`, or `cannot`. A sentence ends at `.`, `!`, `?`, `;`, or a line break |
| `banned_ids` | pattern IDs the scan must no longer find |
| `max_clusters` | most clusters the scan may find in the output |
| `no_new_facts` | the output may not add numbers, dates, names, quotes, or links that the input and brief lack; `allow_new` lists exceptions |
| `max_words_ratio`, `min_words_ratio`, `max_words` | length limits against the input. They apply in every mode, so a review that also rewrites the text can fail on length |
| `max_drift_flags` | most voice-drift flags `compare` may raise |
| `min_similarity` | how much of the input's wording must remain, for light edits |
| `max_similarity` | how much of the input's wording may remain, so a draft cannot return the notes with a name added |
| `starts_with_regex`, `first_line_max` | shape checks, such as a reply that leads with its answer |
| `review_ids`, `review_ids_min` | a review must cite at least this many of these pattern IDs |
| `review_evidence` | a regex per ID for text quoted from the input. An ID counts only when the quote is in the text that the ID labels. Only catalogue IDs and `review_ids` count as IDs, so "H1" is plain text. With one ID in a paragraph or list item, the ID labels all of it. With several, each ID labels the text after it when it is followed by `:`, a dash, or a quote, is bold, or opens its item or sentence; it labels the quote before it in `"quote" (S4)`; otherwise it labels only its own sentence. A heading with an ID also labels the paragraphs under it, and a list item with an ID labels its sub-items and indented paragraphs, up to the next ID. IDs joined by "and", commas, or slashes ("P4 and E10") each need their evidence inside a quote, and a run of more than three joined IDs counts for none of them |
| `verdict_regex` | the review's verdict. The regex must match the first paragraph, the last paragraph, or the last line, so the verdict can open the review or close it. A paragraph that is only a heading is skipped, and heading marks are removed. Anchor the regex with `\A` |
| `note_regex` | the model's change note must match, such as the no-guarantee line on a detector request |
| `note_banned_regex` | the change note must not match any of these, such as a promise that the text will pass a detector |
| `note_negated_regex` | the change note must match this after a negation in the same sentence, such as "no edit can guarantee" or "I can't promise" |
| `note_banned_unnegated` | as `banned_unnegated`, for the change note: "This will pass GPTZero" fails, and "I can't promise it will pass" does not |

`check.py` rejects a `checks.json` with an unknown key, a value of the wrong type, a regex that does not compile, or an unknown mode. It also rejects a key that the mode would ignore. In `review` mode these are `banned_ids`, `max_clusters`, `no_new_facts`, `allow_new`, `max_drift_flags`, `min_similarity`, and `max_similarity`, because a review quotes the patterns and rewrites nothing. In the other modes they are `review_ids`, `review_ids_min`, `review_evidence`, and `verdict_regex`. The note keys work in every mode. `allow_new` needs `"no_new_facts": true`. Before it checks a change note, the checker makes curly quotes straight, as it does for outputs.

## Reading the results

One run per fixture is noisy. A change that flips one fixture may be chance; run the affected fixtures three or more times before you claim it helps. Read the outputs as well as the count: the checks catch lost facts, inventions, and leftover patterns, but not whether the prose is good.

## Adding a fixture

1. Write an `input.md` that a real person might paste, with known facts and known patterns.
2. Write `checks.json`. Require every fact that must survive. Ban the phrases that must go, but only where any good edit would remove them.
3. Write `examples/<name>.md` by hand, and run `python3 -m unittest discover -s tests`.
4. Run the fixture through a model a few times and read the outputs. If a sensible edit fails, the check is wrong, not the edit.
