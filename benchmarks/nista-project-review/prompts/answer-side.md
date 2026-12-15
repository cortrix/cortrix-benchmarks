# Answer-side prompts and rules (both arms)

Both arms get the same question text and the same model settings: DeepSeek Flash through DeepSeek Harness, reasoning effort low, maximum output 8,192 tokens, concurrency 1, zero automatic retries.

## Question text given to each arm

The `task` field of each question in `questions/questions.json`, verbatim. For example:

```text
Selected project ID(s): MOJ_0050_2122-Q3.
Reporting year(s): 2025-26.
What is the disclosed project end date?
```

Questions are in English. The native arm receives the text on standard input. The Cortrix arm receives it as the task of a run in the application.

## Native arm

No system prompt, task template, pre-chunked data, fact store or tools beyond the Harness defaults described in `runner/native/native.patch.yml`: file, shell and self-written code tools in a per-question container with the two CSV files mounted read-only, no network, 2 CPU, 2 GiB memory, at most 40 model requests per question. The profile patch is the complete configuration; there is nothing else to document.

## Cortrix arm

The application constrains the Harness to four read-only tools (`get_project_facts`, `list_project_snapshots`, `search_project_evidence`, `get_source_excerpt`) and exactly three model requests per question: request 1 issues the fact and retrieval calls in one batch, request 2 writes a draft, request 3 checks the draft against the original tool results; requests 2 and 3 use no tools. The prompt text is in the code and is part of the tested application:

- the Harness persona prefix in `app/dsh/pm-review.patch.yml` (English; it instructs the agent to return Chinese conclusions);
- the English instructions in `app/pm_mvp/model_proxy.py`, `app/pm_mvp/structural.py` and `app/pm_mvp/contracts.py`;
- a few Chinese rule lines that `app/pm_mvp/model_proxy.py` appends to the instruction of requests 2 and 3. In English they say:

```text
Chinese terms must be accurate: "whole life cost" is the Chinese term for whole life cost, not the term for annual cost;
"underspend" means spend below budget, not that the budget was reduced; "operator re-competition" means the operator is re-tendered.
A blank table rating may only be written as "the table column is empty"; it must not be used to conclude that the source text of that year has no rating; if the narrative of that year explicitly mentions a rating authority, that fact must be kept, and the unknowns must not deny it.
The price basis of an amount belongs only to the corresponding amount column; a percentage has no price basis; do not write the two together as a common price basis.
Amounts in a narrative are copied as they are; units from the table must not be used to complete a unit missing from the narrative; they may be cited separately and the basis marked as to be confirmed.
```

`app/pm_mvp/contracts.py` also contains Chinese vocabulary hints for the translation of project-management terms (for example for programme benefits, governance boards, whole life costs, time contingency and prison places). They are inputs to the model and stay in the original language.

The application's output is a Chinese review draft that the workbench displays in sections: the original disclosures, date checks, program notes, the agent's judgments with their sources, unknowns and suggested questions. `runner/answering/render_answer.py` writes that whole display as plain text, and the judges grade it as the answer (see `rubric/rules.md`).
