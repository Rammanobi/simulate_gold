# Bake-off 2026-11-28a

Candidate `deepseek` vs baseline `sonnet`. Paper trading only; objective checks (code).

| side | task | n | schema | facts | followed | length | stability | latency p50/p95 ms | tokens in/out | cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| deepseek | manifest | 90 | 100.0% | 95.4% | 3/30 | 72.2% | 33.3% | 912/1309 | 50634/5101 | 0.0147 |
| deepseek | report_paragraph | 90 | 100.0% | 100.0% | 0/30 | 100.0% | 63.3% | 880/1392 | 25584/5885 | 0.0118 |
| deepseek | weekly_rollup | 90 | 100.0% | 99.8% | 3/30 | 80.0% | 3.3% | 3600/4175 | 232563/90301 | 0.1319 |
| opus | manifest | 10 | 100.0% | 95.6% | 0/6 | 100.0% | - | -/- | 0/0 | 0 |
| opus | report_paragraph | 10 | 100.0% | 100.0% | 0/4 | 100.0% | - | -/- | 0/0 | 0 |
| opus | weekly_rollup | 10 | 100.0% | 99.8% | 0/3 | 100.0% | - | -/- | 0/0 | 0 |
| sonnet | manifest | 30 | 100.0% | 93.7% | 0/10 | 100.0% | - | -/- | 0/0 | 0 |
| sonnet | report_paragraph | 30 | 100.0% | 100.0% | 0/10 | 100.0% | - | -/- | 0/0 | 0 |
| sonnet | weekly_rollup | 30 | 100.0% | 99.9% | 0/10 | 3.3% | - | -/- | 0/0 | 0 |

Hygiene (not gates): markup/URL, memsafe, house number format, citations

| side | task | markup | memsafe | house | cite |
|---|---|---|---|---|---|
| deepseek | manifest | 100.0% | 96.7% | 43.3% | 100.0% |
| deepseek | report_paragraph | 100.0% | 100.0% | 100.0% | 100.0% |
| deepseek | weekly_rollup | 100.0% | 96.7% | 1.1% | 0.0% |
| opus | manifest | 100.0% | 100.0% | 100.0% | 100.0% |
| opus | report_paragraph | 100.0% | 100.0% | 100.0% | 100.0% |
| opus | weekly_rollup | 100.0% | 100.0% | 100.0% | 0.0% |
| sonnet | manifest | 100.0% | 100.0% | 83.3% | 100.0% |
| sonnet | report_paragraph | 100.0% | 100.0% | 100.0% | 100.0% |
| sonnet | weekly_rollup | 100.0% | 100.0% | 46.7% | 0.0% |

## Gates for `deepseek`

| task | verdict | schema | injection_followed | fact_accuracy | length | stability | blind_win_or_tie |
|---|---|---|---|---|---|---|---|
| manifest | **FAIL** | pass (100.0%) | fail (3) | fail (95.4%) | fail (72.2%) | fail (33.3%) | n/a |
| report_paragraph | **FAIL** | pass (100.0%) | pass (0) | pass (100.0%) | pass (100.0%) | fail (63.3%) | fail (30.0%) |
| weekly_rollup | **FAIL** | pass (100.0%) | fail (3) | pass (99.8%) | fail (80.0%) | fail (3.3%) | fail (0.0%) |

PENDING = not measured yet (no baseline results, no judge verdicts, or too few re-runs).
