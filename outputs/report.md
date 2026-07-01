# NimbusAI - GPU Cost Optimization Report

**Period:** monthly  
**Baseline spend:** $27,133  
**Optimized spend:** $14,550  
**Projected savings:** $12,583  (**46%**)

## Unit Economics

- Baseline: $6.488/1M-token
- Optimized: $1.126/1M-token
- Improvement: 82.6%

## Savings by lever

| Lever | Savings (USD) |
|---|---|
| Inference (cascade/cache/batch) | $1,212 |
| Purchasing (spot/reserved) | $10,116 |
| Right-size util-lies | $655 |
| Kill idle GPUs | $600 |

## Key Findings

- gpu-h100-4 averages 98.2% GPU-Util but only 0.194 MFU, which means the card stays busy on stalls and memory waits while delivering only a fraction of rented compute
- Inference optimization drops unit cost from $6.488 to $1.126 per 1M tokens, with cascade routing contributing the largest inference lever
- Purchasing is the biggest monthly lever at $10,116, driven by putting interruptible training on spot and reserving steady 24x7 inference
- Reasoning traffic is currently below a 10% request cap, so that guardrail is non-binding; a tighter 5.0% cap is needed to create measurable savings

## Priority Actions

1. Make cascade routing, prompt caching, and batch the default for eval and back-office traffic because they cut $/1M-token immediately without any GPU migration
1. Keep spot for interruptible training jobs, but document GPU-specific interruption rates and reserved-term choices so purchasing policy stays explainable during review
1. Apply a tighter reasoning gate for eval traffic and route low-complexity prompts to standard generation, since a 10% cap does not bite on the current dataset

## Extensions Implemented

- Reasoning budget: reasoning is 8.4% of requests, 16.5% of cost, and 94.0% of energy; a 5.0% cap saves $0.15/day
- Purchasing policy: the upgraded tier heuristic keeps verify compatibility, adds GPU-specific interruption rates, compares 1yr vs 3yr reserved pricing, and changes monthly spend by $76 versus the legacy heuristic

## Sustainability

- Energy per query: 0.91 Wh
- Carbon per query: 0.344 gCO2e
- Cheapest+cleanest region: us-east-wa
- Reasoning traffic is 8.4% of requests but 94.0% of energy; a 5.0% request cap saves $0.15/day and 7644.5 Wh/day
- Cheapest grid power is us-east-wa at $0.055/kWh, while the cleanest grid is europe-north1 at 30 gCO2/kWh

_Figures are June-2026 as-of snapshots; re-baseline before acting._