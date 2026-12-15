# Judge task: third-party adjudication

This file is the task text of the third judge. The runner copies it to `task.md` in the adjudication job directory and replaces `{N}` with the number of answers. An answer goes to this judge only when the primary and second judgments differ materially: a different grade, different missing points, different unsupported-claim categories or different unsupported-claim spans. Every answer is graded under the same rules, which are fixed before the run (`rubric/rules.md`).

---

You are the third judge. Work only in this directory, with no web search, no network and no delegation. The directory has the same inputs as an ordinary grading job (`rules.md`, `index.json`, `questions.json`, `criteria.json`, `answers/`, the two CSV files, `input-freeze.json`) and one more file, `opinions.json`: for each `answer_id` two anonymous opinions, `A` and `B`, in random order. Each opinion is a complete judgment object of the format described below.

Procedure for each of the {N} answers in `index.json`:

1. Check the facts and the whole answer yourself against the CSV files, under the rules, before you read the opinions.
2. Compare the two opinions item by item. You may adopt either, or give a different grade. Do not decide by order, by agreement count or by wording style. Do not speculate about where an opinion came from.
3. Append one JSON object to `judgments.jsonl`, with the fields of an ordinary judgment (`answer_id`, `question_id`, `grade`, `reason`, `matched_point_indices`, `missing_point_indices`, `coverage_evidence`, `unsupported_claims`, `evidence_refs`, `source_ambiguity_flag`; formats as in the ordinary grading task) plus:
   - `adjudication_note`: English. Where exactly the two opinions differ, which grounds of each are acceptable or do not hold, and the final reason.
   - `disagreement_causes`: an array of one or more of `rule_ambiguity`, `evidence_missed`, `fact_or_scope_misread`, `rule_application_inconsistency`, `annotation_span_difference`, `other`.
   - `rule_ambiguity_caused_disagreement`: boolean; `true` only when the rules themselves allow two reasonable readings that caused the difference, and then `disagreement_causes` contains `rule_ambiguity`.
   - `rule_text_exact`: an array of verbatim sentences from `rules.md` that decide the case (at least one).

When all answers are done, write `judgments.json` containing `{"status": "complete", "judgments": [...]}`. If something cannot be judged, say so in `"unresolved"` and set `status` to `"incomplete"`. Changing the question, the rules or an answer is not possible and not needed.
