"""M3 - Purchasing Strategy: break-even, tier choice, spot-checkpoint sim.

Run: python missions/m3_purchasing.py
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from missions._common import load_csv, num, catalog_by_type
from finops import pricing

DAYS = 30
LEGACY_SPOT_INTERRUPT_RATE = 0.05


def _legacy_recommend_tier(hours_per_day: float, interruptible: bool, reserved_discount: float = 0.45) -> str:
    duty = max(0.0, hours_per_day) / 24.0
    be = pricing.break_even_utilization(reserved_discount)
    if interruptible and hours_per_day < 24:
        return "spot"
    if duty >= be:
        return "reserved"
    return "on_demand"


def _cost_for_tier(
    tier: str,
    gpu_hours: float,
    catalog_row: dict,
    gpu_type: str,
    reserved_term: str = "3yr",
    interrupt_rate: float | None = None,
) -> float:
    od = num(catalog_row["on_demand_hr"])
    if tier == "spot":
        sim = pricing.spot_checkpoint_cost(
            gpu_hours,
            num(catalog_row["spot_hr"]),
            od,
            interrupt_rate=pricing.spot_interrupt_rate(gpu_type) if interrupt_rate is None else interrupt_rate,
        )
        return sim["spot_cost"]
    if tier == "reserved":
        key = "reserved_1yr_hr" if reserved_term == "1yr" else "reserved_3yr_hr"
        return gpu_hours * num(catalog_row[key])
    return gpu_hours * od


def run(verbose: bool = True) -> dict:
    jobs = load_csv("workloads.csv")
    cat = catalog_by_type()
    on_demand_monthly = legacy_optimized_monthly = optimized_monthly = 0.0
    recs = []

    for j in jobs:
        gtype = j["gpu_type"]
        ngpu = int(num(j["num_gpus"]))
        hpd = num(j["hours_per_day"])
        job_days = num(j["days"])
        interruptible = bool(int(num(j["interruptible"])))
        c = cat[gtype]
        gpu_hours = hpd * DAYS * ngpu
        od = num(c["on_demand_hr"])
        on_demand_cost = gpu_hours * od

        legacy_tier = _legacy_recommend_tier(hpd, interruptible)
        legacy_cost = _cost_for_tier(
            legacy_tier,
            gpu_hours,
            c,
            gtype,
            reserved_term="3yr",
            interrupt_rate=LEGACY_SPOT_INTERRUPT_RATE,
        )

        reserved_discount = 1.0 - num(c["reserved_3yr_hr"]) / od if od > 0 else 0.45
        tier = pricing.recommend_tier(
            hpd,
            interruptible,
            reserved_discount=reserved_discount,
            gpu_type=gtype,
        )
        reserved_term = ""
        if tier == "reserved":
            reserved_term = pricing.choose_reserved_term(
                hpd,
                job_days,
                od,
                num(c["reserved_1yr_hr"]),
                num(c["reserved_3yr_hr"]),
            )
        current_interrupt_rate = pricing.spot_interrupt_rate(gtype)
        opt_cost = _cost_for_tier(
            tier,
            gpu_hours,
            c,
            gtype,
            reserved_term=reserved_term or "3yr",
            interrupt_rate=current_interrupt_rate,
        )

        on_demand_monthly += on_demand_cost
        legacy_optimized_monthly += legacy_cost
        optimized_monthly += opt_cost
        recs.append({
            "job_id": j["job_id"],
            "gpu_type": gtype,
            "tier": tier,
            "reserved_term": reserved_term,
            "interrupt_rate": round(current_interrupt_rate, 3),
            "on_demand": round(on_demand_cost),
            "legacy_optimized": round(legacy_cost),
            "optimized": round(opt_cost),
            "candidate_1yr": round(gpu_hours * num(c["reserved_1yr_hr"])),
            "candidate_3yr": round(gpu_hours * num(c["reserved_3yr_hr"])),
        })

    savings = on_demand_monthly - optimized_monthly
    savings_pct = savings / on_demand_monthly * 100 if on_demand_monthly else 0.0
    policy_delta = legacy_optimized_monthly - optimized_monthly
    term_counts = {
        "1yr": sum(1 for r in recs if r["reserved_term"] == "1yr"),
        "3yr": sum(1 for r in recs if r["reserved_term"] == "3yr"),
    }

    if verbose:
        print("== M3 Purchasing Strategy ==")
        print(f"break-even utilization @ 45% reserved discount = {pricing.break_even_utilization(0.45):.0%}")
        print(f"{'job':18}{'gpu':7}{'tier':11}{'term':7}{'on-demand':>12}{'optimized':>12}")
        for r in recs:
            term = r["reserved_term"] or "-"
            print(f"{r['job_id']:18}{r['gpu_type']:7}{r['tier']:11}{term:7}${r['on_demand']:>11,}${r['optimized']:>11,}")
        print(
            f"\nmonthly: on-demand ${on_demand_monthly:,.0f} -> optimized ${optimized_monthly:,.0f}"
            f"  ({savings_pct:.1f}% saved)"
        )
        print(
            f"policy delta vs legacy heuristic: ${policy_delta:,.0f}/month"
            f"  | reserved terms 1yr={term_counts['1yr']}, 3yr={term_counts['3yr']}"
        )

    return {
        "recommendations": recs,
        "on_demand_monthly": round(on_demand_monthly),
        "legacy_optimized_monthly": round(legacy_optimized_monthly),
        "optimized_monthly": round(optimized_monthly),
        "savings_pct": round(savings_pct, 1),
        "policy_delta_monthly": round(policy_delta),
        "reserved_term_counts": term_counts,
    }


if __name__ == "__main__":
    run()
