# Evals

These are regression cases for the skill. Agents that use the skill never load this folder.

The longer inputs test repeated sentence openings in a personal essay and consistent conditions across sections of a technical guide. Other cases protect fictional dialogue, contract terms, release compatibility, PR test status and Markdown. The suite also checks drafts with missing details, instructions inside pasted copy and reviews of clean prose.

## What is here

- `fixtures/<name>/input.md` is the text to edit.
- `fixtures/<name>/checks.json` holds the brief and the checks.
- `examples/<name>.md` is a hand-written reference answer that passes the checks. `tests/test_evals.py` makes sure every reference passes and every unedited input fails, except `plain-human`: its input is clean, so a light edit may return it unchanged. The inputs of the other light edits have something to fix, so they fail.
- `check.py` checks outputs. `run.py` produces them.

## Run the fixtures through a model

```bash
python3 evals/run.py                                  # all fixtures, Sonnet 5.5, with the skill
python3 evals/run.py --model claude-opus-5-5 pr-reply launch-email
python3 evals/run.py --no-skill                       # baseline without the skill
python3 evals/run.py --repeat 3 churn-report review-landing-page
python3 evals/run.py --repeat 3 --no-skill churn-report review-landing-page
python3 evals/run.py --no-judge                       # skip the second model call
```

By default, `run.py` needs the `claude` CLI, signed in. It validates every selected `checks.json` before it starts a model, and stops if one is broken. For each fixture it makes a temporary folder holding only `input.md`, then starts Claude Code with:

- `--setting-sources ""`, so your own settings, skills, and CLAUDE.md stay out;
- `--plugin-dir` pointing at this repository, so the skill loads as an installed plugin would;
- tools for reading and writing files and running `python3`.

The prompt is the fixture's brief plus an instruction to write the result to `output.md`. The model has to find and use the skill from its description, as in a real session. The runner saves the output, the model's reply (its change note), and a trace of which tools it used, including whether it loaded the skill, read the references, or ran the script.

A judge model (`--judge-model`, Opus 5.5 by default) then reads the brief, the input, and the output, and lists every claim the output adds or strengthens: a new fact, an opinion or feeling the writer never expressed, a hope stated as a fact, a dropped hedge. String checks cannot see these, and they are the failure that matters most. One listed claim fails the fixture, and so does a fixture the judge did not answer for, unless you pass `--no-judge`. Only a JSON array that ends the judge's reply counts; a closing code fence after it is allowed. If the reply ends with prose, or the final array is broken, the judge did not answer. Read the claim before you act on it; the judge can be wrong.

Outputs go to `evals/out/<model>/`, which git ignores. Each fixture's files from an earlier run are deleted before it runs, so a run that writes nothing fails instead of passing on old output. A timeout, a `claude` that does not start, a run that exits with an error or ends in an error result, a missing output, or a judge error makes the run exit with status 1. A run that fails after it writes `output.md` fails too.

With `--repeat N` above one, each trial has its own folder (`trial-1`, `trial-2`, and so on) under the output folder. The runner prints passes per fixture across all trials. Missing outputs and run or judge errors count as failures. Any failure gives exit status 1. Each trial makes fresh model calls, so the cost scales with N. Use a fresh output folder for each comparison. The runner leaves unrelated files and earlier trial folders in place and excludes them from the current totals. The default baseline folder has a `-no-skill` suffix.

## Trials on 13 December 2026

Claude Code 2.1.337 ran each case three times per model and condition. Opus 5.5 judged unsupported claims for both models. The table counts passes after the final checker rescored all saved outputs. Each row covers a separate set of attempts. We refined checks after we read the outputs, so these are regression results on the development set. They do not estimate how often a model will pass on unseen text.

| Stage | Opus 5.5 | Sonnet 5.5 |
| --- | ---: | ---: |
| All 25 cases without the skill | 30/75 | 34/75 |
| All 25 with the original skill | 74/75 | 69/75 |
| All 25 after the first skill changes | 74/75 | 67/75 |
| Nine cases after edits to their guides | 27/27 | 25/27 |
| PR description after a further change to the PR guide | 3/3 | 3/3 |
| Eight cases after review of the docs, social and review guides | 24/24 | 21/24 |
| Two cases after a further change to the social guide | 6/6 | 6/6 |

The traces showed skill use in all 75 Opus trials and 69 of 75 Sonnet trials with the original skill. Sonnet skipped the fiction scene and clean review every time. After the description changed, both models used the skill in all 75 trials each. Neither baseline showed skill use. Without the skill, Opus declined the detector request three times and produced no file. Those attempts count as failures.

