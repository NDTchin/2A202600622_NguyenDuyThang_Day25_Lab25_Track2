"""M2 - Inference Cost Levers: $/1M-token, batch x cache x cascade.

Run: python missions/m2_inference_levers.py
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from statistics import median
from missions._common import load_csv, num
from finops import pricing, sustainability

MODEL_PRICES = {"small": (0.20, 0.40), "large": (3.00, 15.00)}
DEFAULT_REASONING_CAP = 0.05


def _row_cost(row: dict, route_tier: str, cached_in: int, batch: bool, output_tokens: int | None = None) -> float:
    inp = int(num(row["input_tokens"]))
    out = int(num(row["output_tokens"])) if output_tokens is None else int(output_tokens)
    pin, pout = MODEL_PRICES[route_tier]
    return pricing.request_cost(inp, out, pin, pout, cached_in=cached_in, batch=batch)


def _row_energy_wh(row: dict, output_tokens: int | None = None, is_reasoning: bool | None = None) -> float:
    inp = int(num(row["input_tokens"]))
    out = int(num(row["output_tokens"])) if output_tokens is None else int(output_tokens)
    reasoning = bool(int(num(row["is_reasoning"]))) if is_reasoning is None else bool(is_reasoning)
    return sustainability.wh_per_query(inp + out, is_reasoning=reasoning)


def _fallback_output_by_tier(rows: list[dict]) -> dict[str, int]:
    non_reasoning = [r for r in rows if not bool(int(num(r["is_reasoning"]))) ]
    global_default = int(median(int(num(r["output_tokens"])) for r in non_reasoning)) if non_reasoning else 256
    out = {}
    for tier in MODEL_PRICES:
        tier_rows = [int(num(r["output_tokens"])) for r in non_reasoning if r["route_tier"] == tier]
        out[tier] = int(median(tier_rows)) if tier_rows else global_default
    return out


def _share(part: float, whole: float) -> float:
    return (part / whole * 100.0) if whole else 0.0


def _simulate_reasoning_cap(rows: list[dict], cap_frac: float) -> dict:
    total_requests = len(rows)
    reasoning_rows = [r for r in rows if bool(int(num(r["is_reasoning"]))) ]
    cap_requests = int(total_requests * cap_frac)
    if cap_requests >= len(reasoning_rows):
        return {
            "cap_pct": round(cap_frac * 100, 1),
            "binding": False,
            "capped_requests": cap_requests,
            "excess_requests": 0,
            "savings_usd_daily": 0.0,
            "savings_wh_daily": 0.0,
        }

    fallback_outputs = _fallback_output_by_tier(rows)
    ranked = sorted(
        reasoning_rows,
        key=lambda r: int(num(r["input_tokens"])) + int(num(r["output_tokens"])),
        reverse=True,
    )
    keep_ids = {id(r) for r in ranked[:cap_requests]}

    savings_usd = 0.0
    savings_wh = 0.0
    for r in reasoning_rows:
        if id(r) in keep_ids:
            continue
        route_tier = r["route_tier"]
        fallback_output = min(int(num(r["output_tokens"])), fallback_outputs[route_tier])
        current_cost = _row_cost(
            r,
            route_tier=route_tier,
            cached_in=int(num(r["cached_input_tokens"])),
            batch=bool(int(num(r["is_batch"]))),
        )
        fallback_cost = _row_cost(
            r,
            route_tier=route_tier,
            cached_in=int(num(r["cached_input_tokens"])),
            batch=bool(int(num(r["is_batch"]))),
            output_tokens=fallback_output,
        )
        current_wh = _row_energy_wh(r)
        fallback_wh = _row_energy_wh(r, output_tokens=fallback_output, is_reasoning=False)
        savings_usd += current_cost - fallback_cost
        savings_wh += current_wh - fallback_wh

    return {
        "cap_pct": round(cap_frac * 100, 1),
        "binding": True,
        "capped_requests": cap_requests,
        "excess_requests": max(0, len(reasoning_rows) - cap_requests),
        "savings_usd_daily": round(savings_usd, 2),
        "savings_wh_daily": round(savings_wh, 2),
    }


def run(verbose: bool = True) -> dict:
    rows = load_csv("token_usage.csv")
    base_cost = cascade_cost = cache_cost = opt_cost = 0.0
    total_tokens = 0
    base_energy = opt_energy = 0.0
    reasoning_requests = reasoning_tokens = reasoning_cost = reasoning_energy = 0.0

    for r in rows:
        inp = int(num(r["input_tokens"]))
        out = int(num(r["output_tokens"]))
        cached = int(num(r["cached_input_tokens"]))
        is_batch = bool(int(num(r["is_batch"])))
        route_tier = r["route_tier"]
        total = inp + out
        total_tokens += total

        lin, lout = MODEL_PRICES["large"]
        base_cost += pricing.request_cost(inp, out, lin, lout)
        cascade_cost += _row_cost(r, route_tier=route_tier, cached_in=0, batch=False)
        cache_cost += _row_cost(r, route_tier=route_tier, cached_in=cached, batch=False)
        row_opt_cost = _row_cost(r, route_tier=route_tier, cached_in=cached, batch=is_batch)
        opt_cost += row_opt_cost

        base_energy += sustainability.wh_per_query(total, is_reasoning=False)
        row_opt_energy = _row_energy_wh(r)
        opt_energy += row_opt_energy

        if bool(int(num(r["is_reasoning"]))):
            reasoning_requests += 1
            reasoning_tokens += total
            reasoning_cost += row_opt_cost
            reasoning_energy += row_opt_energy

    base_pm = pricing.dollars_per_million(base_cost, total_tokens)
    opt_pm = pricing.dollars_per_million(opt_cost, total_tokens)
    savings_pct = (1 - opt_cost / base_cost) * 100 if base_cost else 0.0
    lever_savings = {
        "Cascade routing": round(base_cost - cascade_cost, 2),
        "Prompt caching": round(cascade_cost - cache_cost, 2),
        "Batch API": round(cache_cost - opt_cost, 2),
    }
    current_reasoning_pct = reasoning_requests / len(rows) if rows else 0.0
    cap_10 = _simulate_reasoning_cap(rows, 0.10)
    recommended_cap = min(DEFAULT_REASONING_CAP, current_reasoning_pct) if current_reasoning_pct else DEFAULT_REASONING_CAP
    cap_recommended = _simulate_reasoning_cap(rows, recommended_cap)
    reasoning = {
        "request_share_pct": round(_share(reasoning_requests, len(rows)), 1),
        "token_share_pct": round(_share(reasoning_tokens, total_tokens), 1),
        "cost_share_pct": round(_share(reasoning_cost, opt_cost), 1),
        "energy_share_pct": round(_share(reasoning_energy, opt_energy), 1),
        "cap_10pct": cap_10,
        "recommended_cap": cap_recommended,
        "recommended_cap_pct": round(recommended_cap * 100, 1),
    }

    if verbose:
        print("== M2 Inference Cost Levers ==")
        print(f"requests={len(rows)}  tokens={total_tokens:,}")
        print(f"baseline  : ${base_cost:,.2f}/day   ${base_pm:.3f}/1M-token")
        print(f"optimized : ${opt_cost:,.2f}/day   ${opt_pm:.3f}/1M-token")
        print(f"savings   : {savings_pct:.1f}%  (cascade + caching + batch)")
        print(f"discount stack (batch + 100% cache): {pricing.discount_stack(batch=True, cache_hit_frac=1.0):.3f} of naive")
        print(
            "reasoning : "
            f"{reasoning['request_share_pct']:.1f}% requests, "
            f"{reasoning['cost_share_pct']:.1f}% cost, "
            f"{reasoning['energy_share_pct']:.1f}% energy"
        )
        if not cap_10["binding"]:
            print("reasoning cap @10% requests: non-binding on this dataset")
        print(
            f"recommended reasoning cap @{reasoning['recommended_cap_pct']:.1f}% requests"
            f" -> save ${cap_recommended['savings_usd_daily']:.2f}/day and {cap_recommended['savings_wh_daily']:.1f} Wh/day"
        )

    return {
        "baseline_daily": round(base_cost, 2),
        "optimized_daily": round(opt_cost, 2),
        "baseline_per_m": round(base_pm, 3),
        "optimized_per_m": round(opt_pm, 3),
        "savings_pct": round(savings_pct, 1),
        "total_tokens": total_tokens,
        "lever_savings_daily": lever_savings,
        "energy_daily_wh": round(opt_energy, 2),
        "energy_baseline_daily_wh": round(base_energy, 2),
        "reasoning": reasoning,
    }


if __name__ == "__main__":
    run()
