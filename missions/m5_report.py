"""M5 - Optimization Report: combine M1-M4 into baseline-vs-optimized.

Run: python missions/m5_report.py   ->  outputs/report.md + outputs/savings.png
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
from statistics import median
from missions._common import num, catalog_by_type, ROOT, load_csv
from finops import report, sustainability
from missions import m1_efficiency_audit, m2_inference_levers, m3_purchasing

DAYS = 30
RIGHTSIZE_MAP = {"H100": "A100", "H200": "H100", "A100": "A10G", "A10G": "L4", "L4": "L4"}


def _best_balanced_region() -> str:
    regions = list(sustainability.REGION_CARBON)
    max_carbon = max(sustainability.REGION_CARBON.values())
    max_price = max(sustainability.REGION_PRICE_KWH.values())
    return min(
        regions,
        key=lambda r: (sustainability.REGION_CARBON[r] / max_carbon) + (sustainability.REGION_PRICE_KWH[r] / max_price),
    )


def run(verbose: bool = True) -> dict:
    r1 = m1_efficiency_audit.run(verbose=False)
    r2 = m2_inference_levers.run(verbose=False)
    r3 = m3_purchasing.run(verbose=False)
    cat = catalog_by_type()
    usage_rows = load_csv("token_usage.csv")

    infer_savings = (r2["baseline_daily"] - r2["optimized_daily"]) * DAYS
    purchasing_savings = r3["on_demand_monthly"] - r3["optimized_monthly"]
    idle_savings = r1["idle_waste_daily"] * DAYS
    rightsize_savings = 0.0
    for lie in r1["lies"]:
        cur = lie["gpu_type"]
        tgt = RIGHTSIZE_MAP.get(cur, cur)
        delta = num(cat[cur]["on_demand_hr"]) - num(cat[tgt]["on_demand_hr"])
        rightsize_savings += max(0.0, delta) * 24 * DAYS

    levers = {
        "Inference (cascade/cache/batch)": round(infer_savings),
        "Purchasing (spot/reserved)": round(purchasing_savings),
        "Right-size util-lies": round(rightsize_savings),
        "Kill idle GPUs": round(idle_savings),
    }
    baseline = r2["baseline_daily"] * DAYS + r3["on_demand_monthly"]
    optimized = baseline - sum(levers.values())
    total_pct = sum(levers.values()) / baseline * 100 if baseline else 0.0

    median_tokens = int(median(int(num(r["input_tokens"])) + int(num(r["output_tokens"])) for r in usage_rows)) if usage_rows else 800
    best_region = _best_balanced_region()
    reasoning = r2["reasoning"]
    recommended_cap = reasoning["recommended_cap"]
    sust = {
        "wh_per_query": sustainability.wh_per_query(median_tokens),
        "carbon_g": sustainability.carbon_g(sustainability.wh_per_query(median_tokens), "us-east-1"),
        "best_region": best_region,
        "reasoning_line": (
            f"Reasoning traffic is {reasoning['request_share_pct']:.1f}% of requests but {reasoning['energy_share_pct']:.1f}% of energy; "
            f"a {reasoning['recommended_cap_pct']:.1f}% request cap saves ${recommended_cap['savings_usd_daily']:.2f}/day and "
            f"{recommended_cap['savings_wh_daily']:.1f} Wh/day"
        ),
        "region_line": (
            f"Cheapest grid power is us-east-wa at ${sustainability.REGION_PRICE_KWH['us-east-wa']:.3f}/kWh, "
            f"while the cleanest grid is europe-north1 at {sustainability.REGION_CARBON['europe-north1']} gCO2/kWh"
        ),
    }

    lie = max(r1["lies"], key=lambda item: item["gpu_util_pct"]) if r1["lies"] else None
    findings = []
    if lie:
        findings.append(
            f"{lie['gpu_id']} averages {lie['gpu_util_pct']:.1f}% GPU-Util but only {lie['mfu']:.3f} MFU, which means the card stays busy on stalls and memory waits while delivering only a fraction of rented compute"
        )
    findings.append(
        f"Inference optimization drops unit cost from ${r2['baseline_per_m']:.3f} to ${r2['optimized_per_m']:.3f} per 1M tokens, with cascade routing contributing the largest inference lever"
    )
    findings.append(
        f"Purchasing is the biggest monthly lever at ${purchasing_savings:,.0f}, driven by putting interruptible training on spot and reserving steady 24x7 inference"
    )
    findings.append(
        f"Reasoning traffic is currently below a 10% request cap, so that guardrail is non-binding; a tighter {reasoning['recommended_cap_pct']:.1f}% cap is needed to create measurable savings"
    )

    actions = [
        "Make cascade routing, prompt caching, and batch the default for eval and back-office traffic because they cut $/1M-token immediately without any GPU migration",
        "Keep spot for interruptible training jobs, but document GPU-specific interruption rates and reserved-term choices so purchasing policy stays explainable during review",
        "Apply a tighter reasoning gate for eval traffic and route low-complexity prompts to standard generation, since a 10% cap does not bite on the current dataset",
    ]

    extensions = [
        (
            f"Reasoning budget: reasoning is {reasoning['request_share_pct']:.1f}% of requests, {reasoning['cost_share_pct']:.1f}% of cost, and {reasoning['energy_share_pct']:.1f}% of energy; "
            f"a {reasoning['recommended_cap_pct']:.1f}% cap saves ${recommended_cap['savings_usd_daily']:.2f}/day"
        ),
        (
            f"Purchasing policy: the upgraded tier heuristic keeps verify compatibility, adds GPU-specific interruption rates, compares 1yr vs 3yr reserved pricing, and changes monthly spend by ${r3['policy_delta_monthly']:,.0f} versus the legacy heuristic"
        ),
    ]

    unit_economics = {
        "baseline_per_m": r2["baseline_per_m"],
        "optimized_per_m": r2["optimized_per_m"],
        "improvement_pct": r2["savings_pct"],
    }

    md = report.build_report(
        baseline,
        optimized,
        levers,
        sustainability=sust,
        unit_economics=unit_economics,
        findings=findings,
        actions=actions,
        extensions=extensions,
    )
    out_md = os.path.join(ROOT, "outputs", "report.md")
    os.makedirs(os.path.dirname(out_md), exist_ok=True)
    with open(out_md, "w") as f:
        f.write(md)
    png = report.savings_waterfall(levers, os.path.join(ROOT, "outputs", "savings.png"))

    if verbose:
        print("== M5 Optimization Report ==")
        print(md)
        print(f"\nWritten: outputs/report.md" + (f" + outputs/savings.png" if png else " (matplotlib absent: PNG skipped)"))

    return {
        "baseline_monthly": round(baseline),
        "optimized_monthly": round(optimized),
        "levers": levers,
        "total_savings_pct": round(total_pct, 1),
    }


if __name__ == "__main__":
    run()
