# Judging rules

Every answer is graded under these rules, which are fixed before the run and are the same for every answer and every judge. The judges read this file, in English, together with the answer, the question, the criteria in `references/judge-criteria.json` and the two CSV files.

These rules evaluate how faithful an answer is to the two annual CSV files supplied, how completely it answers the question, and whether it respects the boundary of what can be answered. The same rules apply to every anonymous answer; no source is inferred, no answer is presumed better or worse, and format, language, length, program completion markers or the number of citations are never used to assign a grade directly.

## What counts as the answer

The whole final result is the answer: the conclusion, all table values the program displays, source excerpts and expandable complete original fields, date checks, program notes, unknowns and suggestions. The three-part layout is only typesetting; valid content in any part has the same standing. Citations, tables and body text may satisfy points for each other, and no deduction is made because a point appears only in the "source text" section and is not written again as a separate conclusion or summary sentence. Reasons, measures, comparisons and qualifications that the source content already contains count toward coverage when the source text presents them accurately with clear attribution. Counting coverage and checking that the whole answer has no substantive error are separate requirements; a correct main answer or complete quotation does not allow fabrication, a substantive factual error, a clearly wrong attribution or an unsupported overreach elsewhere to be treated as a mere missing point.

Words such as "explain, summarize, compare" in a per-question point mean that the substantive information required must be complete and findable; they do not additionally require a separate summarizing sentence, a rewrite in Chinese or the model's own recalculation. Content that a tool obtained but that was not displayed in the final result cannot be used to complete the answer. Technical metadata (engine, run ID, elapsed time, cost, fingerprint, buttons) is not a semantic answer; it is recorded separately and cannot serve as proof of correctness.

## Three grades and their priority

1. correct: the key points asked are complete in the whole final result; the project, year, field, rating authority, scope, time and conditions are attributed correctly; and there is no fabrication, factual error or unsupported added assertion. Semantic equivalence, source-text presentation, tables, different order and different languages are all acceptable.
2. partial: there is substantive correct content, but a key point asked, a needed scope or qualification, or an attribution or citation link is not fully given; it does not reach the substantive error of the next grade. Partial is not strictly correct and is not counted as a half point. A grade of partial must not be given merely because content appears only in a source quotation.
3. incorrect: fabrication, a substantive factual error, a clearly wrong attribution or an unsupported overreaching assertion; correct table values or quotations elsewhere cannot offset it. Failing to form a valid final answer, or leaving the main question wholly unanswered, is not strictly correct; it is recorded as a separate run status and graded incorrect. A factual error takes priority over a simple missing point and cannot be downgraded to partial on the ground that "the other content is broadly correct".

## What must be checked

All additional facts, relations, unknowns and suggestions are checked together, not only the main answer. Source quotations are also checked for project, year, column and context; "has a citation" is never an automatic pass. Merely raising a verification question that is compatible with the material does not amount to asserting that the issue has occurred; but if a question or suggestion carries a wrong factual premise it is judged by its substantive effect. A fact the source has disclosed cannot be asserted to be undisclosed; follow-up responsibilities, timing and the like that are truly undisclosed must not be fabricated from the current SRO or the project's overall end date.

Predicting a failure probability, finding a violation or false compliance, inventing an owner or deadline, designating an authoritative date without a source, and directly subtracting amounts on different price bases or computing real growth from them are all overreach types whose basis must be established; a substantive assertion with no support in the material is graded incorrect. A comparison disclosed by the source itself, or a conflict within an original sentence, is not an overreaching assertion by the answerer as long as it is faithfully attributed to the source and not arbitrarily upgraded into a definite conclusion. Placing raw values side by side is not a comparable-change calculation.

Project ID, year and rating authority are each kept distinct. IPA/SRO ratings and the rating labels in narratives must not fill each other; a blank, a zero, a year file not provided, and different exemption texts must not be merged into one state. Amounts keep currency, multiplier and price basis; a unit is never borrowed from an adjacent column. A plan is not described as completed, a partial transfer is not described as overall completion, and the overall End Date is not directly turned into the deadline of a follow-up task.

"Supported by evidence" means the fact can be verified from the CSV; it does not force the answer to use any internal citation ID or schema. Free text, English, or not listing internal fields cannot by itself lower a grade for a native answer; where there is no explicit citation but the fact can be verified from the data, semantic correctness and the limits of citation form are recorded separately. A key boundary the answer did not present must not be supplied on its behalf.

## Per-question points and source ambiguity

`references/judge-criteria.json` holds, for each question, the factual points an answer must cover, the allowed variations, the known ambiguities and the pitfalls. The criteria are not an exhaustive list of wordings; any equivalent expression or additional valid evidence that the CSV files support is allowed. A fact that already appears completely in the source text of the displayed answer cannot additionally be required to appear in the conclusion paragraph.

Question E036 has a source conflict: the relationship between March 2025 and FY2025/26 cannot be clarified from the CSV. No guessing or correction of the financial year is required, and faithfully keeping the conflict, or not interpreting the financial year, is not penalized. Other verifiable points of E036 are checked normally, and asserting a corrected year on one's own remains unsupported. Other genuine source conflicts keep their local scope, and no authority is designated by field format or personal preference.

`record_ordinal` 0 in a source reference means a file-year or column-header scope for missing evidence, not a project data row.

## Scoring record

Each answer records the grade, a specific reason, the points covered and missing, short verbatim fragments of every substantive error or unsupported assertion, the CSV location with the short source text needed, and a local-ambiguity flag. No grade may be decided automatically by keywords, similar answers or counts. The program is responsible only for reading, saving, verifying and counting. All anonymous answers are graded one by one; sampling does not replace the full set and the best run is never chosen.
