#!/usr/bin/env python3
"""Zero-DSL stdlib toolkit imported directly by the agent's short /app/work/calc.py script.
Eliminates bulky JSON-schema transcription while keeping exact scheduling, power/MDE, and cost math.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bookings import allocate  # noqa: E402,F401
from plan_stats import (  # noqa: E402,F401
    t_power_paired,
    t_power_two_sample,
    solve_n,
    solve_mde,
    convert_unit,
)


def cost_ledger(lines, budget=None, currency='CNY', missing_prices=None):
    """Compute exact itemized cost sum and conservative headroom check.

    lines: list of (label, qty, unit_price_or_None)
    Returns dict with total, items, is_lower_bound, headroom, warnings.
    """
    missing = list(missing_prices or [])
    items = []
    total = 0.0
    for label, qty, price in lines:
        if price is None:
            if label not in missing:
                missing.append(label)
            items.append({'item': label, 'qty': qty, 'unit_price': None, 'amount': None})
        else:
            amt = round(float(qty) * float(price), 4)
            total += amt
            items.append({'item': label, 'qty': qty, 'unit_price': float(price), 'amount': amt})
    total = round(total, 4)
    headroom = round(float(budget) - total, 4) if budget is not None else None
    warns = []
    if budget is not None and total > budget + 1e-9:
        warns.append(f'OVER BUDGET: {total} > {budget} {currency} (shortfall {round(total - budget, 4)})')
    if missing:
        warns.append(f'LOWER BOUND: missing price(s) for {missing}')
        if headroom is not None and headroom >= 0 and headroom < 0.10 * float(budget):
            warns.append(f'LOW HEADROOM ({headroom} {currency} < 10% of {budget}) with unquoted item(s) {missing}')
    return {
        'total_cost': total,
        'currency': currency,
        'budget': budget,
        'headroom': headroom,
        'is_lower_bound': bool(missing),
        'missing_prices': missing,
        'items': items,
        'warnings': warns,
    }


def check_domain(name, value, values=None, lo=None, hi=None, step=None):
    """Check one parameter against a finite domain; return (ok, msg, nearest)."""
    if values is not None:
        if any((isinstance(value, (int, float)) and isinstance(x, (int, float)) and abs(value - x) < 1e-9)
               or str(value) == str(x) for x in values):
            return True, f'{name}={value} in {values}', value
        nums = [x for x in values if isinstance(x, (int, float))]
        near = min(nums, key=lambda x: abs(x - value)) if (nums and isinstance(value, (int, float))) else None
        return False, f'{name}={value} OUTSIDE {values} (nearest {near})', near
    if lo is not None and value < lo - 1e-9:
        return False, f'{name}={value} < min {lo}', lo
    if hi is not None and value > hi + 1e-9:
        return False, f'{name}={value} > max {hi}', hi
    if step and lo is not None:
        grid = round(lo + round((value - lo) / step) * step, 10)
        if abs(grid - value) > 1e-6:
            return False, f'{name}={value} off step {step} (nearest {grid})', grid
    return True, f'{name}={value} in [{lo}, {hi}]', value


def power_summary(delta, sd, n_values=(3, 4, 5, 6), alpha=0.05, paired=True, arms=2, target_power=0.80):
    """Exact noncentral-t power & MDE table (matches scipy.stats.nct to ~1e-8)."""
    n_comp = max(1, arms - 1)
    a_adj = alpha / n_comp if arms > 2 else alpha
    d = abs(float(delta)) / float(sd)
    fn = t_power_paired if paired else t_power_two_sample
    rows = []
    for n in n_values:
        pw = round(fn(n, d, a_adj, True), 5)
        mde = round(solve_mde(fn, n, a_adj, target_power) * float(sd), 4)
        rows.append({'n': n, 'power': pw, 'mde_at_target': mde})
    req_n, req_pw = solve_n(fn, d, a_adj, target_power)
    return {
        'test': 'paired_t' if paired else 'two_sample_t',
        'arms': arms,
        'alpha_per_comp': round(a_adj, 5),
        'effect_d': round(d, 4),
        'target_power': target_power,
        'required_n': req_n,
        'achieved_power_at_req': req_pw,
        'table': rows,
    }


def schedule_exclusive(steps, resources, deadline=math.inf, time_per_day=24.0):
    """Thin wrapper around bookings.allocate returning minimum-makespan schedule & diagnosis."""
    return allocate({'steps': steps}, resources, time_per_day, deadline)
