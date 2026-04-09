from __future__ import annotations

from typing import Any


def safe_rate(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


def summarize_funnel_counts(summary: dict[str, float]) -> dict[str, float]:
    demand = summary["demand_orders"]
    broadcasted = summary["broadcasted_orders"]
    canceled_after_broad = summary["canceled_after_broad_orders"]
    after_broad = summary["after_broad_orders"]
    pickup_cancel = summary["pickup_cancel_orders"]
    after_pcaa = summary["after_pcaa_orders"]
    dispatch_cancel = summary["dispatch_cancel_orders"]
    after_dcaa = summary["after_dcaa_orders"]
    completed = summary["completed_orders"]

    return {
        "demand_orders": float(demand),
        "broadcasted_orders": float(broadcasted),
        "canceled_after_broad_orders": float(canceled_after_broad),
        "after_broad_orders": float(after_broad),
        "pickup_cancel_orders": float(pickup_cancel),
        "after_pcaa_orders": float(after_pcaa),
        "dispatch_cancel_orders": float(dispatch_cancel),
        "after_dcaa_orders": float(after_dcaa),
        "completed_orders": float(completed),
        "br_rate": safe_rate(broadcasted, demand),
        "cba_after_broad_rate": safe_rate(canceled_after_broad, broadcasted),
        "pcaa_rate": safe_rate(pickup_cancel, after_broad),
        "dcaa_rate": safe_rate(dispatch_cancel, after_pcaa),
        "cr_leaf_rate": safe_rate(completed, after_dcaa),
        "ar_rate": safe_rate(completed, after_broad),
        "overall_completion_rate": safe_rate(completed, demand),
    }


def compute_first_level_contributions(
    target_summary: dict[str, float],
    baseline_summary: dict[str, float],
) -> list[dict[str, Any]]:
    br_t = target_summary["br_rate"]
    br_b = baseline_summary["br_rate"]
    keep_cba_t = 1 - target_summary["cba_after_broad_rate"]
    keep_cba_b = 1 - baseline_summary["cba_after_broad_rate"]
    ar_t = target_summary["ar_rate"]
    ar_b = baseline_summary["ar_rate"]

    total_gap = target_summary["overall_completion_rate"] - baseline_summary[
        "overall_completion_rate"
    ]
    effects = {
        "BR": (br_t - br_b) * keep_cba_b * ar_b,
        "CBA_after_broad": br_t * (keep_cba_t - keep_cba_b) * ar_b,
        "AR": br_t * keep_cba_t * (ar_t - ar_b),
    }
    return _format_effects(effects, total_gap)


def compute_second_level_contributions(
    target_summary: dict[str, float],
    baseline_summary: dict[str, float],
) -> list[dict[str, Any]]:
    br_t = target_summary["br_rate"]
    keep_cba_t = 1 - target_summary["cba_after_broad_rate"]
    keep_pcaa_t = 1 - target_summary["pcaa_rate"]
    keep_pcaa_b = 1 - baseline_summary["pcaa_rate"]
    keep_dcaa_t = 1 - target_summary["dcaa_rate"]
    keep_dcaa_b = 1 - baseline_summary["dcaa_rate"]
    cr_t = target_summary["cr_leaf_rate"]
    cr_b = baseline_summary["cr_leaf_rate"]

    ar_effect_total = br_t * keep_cba_t * (
        target_summary["ar_rate"] - baseline_summary["ar_rate"]
    )
    effects = {
        "PCAA": br_t * keep_cba_t * ((keep_pcaa_t - keep_pcaa_b) * keep_dcaa_b * cr_b),
        "DCAA": br_t * keep_cba_t * (keep_pcaa_t * (keep_dcaa_t - keep_dcaa_b) * cr_b),
        "CR": br_t * keep_cba_t * keep_pcaa_t * keep_dcaa_t * (cr_t - cr_b),
    }
    return _format_effects(effects, ar_effect_total)


def build_layered_attribution(
    target_summary: dict[str, float],
    baseline_summary: dict[str, float],
) -> dict[str, Any]:
    normalized_target = summarize_funnel_counts(target_summary)
    normalized_baseline = summarize_funnel_counts(baseline_summary)
    return {
        "overall_metric": "overall_completion_rate",
        "definition": "Overall = BR * (1 - CBA_after_broad) * AR; AR = (1 - PCAA) * (1 - DCAA) * CR",
        "first_level": compute_first_level_contributions(
            normalized_target, normalized_baseline
        ),
        "second_level": compute_second_level_contributions(
            normalized_target, normalized_baseline
        ),
        "target_summary": _round_summary(normalized_target),
        "baseline_summary": _round_summary(normalized_baseline),
    }


def _format_effects(effects: dict[str, float], denominator: float) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for factor, effect in effects.items():
        share = safe_rate(effect, denominator) if abs(denominator) > 1e-12 else 0.0
        items.append(
            {
                "factor": factor,
                "effect_pp": round(effect * 100, 4),
                "share_pct": round(share * 100, 2),
            }
        )
    items.sort(key=lambda item: abs(item["effect_pp"]), reverse=True)
    return items


def _round_summary(summary: dict[str, float]) -> dict[str, float]:
    return {key: round(value, 6) for key, value in summary.items()}