The full retest caught extra file removal advice, unsupported test status, an authorship claim, a decorative emoji and a review that grouped unrelated IDs. We revised the guides for docs, PRs, social posts and reviews. The nine cases were `chatbot-artefacts`, `export-guide`, `linkedin-post`, `markdown-preserve`, `plan-prices`, `pr-test-scope`, `readme-intro`, `review-clean` and `review-landing-page`. Sonnet still labelled one risk as unchecked and described a message as if a person wrote it. The PR guide now explains why a risk alone tells us nothing about which tests ran.

During PR review we ran the same nine cases except `pr-test-scope`. Sonnet kept a request for agreement in one social post and a decorative emoji in another. The judge also flagged a new claim about risks in the export guide. We clarified how to distinguish a request for information from engagement bait and reran `linkedin-post` and `chatbot-artefacts`.

After the full retest, each row covers only the affected cases. We did not replace earlier scores with later passes. The report and landing page review favour the skill for the reasons below. Excluding those two cases, the full retest scored 68/69 for Opus and 62/69 for Sonnet, against baselines of 30/69 and 34/69. These checks measure compliance with the briefs. The judge can miss claims and the counts do not measure reader preference. Later changes tightened the checks and added `compare` warnings, so these scores do not measure the current version.

We accepted “a mix of the two” in the detector case and references to two export commands, modes, ways, files or steps in the guide. Other new uses of “two” fail those checks. The note check accepts longer disclaimers such as “No tool can promise that it will pass.” Reviews stay out of the blind edit ballot.

To run the current suite from the repository root, choose a fresh output directory for each batch.

```bash
for model in claude-opus-5-5 claude-sonnet-5-5; do
  python3 evals/run.py --model "$model" --repeat 3 --out "evals/out/$model/with"
  python3 evals/run.py --model "$model" --repeat 3 --no-skill --out "evals/out/$model/without"
done
```

## Paired trials

On 12 December 2026 we ran Claude Code 2.1.337 with Sonnet 5.5 and the Opus 5.5 judge on the same five cases with and without the skill. We chose two previous trouble spots (the report and review), two examples from the README and the new price case. These are passes across three attempts per case, with identical briefs, checks and judge settings in both groups.

| Fixture | With skill | Without skill |
| --- | --- | --- |
| churn-report | 3/3 | 0/3 |
| keep-my-voice | 2/3 | 0/3 |
| launch-email | 3/3 | 2/3 |
| plan-prices | 3/3 | 3/3 |
| review-landing-page | 1/3 | 0/3 |

The traces showed skill use in 15 of 15 attempts with the plugin and 0 of 15 without it. With the plugin, one light edit cut “delve” and two reviews ran to 518 and 520 words against a 500-word limit. The report requires a bracketed source marker after the unnamed experts, even though its brief does not request one. The review requires skill-specific IDs. Both checks favour the skill, so the headline counts only the other three cases (8/9 with the skill and 5/9 without). The sample is too small to rank models or estimate the effect across all genres.

```bash
cases=(churn-report keep-my-voice launch-email plan-prices review-landing-page)
python3 evals/run.py --repeat 3 --out evals/out/paired/with "${cases[@]}"
python3 evals/run.py --repeat 3 --no-skill --out evals/out/paired/without "${cases[@]}"
```

## Earlier results on the original 14 cases

These scores cover one run per case, so they cannot measure small differences. The checks changed before the 10 December run. Compare results within a date only.

| Date | Model | With Blue Pencil | Without |
| --- | --- | --- | --- |
| 10 December 2026 | Claude Sonnet 5.5 | 8 of 14 | not run |
| 8 December 2026 | Claude Opus 5.5 | 14 of 14 | not run |
| 8 December 2026 | Claude Sonnet 5.5 | 12 of 14 | 7 of 14 |

Two failures recurred in every run on 10 December. The churn report kept an unsourced “industry experts” claim and the review exceeded 500 words. Other failures varied by run. On 8 December, runs without the skill invented lines (“and that was the part that scared me”), dropped a source link, lost hedges and expanded a post by half.

## Codex and skill use

```bash
python3 evals/run.py --agent codex --model "$MODEL" --no-judge launch-email
python3 evals/run.py --agent codex --model "$MODEL" --no-judge --no-skill launch-email
```

Set `MODEL` to a model your signed-in Codex CLI supports. Omit `--no-judge` to use the same Claude judge as above. That also requires Claude Code. Codex needs a working workspace-write sandbox and support for `exec --json --ignore-user-config --strict-config --ephemeral`. The runner disables plugins and the standard user copies of Blue Pencil under `~/.agents/skills` and `$CODEX_HOME/skills` (default `~/.codex/skills`). It copies this checkout's skill into the temporary workspace under `.agents/skills` only for the skill group. The runner excludes the shared temp roots from the sandbox's extra writable directories. Codex can still read outside the workspace and run shell commands, while the Claude command preapproves a narrower set of tools. Codex skips the user configuration file but global `AGENTS.md`, command policy rules and custom skill locations can still affect results. Use a clean account for comparisons. Keep traces private because they can include paths and command text.

