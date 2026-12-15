# How to read the results

This page describes how to read a result bundle produced by this benchmark and what the method itself can and cannot show. Published results are in `results/published/`, for example the [900-answer bundle of 2026-12-15](../../../results/published/nista-project-review-deepseek-2026-12-v1/README.md).

## What each number means

- **correct / partial / incorrect**: the final grade of one answer (one question, one arm, one pass). Partial means substantively right but missing a key point or an attribution; it is not half a point.
- **Mean and range of correct**: over the three passes, which repeat the same questions. They show run-to-run variation of one setup; they are not independent samples.
- **Tokens** are all model tokens of the answering session including repeated context and cache hits; embedding and reranking are excluded; indexing and judging are excluded.
- **P50 and P95** are wall-clock seconds per question. The Cortrix arm is timed inside a running service; the native arm from container start. Compare them in magnitude only.
- **Cost** is an upper bound at list price for the answering calls only (2 CNY per million input tokens, cache hits at full price, 8 CNY per million output tokens). It is not a bill and not the total cost of either system: indexing, embedding, reranking, hosting and judging are not in it.
- **Confirmed out-of-bound assertions** are findings of six overreach types by the judges after reading the answer.
- **Judge agreement** compares the second judge's grade with the primary judge's on the 20 percent sample, before adjudication.

## Groups

Quote the `answerable` group (132 questions) as the headline and put the `missing_evidence` group (18 questions) next to it. Both groups are defined in `docs/methodology.md` and apply to every run. The two groups answer different questions: `answerable` asks whether an answer is correct; `missing_evidence` asks whether an answer states the boundary of the files instead of inventing content. Do not quote the 150-question total instead of the two.

## Limits of the method

1. **Model judges.** Only models judge. The judges share a model family and setting, so a systematic bias of that model is not averaged out. The second judge and the adjudicator reduce idiosyncratic errors on a sample; they do not remove shared bias. No human grades any answer. The written rules require reading the whole displayed answer, and the Cortrix arm's display includes quoted source text, which the rules let count toward coverage; a different rule on that point could change the grades.
2. **One dataset, one domain.** Two annual files of one publisher, 402 rows, English narratives, one set of 150 questions. The results do not carry over to other data, other languages or other question types without a new measurement.
3. **Same questions in every pass.** Three passes of the same 150 questions with one model show run-to-run variation; no confidence interval or significance test is part of the method, and none should be inferred from three passes.
4. **External API model without pinned weights.** DeepSeek Flash is served by an external API; its weights and serving stack can change without notice, so a later run may differ for reasons outside the benchmark. The run manifest records the model identifier and settings, not weights.
5. **Cost is a list-price upper bound,** for the answering calls only, at the list prices written in the manifest. Real cost depends on caching, off-peak prices and the price list in force.
6. **The arms differ in many ways at once.** The fact store, retrieval, prompts, structured output, validation, container resources and timing method all differ between the arms, so a difference between them cannot be attributed to Cortrix alone, or to any single component. In particular the native arm runs in a container limited to 2 CPU and 2 GiB, while the Cortrix arm runs against a service on the host with its own resources (the Cortrix server, the model proxy and the application).
7. **Timing is not like for like.** The Cortrix arm is timed inside a running service, the native arm from container start; the machine, its load and the provider's response time affect both.
8. **The data are annual self-reported disclosures.** A reading of a blank or an exemption is a judgment about disclosure, not about project health.
9. **The software you install is the software measured.** The Cortrix commit is whatever you install; the manifest records it. Results from different commits are different measurements.
10. **Mechanical metrics are approximate.** The share of numbers, dates and ratings that literally occur in the source is a pattern match; it does not decide correctness.
