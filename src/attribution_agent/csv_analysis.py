from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from statistics import mean
from typing import Any, Iterable, Mapping, Sequence

from .layered_attribution import build_layered_attribution, summarize_funnel_counts
from .triggering import assess_anomaly_trigger


NumericMap = dict[str, float]

FUNNEL_STAGE_DEFINITIONS: list[tuple[str, str, str, str]] = [
    ("br", "broadcasted_orders", "demand_orders", "广播成功率"),
    ("after_broad", "after_broad_orders", "broadcasted_orders", "广播后留存率"),
    ("after_pcaa", "after_pcaa_orders", "after_broad_orders", "接驾前留存率"),
    ("after_dcaa", "after_dcaa_orders", "after_pcaa_orders", "派前留存率"),
    ("leaf", "completed_orders", "after_dcaa_orders", "完单叶子节点留存率"),
]

COUNT_COLUMNS: tuple[str, ...] = (
    "demand_orders",
    "broadcasted_orders",
    "canceled_after_broad_orders",
    "after_broad_orders",
    "pickup_cancel_orders",
    "after_pcaa_orders",
    "dispatch_cancel_orders",
    "after_dcaa_orders",
    "completed_orders",
)


@dataclass(slots=True)
class SegmentStat:
    group_value: str
    target_value: float
    baseline_value: float
    delta: float
    target_volume: float
    impact: float