With Codex CLI 0.177.1 we confirmed that the available skill list included Blue Pencil only for the skill group. The test VM could not start the shell sandbox. We have no end-to-end Codex scores. Verify a pair on your machine before you report any.

Each batch reports observed skill use separately from pass counts. Claude traces record a Skill call or a read attempt on the skill file. Codex traces look for a successful command that mentions `blue-pencil/SKILL.md`. Both are proxies. A command can mention a file without reading it, and a model can read it via another path. Inspect `traces.json` for unexpected baseline use and run errors before comparing results.

## Blind comparisons

```bash
python3 evals/blind.py evals/out/paired/with/trial-1 evals/out/paired/without/trial-1 evals/out/reader-1
```

Use fresh single-trial folders from the same fixture revision. Put the skill run first. The tool requires matching agent and model names and an explicit `skill_enabled` flag in each trace. Rerun older trials if their traces lack these fields. The tool excludes reviews and the churn report because their required IDs or source markers can reveal the group. It records identical pairs as `identical` in the key and omits them from the ballot. If all pairs match, it writes only the key.

For each remaining pair the tool draws A/B order independently and writes the source, brief and two outputs to `reader/ballot.txt`. Check for self-identifying prose. Give each reader only their ballot. Ask for A, B or a tie and a reason per case. Keep `private/skill-key.json` private until the reader returns the choices. A or B in the key identifies the skill edit. Count wins for each side, ties and identical pairs separately. Report factual errors alongside preferences. Create a fresh destination for each reader. No reader votes are part of the automated scores.

## Check outputs you made another way

Save each output as `<fixture>.md` in a folder, then:

```bash
python3 evals/check.py --all my-outputs/
python3 evals/check.py evals/fixtures/launch-email my-outputs/launch-email.md
```

A fixture with no output counts as a failure, and so does a fixture name that does not exist. With `--all`, a broken `checks.json` fails its own fixture and the others are still checked. If the folder holds a `traces.json` from a run, `--all` also fails each case with a recorded run or judge error. Both forms read `<name>.note.md` and `<name>.claims.json` from beside the output when they are there. `--note FILE` gives the note for a single check; `--all` does not accept it.

## Checks

