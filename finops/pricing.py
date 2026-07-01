"""Pricing & purchasing economics - measure in $/1M-token, not $/GPU-hr.

Figures are June-2026 as-of snapshots from the deck's RESEARCH dossier; treat
live prices as fast-moving (re-baseline before each cohort).
"""
from __future__ import annotations

SPOT_INTERRUPT_RATES = {
    "H100": 0.03,
    "H200": 0.02,
    "A100": 0.05,
    "A10G": 0.08,
    "L4": 0.07,
    "B200": 0.02,
    "MI300X": 0.04,
}


def request_cost(
    input_tok: int,
    output_tok: int,
    price_in_per_m: float,
    price_out_per_m: float,
    cached_in: int = 0,
    cache_discount: float = 0.10,
    batch: bool = False,
    batch_discount: float = 0.50,
) -> float:
    """USD cost of a single request. Cached input billed at cache_discount x price."""
    cached_in = min(max(0, cached_in), input_tok)
    uncached_in = input_tok - cached_in
    cost = (
        (uncached_in / 1e6) * price_in_per_m
        + (cached_in / 1e6) * price_in_per_m * cache_discount
        + (output_tok / 1e6) * price_out_per_m
    )
    if batch:
        cost *= batch_discount
    return cost


def dollars_per_million(total_cost_usd: float, total_tokens: int) -> float:
    """Aggregate unit economics: $ per 1,000,000 tokens served."""
    if total_tokens <= 0:
        return 0.0
    return total_cost_usd / (total_tokens / 1e6)


def discount_stack(
    batch: bool = False,
    cache_hit_frac: float = 0.0,
    batch_discount: float = 0.50,
    cache_discount: float = 0.10,
) -> float:
    """Effective fraction of the naive bill after stacking discounts.

    Discounts multiply: cache applies to the cached share of input, batch to the
    whole bill. batch + 100% cache-hit -> 0.5 * 0.1 = 0.05.
    """
    cache_mult = cache_hit_frac * cache_discount + (1.0 - cache_hit_frac)
    batch_mult = batch_discount if batch else 1.0
    return cache_mult * batch_mult


def break_even_utilization(discount_frac: float) -> float:
    """Utilization at which a commitment pays off ~= 1 - discount."""
    return max(0.0, min(1.0, 1.0 - discount_frac))


def spot_interrupt_rate(gpu_type: str | None) -> float:
    """Expected hourly interruption rate for spot by GPU type."""
    return SPOT_INTERRUPT_RATES.get(gpu_type or "", 0.06)


def choose_reserved_term(
    hours_per_day: float,
    job_days: float,
    on_demand_hr: float,
    reserved_1yr_hr: float,
    reserved_3yr_hr: float,
) -> str:
    """Pick a reserved term using duty-cycle margin and job stability."""
    if on_demand_hr <= 0:
        return "1yr"
    duty = max(0.0, hours_per_day) / 24.0
    d1 = max(0.0, 1.0 - reserved_1yr_hr / on_demand_hr)
    d3 = max(0.0, 1.0 - reserved_3yr_hr / on_demand_hr)
    be1 = break_even_utilization(d1)
    be3 = break_even_utilization(d3)
    if job_days >= 30 and duty - be3 >= 0.18:
        return "3yr"
    if duty >= be1 and job_days >= 21:
        return "1yr"
    return "1yr"


def recommend_tier(
    hours_per_day: float,
    interruptible: bool,
    reserved_discount: float = 0.45,
    gpu_type: str | None = None,
    interrupt_rate: float | None = None,
) -> str:
    """Pick a purchasing tier from duty cycle and interruptibility.

    The returned tier stays in the original lab vocabulary so verify.py and the
    instructor tests continue to work unchanged.
    """
    duty = max(0.0, hours_per_day) / 24.0
    be = break_even_utilization(reserved_discount)
    rate = interrupt_rate if interrupt_rate is not None else spot_interrupt_rate(gpu_type)
    if interruptible and hours_per_day < 24 and rate <= 0.12:
        return "spot"
    if duty >= be:
        return "reserved"
    return "on_demand"


def spot_checkpoint_cost(
    job_hours: float,
    spot_hr: float,
    on_demand_hr: float,
    interrupt_rate: float = 0.05,
    ckpt_overhead_frac: float = 0.03,
    rework_hours_per_interrupt: float = 0.5,
) -> dict:
    """Effective cost of running a checkpointable job on spot vs on-demand."""
    expected_interrupts = job_hours * interrupt_rate
    rework_hours = expected_interrupts * rework_hours_per_interrupt
    effective_hours = job_hours * (1.0 + ckpt_overhead_frac) + rework_hours
    spot_cost = effective_hours * spot_hr
    on_demand_cost = job_hours * on_demand_hr
    savings_pct = (1.0 - spot_cost / on_demand_cost) * 100.0 if on_demand_cost > 0 else 0.0
    return {
        "spot_effective_hours": round(effective_hours, 2),
        "spot_cost": round(spot_cost, 2),
        "on_demand_cost": round(on_demand_cost, 2),
        "savings_pct": round(savings_pct, 1),
    }