class CsvFunnelAnalyzer:
    """CSV-based funnel analyzer for CR attribution."""

    def __init__(self, csv_path: str):
        self.csv_path = csv_path
        self.rows = self._load_rows(csv_path)
        self.dates = sorted({row["date"] for row in self.rows})
        if not self.rows:
            raise ValueError(f"No rows found in CSV: {csv_path}")

    @staticmethod
    def _load_rows(csv_path: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        with open(csv_path, encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                parsed = dict(row)
                for column in COUNT_COLUMNS:
                    parsed[column] = float(parsed[column])
                rows.append(parsed)
        return rows

    def dataset_overview(self) -> dict[str, Any]:
        return {
            "csv_path": self.csv_path,
            "row_count": len(self.rows),
            "date_range": {
                "start": self.dates[0],
                "end": self.dates[-1],
                "count": len(self.dates),
            },
            "cities": sorted({row["city"] for row in self.rows}),
            "merchant_count": len({row["merchant_id"] for row in self.rows}),
            "migrated_flags": sorted({row["migrated_flag"] for row in self.rows}),
            "distance_buckets": sorted({row["distance_bucket"] for row in self.rows}),
            "hour_buckets": sorted({row["hour_bucket"] for row in self.rows}),
        }

    def get_target_date(self, target_date: str | None = None) -> str:
        return target_date or self.dates[-1]

    def baseline_dates(self, target_date: str | None = None) -> list[str]:
        target = self.get_target_date(target_date)
        return [date for date in self.dates if date != target]

    def overall_daily_cr(self) -> list[dict[str, Any]]:
        aggregated = self._aggregate(["date"])
        result: list[dict[str, Any]] = []
        for date in self.dates:
            bucket = aggregated[(date,)]
            cr = self._safe_div(bucket["completed_orders"], bucket["demand_orders"])
            result.append(
                {
                    "date": date,
                    "demand_orders": int(bucket["demand_orders"]),
                    "completed_orders": int(bucket["completed_orders"]),
                    "cr": round(cr, 6),
                }
            )
        return result

    def overall_trigger_assessment(self, *, target_date: str | None = None) -> dict[str, Any]:
        target = self.get_target_date(target_date)
        aggregated = self._aggregate(["date"])
        target_bucket = aggregated[(target,)]
        baseline_bucket = self._merge_buckets(
            aggregated[(date,)] for date in self.baseline_dates(target) if (date,) in aggregated
        )
        target_summary = summarize_funnel_counts(target_bucket)
        baseline_summary = summarize_funnel_counts(baseline_bucket)
        decision = assess_anomaly_trigger(
            target_summary["overall_completion_rate"],
            baseline_summary["overall_completion_rate"],
        )
        return {
            "target_date": target,
            "scope": "overall",
            **decision.to_dict(),
        }

    def find_segment_anomalies(
        self,
        *,
        group_by: str,
        target_date: str | None = None,
        filters: Mapping[str, str] | None = None,
        top_n: int = 10,
    ) -> list[dict[str, Any]]:
        target = self.get_target_date(target_date)
        filtered_rows = self._filter_rows(filters)
        aggregated = self._aggregate(["date", group_by], rows=filtered_rows)

        segments = sorted({key[1] for key in aggregated})
        stats: list[SegmentStat] = []
        for segment in segments:
            target_bucket = aggregated.get((target, segment))
            if not target_bucket or target_bucket["demand_orders"] <= 0:
                continue

            historical_rates = []
            for date in self.baseline_dates(target):
                bucket = aggregated.get((date, segment))
                if not bucket or bucket["demand_orders"] <= 0:
                    continue
                historical_rates.append(
                    self._safe_div(bucket["completed_orders"], bucket["demand_orders"])
                )
            if not historical_rates:
                continue

            target_cr = self._safe_div(
                target_bucket["completed_orders"], target_bucket["demand_orders"]
            )
            baseline_cr = mean(historical_rates)
            delta = target_cr - baseline_cr
            impact = delta * target_bucket["demand_orders"]
            stats.append(
                SegmentStat(
                    group_value=str(segment),
                    target_value=target_cr,
                    baseline_value=baseline_cr,
                    delta=delta,
                    target_volume=target_bucket["demand_orders"],
                    impact=impact,
                )
            )

        stats.sort(key=lambda item: item.impact)
        return [
            {
                group_by: item.group_value,
                "target_cr": round(item.target_value, 6),
                "baseline_cr": round(item.baseline_value, 6),
                "delta_cr": round(item.delta, 6),
                "demand_orders": int(item.target_volume),
                "lost_completed_orders": round(item.impact, 1),
            }
            for item in stats[:top_n]
        ]

    def find_stage_contribution(
        self,
        *,
        target_date: str | None = None,
        filters: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        target = self.get_target_date(target_date)
        filtered_rows = self._filter_rows(filters)
        by_date = self._aggregate(["date"], rows=filtered_rows)
        target_bucket = by_date.get((target,))
        if not target_bucket:
            raise ValueError("No target bucket found for the given filters.")

        baseline_rates = self._baseline_stage_rates(by_date, target)
        target_rates = self._stage_rates(target_bucket)
        baseline_cr = self._product([baseline_rates[name] for name, *_ in FUNNEL_STAGE_DEFINITIONS])
        target_cr = self._product([target_rates[name] for name, *_ in FUNNEL_STAGE_DEFINITIONS])

        contributions: list[dict[str, Any]] = []
        current_rates = dict(baseline_rates)
        current_cr = baseline_cr
        for stage_name, _, _, stage_label in FUNNEL_STAGE_DEFINITIONS:
            current_rates[stage_name] = target_rates[stage_name]
            next_cr = self._product(
                [current_rates[name] for name, *_ in FUNNEL_STAGE_DEFINITIONS]
            )
            contributions.append(
                {
                    "stage": stage_name,
                    "stage_label": stage_label,
                    "baseline_rate": round(baseline_rates[stage_name], 6),
                    "target_rate": round(target_rates[stage_name], 6),
                    "contribution_to_cr_delta": round(next_cr - current_cr, 6),
                }
            )
            current_cr = next_cr

        return {
            "filters": dict(filters or {}),
            "target_date": target,
            "baseline_cr": round(baseline_cr, 6),
            "target_cr": round(target_cr, 6),
            "delta_cr": round(target_cr - baseline_cr, 6),
            "demand_orders": int(target_bucket["demand_orders"]),
            "stage_contributions": contributions,
        }

    def summarize_root_causes(self, *, target_date: str | None = None) -> dict[str, Any]:
        target = self.get_target_date(target_date)
        overall_trigger = self.overall_trigger_assessment(target_date=target)
        city_anomalies = self.find_segment_anomalies(group_by="city", target_date=target, top_n=4)
        top_city = city_anomalies[0]["city"] if city_anomalies else None

        city_trigger_summary = self._build_city_trigger_summary(target)
        merchant_anomalies = self.find_segment_anomalies(
            group_by="merchant_id",
            target_date=target,
            filters={"city": top_city} if top_city else None,
            top_n=10,
        )

        migrated_anomalies = self.find_segment_anomalies(
            group_by="migrated_flag",
            target_date=target,
            filters={"city": top_city} if top_city else None,
            top_n=4,
        )

        root_filters = {"city": top_city, "migrated_flag": "migrated"} if top_city else None
        hour_anomalies = self.find_segment_anomalies(
            group_by="hour_bucket",
            target_date=target,
            filters=root_filters,
            top_n=3,
        )
        distance_anomalies = self.find_segment_anomalies(
            group_by="distance_bucket",
            target_date=target,
            filters=root_filters,
            top_n=3,
        )

        city_stage = self.find_stage_contribution(target_date=target, filters={"city": top_city})
        migrated_stage = self.find_stage_contribution(target_date=target, filters=root_filters)
        layered_attribution = self.find_layered_attribution(
            target_date=target,
            filters=root_filters,
        )

        return {
            "target_date": target,
            "dataset_overview": self.dataset_overview(),
            "daily_cr": self.overall_daily_cr(),
            "trigger_assessment": overall_trigger,
            "city_trigger_summary": city_trigger_summary,
            "city_anomalies": city_anomalies,
            "merchant_anomalies": merchant_anomalies,
            "migrated_anomalies": migrated_anomalies,
            "hour_anomalies": hour_anomalies,
            "distance_anomalies": distance_anomalies,
            "city_stage_contribution": city_stage,
            "root_segment_stage_contribution": migrated_stage,
            "root_segment_layered_attribution": layered_attribution,
        }

    def find_layered_attribution(
        self,
        *,
        target_date: str | None = None,
        filters: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        target = self.get_target_date(target_date)
        filtered_rows = self._filter_rows(filters)
        target_rows = [row for row in filtered_rows if row["date"] == target]
        baseline_rows = [row for row in filtered_rows if row["date"] in self.baseline_dates(target)]
        target_summary = self._summarize_rows(target_rows)
        baseline_summary = self._summarize_rows(baseline_rows)
        return {
            "filters": dict(filters or {}),
            "target_date": target,
            **build_layered_attribution(target_summary, baseline_summary),
        }

    def _filter_rows(self, filters: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
        if not filters:
            return self.rows
        return [
            row
            for row in self.rows
            if all(str(row.get(column)) == str(value) for column, value in filters.items())
        ]

    def _aggregate(
        self,
        group_by: Sequence[str],
        *,
        rows: Iterable[Mapping[str, Any]] | None = None,
    ) -> dict[tuple[Any, ...], NumericMap]:
        result: dict[tuple[Any, ...], NumericMap] = defaultdict(
            lambda: {column: 0.0 for column in COUNT_COLUMNS}
        )
        for row in rows or self.rows:
            key = tuple(row[column] for column in group_by)
            bucket = result[key]
            for column in COUNT_COLUMNS:
                bucket[column] += float(row[column])
        return result

    def _build_city_trigger_summary(self, target_date: str) -> list[dict[str, Any]]:
        aggregated = self._aggregate(["date", "city"])
        output: list[dict[str, Any]] = []
        cities = sorted({row["city"] for row in self.rows})
        for city in cities:
            target_bucket = aggregated.get((target_date, city))
            if not target_bucket:
                continue
            baseline_bucket = self._merge_buckets(
                aggregated[(date, city)]
                for date in self.baseline_dates(target_date)
                if (date, city) in aggregated
            )
            target_summary = summarize_funnel_counts(target_bucket)
            baseline_summary = summarize_funnel_counts(baseline_bucket)
            decision = assess_anomaly_trigger(
                target_summary["overall_completion_rate"],
                baseline_summary["overall_completion_rate"],
            )
            output.append(
                {
                    "city": city,
                    **decision.to_dict(),
                }
            )
        output.sort(key=lambda item: item["delta_pp"])
        return output

    def _summarize_rows(self, rows: Iterable[Mapping[str, Any]]) -> dict[str, float]:
        bucket = {column: 0.0 for column in COUNT_COLUMNS}
        for row in rows:
            for column in COUNT_COLUMNS:
                bucket[column] += float(row[column])
        return bucket

    def _merge_buckets(self, buckets: Iterable[Mapping[str, float]]) -> dict[str, float]:
        merged = {column: 0.0 for column in COUNT_COLUMNS}
        for bucket in buckets:
            for column in COUNT_COLUMNS:
                merged[column] += float(bucket[column])
        return merged

    def _baseline_stage_rates(
        self,
        by_date: Mapping[tuple[Any, ...], NumericMap],
        target_date: str,
    ) -> dict[str, float]:
        baseline: dict[str, float] = {}
        for stage_name, numerator, denominator, _ in FUNNEL_STAGE_DEFINITIONS:
            historical = []
            for date in self.baseline_dates(target_date):
                bucket = by_date.get((date,))
                if not bucket or bucket[denominator] <= 0:
                    continue
                historical.append(self._safe_div(bucket[numerator], bucket[denominator]))
            baseline[stage_name] = mean(historical)
        return baseline

    def _stage_rates(self, bucket: Mapping[str, float]) -> dict[str, float]:
        return {
            stage_name: self._safe_div(bucket[numerator], bucket[denominator])
            for stage_name, numerator, denominator, _ in FUNNEL_STAGE_DEFINITIONS
        }

    @staticmethod
    def _product(values: Sequence[float]) -> float:
        result = 1.0
        for value in values:
            result *= value
        return result

    @staticmethod
    def _safe_div(numerator: float, denominator: float) -> float:
        return numerator / denominator if denominator else 0.0