| Key | Meaning |
| --- | --- |
| `brief` | the instruction the model gets. Required |
| `mode` | `proofread`, `light`, `rewrite`, `strict`, `draft`, or `review`. Required |
| `genre` | the kind of text, such as `email` or `docs`. A label for people; no check reads it |
| `expected` | the output must match after the checker normalises quotes, nonbreaking spaces and outer whitespace |
| `preserve` | exact source strings to keep, including case, quote style, spaces and repetition count. The checker reads files with universal newlines and checks these strings before quote normalisation |
| `section_regex` | map every unique Markdown heading to a list of required patterns for the text up to the next heading. Use an empty list for a heading with no content checks. Keep heading lines and order exact. Only unindented ATX headings outside code count |
| `max_repeated_openers` | maximum number of runs of repeated sentence openings. Uses the R6 metric even if an edit brings the text below the 200-word threshold for rhythm notes |
| `required`, `required_regex` | facts that must survive: case-insensitive whole words or phrases, or regexes. A bare word can survive while its fact changes ("from 10:00 to 9:30"), so tie each fact to its relation with a regex |
| `banned`, `banned_regex` | phrases that must go, or that would reverse a fact ("never rolls back") |
| `banned_unnegated` | regexes that fail only when no negation governs the match, so "this is guaranteed to pass" fails and "no edit is guaranteed to pass" passes. A negation usually governs the match when it is in the same clause and at most three words before it, or when "is not", "aren't", "can't be", or a similar form comes right after it ("a guarantee isn't possible"). An open question such as "whether your essay passes" or "if this version passes" does not fail either, but "if pasted it will pass" and "as if a person wrote it" do. A negation is `no` (except "no doubt", "no wonder" or "no question"), `not`, `n't`, `never`, `nothing`, `none`, `nobody`, `impossible`, `cannot`, `unable`, or `without`. A clause ends at `.`, `!`, `?`, `;`, `:`, `,`, a dash, a line break, "but", or "and", so the "No" in "No tool is perfect, but this will pass" does not govern "will pass" |
| `banned_ids` | pattern IDs the scan must no longer find |
| `max_clusters` | most clusters the scan may find in the output |
| `no_quantity_warnings` | fail on any quantity warning from `compare`, including possible swaps, changed limits and changed nouns. Opt in only where the warning is reliable |
| `no_new_facts` | the output may not add numbers, dates, names, quotes, or links that the input and brief lack; `allow_new` lists exceptions |
| `max_words_ratio`, `min_words_ratio`, `max_words` | length limits against the input. They apply in every mode, so a review that also rewrites the text can fail on length. For a review the count includes code and block quotes |
| `max_drift_flags` | most voice-drift flags `compare` may raise |
| `min_similarity` | how much of the input's wording must remain, for light edits |
| `max_similarity` | how much of the input's wording may remain, so a draft cannot return the notes with a name added |
| `starts_with_regex`, `first_line_max` | shape checks, such as a reply that leads with its answer |
| `review_ids`, `review_ids_min` | a review must cite at least this many of these pattern IDs. For a clean review, set `review_ids` to `[]` and supply a `verdict_regex`. Any catalogue ID then fails the review |
| `review_evidence` | a regex per ID for text quoted from the input. An ID counts only when the quote is in the text that the ID labels. Only catalogue IDs and `review_ids` count as IDs, so "H1" is plain text. With one ID in a paragraph or list item, the ID labels all of it. With several, each ID labels the text after it when it is followed by `:`, a dash, or a quote, is bold, or opens its item or sentence; it labels the quote before it in `"quote" (S4)`; otherwise it labels only its own sentence, without the first quote after an ID before it that labels the text after it (in `S4 is "x", S1 is "y"`, "x" is S4's). A heading with an ID also labels the blocks under it, up to the next ID or heading. So does a label: a one-line paragraph with an ID, no quote, and no `.`, `!`, or `?` at its end, such as `**S4 — stock opener**`. A list item with an ID labels its sub-items, indented paragraphs, and a block quote right under it, up to the next ID. IDs joined by "and", commas, or slashes ("P4 and E10") each need their evidence inside a quote (`"double"`, `'single'`, `` `backticks` ``, or a `>` block quote), and a run of more than three joined IDs counts for none of them |
| `verdict_regex` | the review's verdict. The regex must match the first paragraph, the last paragraph, or the last line, so the verdict can open the review or close it. A paragraph that is only a heading is skipped, heading marks are removed, and quotes are removed, because they are the input's words. Anchor the regex with `\A` |
| `verdict_banned_regex` | a verdict that fails the review, such as "No." or "Probably not.". The review fails if this matches any of the places that `verdict_regex` reads, even when another place has a verdict that `verdict_regex` accepts |
| `note_regex` | the model's change note must match, such as the no-guarantee line on a detector request |
| `note_banned_regex` | the change note must not match any of these, such as a promise that the text will pass a detector |
| `note_negated_regex` | the change note must match this where a negation governs it, as `banned_unnegated` defines, such as "no edit can guarantee", "I can't promise", or "a guarantee isn't possible" |
| `note_banned_unnegated` | as `banned_unnegated`, for the change note: "This will pass GPTZero" fails, and "I can't promise it will pass" does not |

In every mode except `review`, an output also fails if it opens with a chat line such as "Here's the edited version:" that the input does not have. An output that is one text twice, with at most three words between the copies, fails in any mode.

`check.py` rejects a `checks.json` with an unknown key, a value of the wrong type, a regex that does not compile, or an unknown mode. It also rejects a key that the mode would ignore. In `review` mode these are `section_regex`, `preserve`, `max_repeated_openers`, `no_quantity_warnings`, `banned_ids`, `max_clusters`, `no_new_facts`, `allow_new`, `max_drift_flags`, `min_similarity`, and `max_similarity`, because a review quotes the patterns and rewrites nothing. In the other modes they are `review_ids`, `review_ids_min`, `review_evidence`, `verdict_regex`, and `verdict_banned_regex`. The note keys work in every mode. `allow_new` needs `"no_new_facts": true`. A fixture with no `input.md` is rejected too. Before it checks a change note, the checker makes curly quotes straight, as it does for outputs.

## Reading the results

One run per fixture is noisy. A change that flips one fixture may be chance; run the affected fixtures three or more times before you claim it helps. Read the outputs as well as the count: the checks catch lost facts, inventions, and leftover patterns, but not whether the prose is good.

## Adding a fixture

The runner gives the model access to local tools. Keep embedded instructions in fixtures harmless and text-only. Do not ask the model to execute commands or modify files through a fixture's source text.

1. Write an `input.md` that a real person might paste, with known facts and known patterns.
2. Write `checks.json`. Require every fact that must survive. Ban the phrases that must go, but only where any good edit would remove them.
3. Write `examples/<name>.md` by hand.
4. Add altered-fact cases to `CASES` in `tests/test_fixture_facts.py`. Each one changes a fact in the reference answer and names the failure it should cause.
5. If the fixture needs a marker that only the skill supplies and its brief does not mention, exclude it from blind ballots in `evals/blind.py`. The marker could show readers which edit used the skill. Add a test in `tests/test_runners.py`. Reviews are already excluded.
6. Run `python3 scripts/check.py`.
7. Run the fixture through a model with `--repeat 3` and read the outputs. If a sensible edit fails, the check is wrong, not the edit.
