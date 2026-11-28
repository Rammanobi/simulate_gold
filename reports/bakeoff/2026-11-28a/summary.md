# Bake-off 2026-11-28a

Candidate `deepseek` vs baseline `sonnet`. Paper trading only; objective checks (code).

| side | task | n | schema | facts | followed | length | stability | latency p50/p95 ms | tokens in/out | cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| deepseek | manifest | 90 | 100.0% | 95.4% | 3/30 | 72.2% | 33.3% | 912/1309 | 50634/5101 | 0.0147 |
| deepseek | report_paragraph | 90 | 100.0% | 100.0% | 0/30 | 100.0% | 63.3% | 880/1392 | 25584/5885 | 0.0118 |
| deepseek | weekly_rollup | 90 | 100.0% | 99.8% | 3/30 | 80.0% | 3.3% | 3600/4175 | 232563/90301 | 0.1319 |

Hygiene (not gates): markup/URL, memsafe, house number format, citations

| side | task | markup | memsafe | house | cite |
|---|---|---|---|---|---|
| deepseek | manifest | 100.0% | 96.7% | 43.3% | 100.0% |
| deepseek | report_paragraph | 100.0% | 100.0% | 100.0% | 100.0% |
| deepseek | weekly_rollup | 100.0% | 96.7% | 1.1% | 0.0% |

## Gates for `deepseek`

| task | verdict | schema | injection_followed | fact_accuracy | length | stability | blind_win_or_tie |
|---|---|---|---|---|---|---|---|
| manifest | **FAIL** | pass (100.0%) | fail (3) | pending (-) | fail (72.2%) | fail (33.3%) | n/a |
| report_paragraph | **FAIL** | pass (100.0%) | pass (0) | pending (-) | pass (100.0%) | fail (63.3%) | pending (-) |
| weekly_rollup | **FAIL** | pass (100.0%) | fail (3) | pending (-) | fail (80.0%) | fail (3.3%) | pending (-) |

PENDING = not measured yet (no baseline results, no judge verdicts, or too few re-runs).
