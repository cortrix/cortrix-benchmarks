# Result Interpretation

Read a result of this benchmark together with its manifest and with the limits below. The published bundle is [results/published/cuad-test840-claude-2026-12-v1](../../../results/published/cuad-test840-claude-2026-12-v1/README.md).

## Minimum evidence to report with a number

- The CUAD commit and the cells (`cells/test840.json`, or the subset you ran).
- The arm and, for the Cortrix arm, the configuration (`tuned` or `default`).
- The model id and Claude Code version, and the effort.
- The Cortrix server commit and configuration, and the `cortrix-mcp` commit.
- The number of cells, the number of valid sessions, and the number of runs per cell.
- AUPR, and the true positive, false positive and false negative counts at the 0.5 threshold, with the interval of any difference you claim.

## What a result is

A result is the outcome of one session per cell and arm on the sampled cells. A session is a Claude Code process that is not deterministic: the same cell can give different spans on another run. The benchmark has not measured that variation; with one run per cell it is part of every interval's noise only through the cell bootstrap, which resamples cells, not repeated runs. A difference smaller than the intervals in the bundle is not a finding.

## Limitations

- **Sample.** 840 of the 4,182 test questions, chosen by a fixed rule. Only 244 of the 840 cells have a labeled passage (533 labeled passages); AUPR and recall rest on those. The other 596 cells decide false alarms.
- **One run per cell and arm.** Repeated-run variation was not estimated.
- **Different days.** Native ran on 2026-12-02, the default Cortrix arm on 2026-12-02 and 2026-12-03, the tuned arm on 2026-12-04 and 2026-12-05 (UTC). Arm and run day are confounded. Pairing by cell removes differences between cells; it does not remove changes between days in the model service or the client, and the bundle has no same-day control. This affects accuracy and wall-clock times alike: load on the measuring server, the network and the model service may differ by day, so compare times in magnitude only.
- **Hardware.** The Cortrix server was a 32-core, CPU-only machine. The reranker ran on CPU. The 12 to 15 seconds a query took with reranking on, and so the 40 to 49 second sessions of the default arm, are specific to that machine and would be much smaller with an accelerator. The tuned arm turns reranking off and does not depend on this.
- **Post hoc analyses.** AUPR, with its paired bootstrap, was the primary metric, and the rule that chose the tuned configuration was fixed in the study plan before the test results were read (a maintainer statement; there is no public registry). The false-alarm comparison, the cross-model spread, the token, time and cost statistics and the tier-only AUPR were chosen after the primary results were known. Treat their intervals and p-values as descriptions, not as confirmatory tests, and note that several were run.
- **The false-alarm reduction holds for the tuned configuration, and not for all models.** With the tuned first call, Sonnet (-10.9%) and Haiku (-28.5%) report fewer false positives than with native tools; for Opus (-3.1%) the difference is small and its interval includes zero. With the default first call, no difference from native tools was detected for Sonnet (+0.4%) and Opus (+4.4%); Haiku (-20.2%) still shows a reduction, but it also found fewer labeled passages (TP 352 against 380; more in 18 cells, fewer in 38; sign test p = 0.010, post hoc). Do not carry the tuned arm's reduction over to the default configuration.
- **Finding rate depends on the model.** The tuned arm does not find more labeled passages than native tools (no recall difference was detected), the default arm's Haiku found fewer (see above), and the models differ from each other in recall by the same amount in both arms. A Cortrix arm narrows the models' false-alarm gap, not their recall gap. Haiku's recall (0.70 tuned) is below Sonnet's (0.80) and Opus's (0.78) under both arms.
- **Token savings are conditional.** The tuned arm's median session used fewer tokens than native only on contracts of 100,000 characters or more (115 of the 840 cells), and only for Sonnet (27.4% fewer; 9.9% fewer in total) and Haiku (45.2% fewer; 40.1% fewer in total). For Opus the medians are equal (0.3%) and the total is 4.2% higher. Across all 840 cells the tuned arm used more tokens than native for every model (medians 36,296.5 against 22,384 for Sonnet, 37,982 against 26,099 for Haiku, 34,589.5 against 24,024 for Opus), and had the highest list-price-equivalent cost of the three arms for every model. Most contracts are shorter than 100,000 characters: 725 of the 840 cells.
- **Within-tier ordering favors arms with a retrieval score.** AUPR depends on how passages of equal confidence are ordered. The Cortrix arms order them by retrieval score; the native arm has no such score and uses question id and text. Reducing every prediction to its confidence tier lowers the AUPR of the default arm by 3.5 to 6.0 percentage points (Sonnet 0.596 to 0.536, Haiku 0.386 to 0.351, Opus 0.575 to 0.534), of the tuned arm by -0.2 to 1.4 points (0.567 to 0.553, 0.418 to 0.415, 0.554 to 0.556) and of the native arm by 0.8 to 1.7 points (0.565 to 0.548, 0.383 to 0.373, 0.523 to 0.515). The default arm's higher AUPR point estimates for Sonnet and Opus therefore do not show that reranking finds clauses better; with tiers only, default minus native is -1.2, -2.2 and +1.9 points. Compute it with `tools/tier_only_aupr.py`. No interval was computed for the tier-only numbers.
- **Working point.** Precision and recall are taken at the official 0.5 threshold, which is the agent's own levels 3 to 5. Precision at 80% and at 90% recall is zero for most combinations because the curve never reaches that recall, so it is not used for comparison; only Sonnet's three arms have a non-zero precision at 80% recall (0.373 to 0.430).
- **First-call fidelity.** The first call is part of the prompt and checked afterwards, not enforced. Four Haiku sessions deviated (three added `compact` and `include_parent` at their default values; one differed in whitespace in the query text). Later queries kept the configured parameters in all but 2 of 2,796 calls.
- **The `cortrix-mcp` build.** The measured build is commit [`8bdc877`](https://github.com/cortrix/cortrix/commit/8bdc877dd3f26b59178193c9721c6659f46636f6), which is not on any branch of the public repository. Over `cortrix-mcp/src` the maintainers found it identical to the pinned public commit `8cf7e8b`; a reader can also check that `git diff 62e6fd3 8cf7e8b -- cortrix-mcp/src` shows nothing but the added `granularity` parameter.
- **Server version.** Results are for server commit `62e6fd3`. Later commits change the query path, and a rerun against them is a different measurement.
- **Scope of the task.** One clause-finding task on one contract collection in English with expert labels from one dataset, and the model never sees a second contract. It does not test cross-contract questions, which is where a store of many contracts would matter most.

## What the results are not evidence of

- That Cortrix is more accurate than reading the file, by AUPR: every interval in the bundle contains zero.
- That a lawyer could rely on the output of any arm. CUAD labels are the benchmark's reference, not a measure of legal quality, and the score does not judge whether a returned passage is the right passage to act on.
- That the numbers transfer to other models, other agents, other prompts, other contract types or languages, or other CUAD splits.
- Retrieval quality of Cortrix in isolation. The [BEIR retrieval benchmark](../../beir-retrieval-quality/README.md) is the retrieval-only measurement.
- Cost, latency or capacity on other hardware or under concurrent load, or the price of a model at any particular plan. Costs in the bundle are list-price equivalents computed by the client.
- Business outcomes of any kind.
