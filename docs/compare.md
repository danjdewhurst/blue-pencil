# Compare warnings and script options

`compare SOURCE EDIT` lists facts that the edit dropped or added, changes in voice, and clauses whose meaning may have changed. This page explains those last warnings, then the options and exit codes of the [script](../skills/blue-pencil/scripts/bluepencil.py).

## What the warnings share

- **They are advisory.** No warning changes the exit code. Check each one against the source, because a pair can be a fair edit or come from two unrelated passages.
- **They work in both directions.** “Must” to “should” and “should” to “must” both give a warning.
- **JSON lists pairs.** Each key holds objects with `before` and `after` fields in the original wording. `quantity_warnings` is the exception. It holds strings.
- **The rest of the clause must match.** Matching ignores case, spacing and emphasis such as `**not**`. The checks miss most paraphrases. They also miss two changes in one clause, such as “You must pay if late” to “You should pay unless late”. A changed limit allows some rewording, as the [quantity notes](#quantity) explain.
- **Repeated matches are skipped.** If a clause occurs twice, the script cannot tell which one changed. Repeated limits are the exception.
- **Some text is left out.** The checks read block quotes but not headings or code. Except for quantities, they skip a clause that contains inline code or a link.

Most checks split sentences at commas, semicolons, vertical bars, “and”, “but” and “while”. A warning can therefore omit a condition. “On weekdays, we do not open late” to “On weekends, we do open late” shows only “we do not open late” and “we do open late”. Commas inside dates and numbers do not split a clause. The quantity check does not split at vertical bars. The subject check compares whole sentences.

If a clause fits more than one kind of change, `compare` reports the first in this order: negation, obligation, deadline, condition, certainty. Quantity and subject warnings are separate. A swap of values appears only under quantity.

## Warnings by JSON key

| JSON key | Example | What it detects | What it skips or misses |
| --- | --- | --- | --- |
| `quantity_warnings` | “Invite up to 20 users” to “Invite at least 20 users” | Swapped values, changed or lost limits, and a change in what a number counts | Number words, swaps across three or more subjects, and table rows with several values. See the [notes](#quantity). |
| `negation_warnings` | “We do not store logs” to “We do store logs” | An added or lost “not” after an auxiliary verb, including contractions and direct instructions | “Never”, “no”, “ain’t”, and “not” before “only”, “just”, “merely” or “even”. See the [notes](#negation). |
| `obligation_warnings` | “You must notify us” to “You should notify us” | “Must” exchanged for “should”, with any negation unchanged | Clauses with more than one of these words, and other verbs such as “have to” or “may” |
| `deadline_warnings` | “Submit before 15 March” to “Submit after 15 March” | “Before” exchanged for “after” directly in front of a date | Clauses with more than one of these words, times such as “5pm”, “by”, and phrases such as “the end of March” |
| `condition_warnings` | “You qualify if you pay” to “You qualify unless you pay” | “If” exchanged for “unless”, and “only if” exchanged for “if”. Without “only”, payment is no longer an explicit requirement. | Clauses with more than one “if” or “unless”, “not only if”, “only if” to “unless”, and “when” |
| `certainty_warnings` | “The bug may cause data loss” to “The bug will cause data loss” or “The bug causes data loss” | “May”, “might” or “could” exchanged for “will” or a plain statement | Questions, clauses with more than one of these words, and edits that also add or remove a negation. See the [notes](#certainty). |
| `subject_warnings` | “Sarah approved the budget” to “Tom approved the budget” | A changed first word with a capital letter, when the rest of the sentence matches | Common openers and common instructions. See the [notes](#subject). |

## Notes

### Negation

The check treats “can’t” and “cannot” alike. It needs a word after the verb, so it misses “We can’t” to “We can”. It skips clauses with more than one negation. After a noun, “’s” can be a possessive, so the check misses “Sam’s not ready” to “Sam is ready”. It also misses “He’d not pay” to “He would pay”.

Direct instructions count too. “Do not share” or “Don’t share” to “Share” gives a warning.

“We don’t store logs” to “We store logs” also gives a warning. That form works only when the clause starts with “I”, “we”, “you” or “they”. The check misses “Users don’t pay” to “Users pay”.

### Quantity

The strings take one of three forms.

- `possible swap: Team costs $20 -> $50` means that two clauses with one value each have exchanged values. This comes from “Team costs $20. Pro costs $50.” edited to “Team costs $50. Pro costs $20.”
- `limit on 20: <= -> >=` means that “up to” became “at least”. A limit that disappeared shows as `unspecified`.
- `counted noun: 7 days -> 7 business days` means that the number now counts something else. “30 days” to “30 users” is another case.

The limit check can pair reworded clauses if each side has just one unmatched limit on the same value. It flags “You can invite up to 20 users” to “Invite at least 20 users”. If the limit disappears, the rest of the clause must match. The same number can refer to different things, so check what each limit applies to.

The swap check misses subjects in a separate clause, as in “For Team, pay $20. For Pro, pay $50.” The counted noun check ignores a changed adjective unless the number has a unit, so “20 shared calendars” to “20 calendars” passes.

### Certainty

The check can miss irregular or negative past forms, such as “may have broken” to “broke”, and verbs after an adverb, such as “may quickly fail” to “quickly fails”. Check what the verb means. “You may cancel” gives permission and “She could see the harbour” can describe a past ability.

### Subject

A capital letter at the start of a sentence does not show whether the word is a name. `compare` therefore leaves such words out of its lists of missing and new names and gives this warning instead. It can also show a changed subject, such as “Users” to “Admins”, or a reworded instruction.

The check skips sentences whose second word is a pronoun or article, such as “Click the button”, and common instructions such as “Restart Docker”. If the rest of the sentence changes too, look for the name yourself.

The number check treats “£ 20” and “£20” as the same amount. Changing “£ 20” to “$ 20” changes the currency. In “5 $ 10 vouchers” the dollar sign belongs to 10.

## Limits of the fact lists

The lists of missing and new facts leave out text in single quote marks, and quotations that run over a blank line or past 2,000 characters. A date such as 2025/03/04 is read as year, month, day. Emphasis on part of an amount, as in “**5** million”, splits it into two facts.

## Options and exit codes

Use `-` in place of a file name to read standard input. `compare` accepts it for just one of its files, including the `--context` file. Files must be UTF-8.

| Command | Option | What it does |
| --- | --- | --- |
| `scan`, `compare`, `profile` | `--json` | Prints JSON instead of text. |
| `scan` | `--guide MODE GENRE` | Adds the mode rules and genre card. In JSON they are in the `guide` string. `proofread` adds nothing and ignores the genre. |
| `scan` | `--plain` | Reports Markdown bold, headings and tables as artefacts, for text that will not be rendered. |
| `scan` | `--quotes` | Also scans block quotes. |
| `scan` | `--fail-on artefacts` | Exits 1 if the scan finds an artefact. |
| `scan` | `--fail-on patterns` | Exits 1 if the scan finds a pattern hit or an artefact. |
| `compare` | `--context FILE` | Reads a second source, such as the brief or notes. Facts from it do not count as new. |
| `compare` | `--fail-on missing` | Exits 1 if the edit dropped a fact. |
| `compare` | `--fail-on added` | Exits 1 if the edit added a fact that is in neither the source nor the context. |
| `scan`, `compare` | `--fail-on none` | Exits 0 whatever the command finds. This is the default. |

| Exit code | Meaning |
| --- | --- |
| 0 | The command ran and `--fail-on` found nothing. |
| 1 | `--fail-on` found something. |
| 2 | The command could not run. Causes include a wrong option, an unreadable file, an unknown guide mode or genre, and a missing guide file. |

### What a scan leaves out

Phrase patterns and most artefacts are skipped in code blocks, inline code, link URLs, block quotes, front matter and HTML comments. A README can quote a bad example there and still pass `--fail-on`. Link text is prose, so it is scanned.

Hidden characters and chat-tool tracking parameters are found everywhere, including quotes and code, because they hide in pasted text and URLs.
