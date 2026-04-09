from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class TriggerDecision:
    target_value: float
    baseline_value: float
    delta_rate: float
    delta_pp: float
    threshold_rate: float
    threshold_pp: float
    triggered: bool
    severity: str

    def to_dict(self) -> dict[str, float | bool | str]:
        return {
            "target_value": round(self.target_value, 6),
            "baseline_value": round(self.baseline_value, 6),
            "delta_rate": round(self.delta_rate, 6),
            "delta_pp": round(self.delta_pp, 4),
            "threshold_rate": round(self.threshold_rate, 6),
            "threshold_pp": round(self.threshold_pp, 4),
            "triggered": self.triggered,
            "severity": self.severity,
        }


def assess_anomaly_trigger(
    target_value: float,
    baseline_value: float,
    *,
    threshold_rate: float = -0.02,
) -> TriggerDecision:
    delta_rate = target_value - baseline_value
    severity = "normal"
    if delta_rate <= threshold_rate * 2:
        severity = "critical"
    elif delta_rate <= threshold_rate:
        severity = "significant"
    elif delta_rate < 0:
        severity = "watch"

    return TriggerDecision(
        target_value=target_value,
        baseline_value=baseline_value,
        delta_rate=delta_rate,
        delta_pp=delta_rate * 100,
        threshold_rate=threshold_rate,
        threshold_pp=threshold_rate * 100,
        triggered=delta_rate <= threshold_rate,
        severity=severity,
    )
