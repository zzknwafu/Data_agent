"""Anomaly Detector Sub-Agent: Responsible for identifying abnormal dates and segments.

Detection is done by deterministic code, LLM only does final interpretation and prioritization.
Follows: code for facts, Agent for interpretation.
"""

from __future__ import annotations

import json
from typing import Any

from ..attribution_agent.csv_analysis import CsvFunnelAnalyzer
from .base import BaseSubAgent, SubAgentResult, SubAgentTask


class AnomalyDetectorSubAgent(BaseSubAgent):
    """Anomaly Detector identifies which date has significant abnormality and which segments are affected.

    **Detection calculation: deterministic code**
    **Interpretation: LLM**
    """

    role_name = "anomaly_detector"
    role_description = (
        "确定性代码完成异常检测，基于触发规则判断是否达到显著阈值，"
        "找出异常城市和异常公司排序，LLM做结论整理和优先级建议。"
    )

    def __init__(self, model_client, csv_path: str):
        super().__init__(model_client)
        self.analyzer = CsvFunnelAnalyzer(csv_path)
        self.csv_path = csv_path

    def execute(self, task: SubAgentTask) -> SubAgentResult:
        """Execute anomaly detection.

        - Trigger assessment: deterministic code
        - Find segment anomalies: deterministic code
        - Structured conclusion: LLM
        """
        try:
            target_date = task.context.get("target_date")
            preliminary_obs = task.context.get("preliminary_observations", [])

            # Get trigger assessment (DETERMINISTIC CODE)
            trigger_result = self.analyzer.overall_trigger_assessment(target_date=target_date)
            target_date = trigger_result.get("target_date", target_date)

            if not trigger_result["triggered"]:
                return SubAgentResult(
                    task_id=task.task_id,
                    role=self.role_name,
                    success=True,
                    output={
                        "trigger_result": trigger_result,
                        "anomalies_found": False,
                        "should_proceed_to_attribution": False,
                        "message": "整体CR异动未达到触发阈值，不需要进一步分析。",
                    },
                    message="Trigger check completed, no significant anomaly found.",
                )

            # Find top anomalies by city (DETERMINISTIC CODE)
            city_anomalies = self.analyzer.find_segment_anomalies(
                group_by="city", target_date=target_date, top_n=5
            )

            # Find top anomalies by company (DETERMINISTIC CODE)
            company_anomalies = self.analyzer.find_segment_anomalies(
                group_by="merchant_id", target_date=target_date, top_n=10
            )

            # Extract structured segments from deterministic results (still deterministic)
            top_anomaly_segments = self._extract_top_segments(
                city_anomalies, company_anomalies
            )

            # Priority order is already determined by sorting in code
            # LLM only does natural language summary and confirmation
            prompt = self._build_prompt(
                trigger_result, city_anomalies, company_anomalies, top_anomaly_segments, task.instruction
            )
            response = self.model_client.chat_json(
                [{"role": "user", "content": prompt}], temperature=0
            )

            analysis_summary = response.get("analysis_summary", "") or self._compose_default_summary(
                trigger_result, city_anomalies
            )

            # Already sorted by contribution, just keep it
            priority_order = [seg["name"] for seg in top_anomaly_segments]

            return SubAgentResult(
                task_id=task.task_id,
                role=self.role_name,
                success=True,
                output={
                    "trigger_result": trigger_result,
                    "city_anomalies": city_anomalies,
                    "company_anomalies": company_anomalies,
                    "analysis_summary": analysis_summary,
                    "top_anomaly_segments": top_anomaly_segments,
                    "should_proceed_to_attribution": True,
                    "priority_order": priority_order,
                },
                message="Anomaly detection completed (detection by code, summary by LLM).",
            )
        except Exception as e:
            return SubAgentResult(
                task_id=task.task_id,
                role=self.role_name,
                success=False,
                error=str(e),
            )

    def _extract_top_segments(
        self,
        city_anomalies: dict[str, Any],
        company_anomalies: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Extract top anomaly segments from deterministic results - 100% code."""
        segments: list[dict[str, Any]] = []

        # Add top cities sorted by contribution
        for city in city_anomalies.get("anomalies", [])[:3]:
            segments.append({
                "type": "city",
                "name": city.get("city", "unknown"),
                "cr_change_pct": city.get("cr_change_pct", 0),
                "abs_contribution": city.get("abs_contribution", 0),
            })

        # Add top companies sorted by contribution
        for comp in company_anomalies.get("anomalies", [])[:5]:
            segments.append({
                "type": "company",
                "name": comp.get("merchant_id", "unknown"),
                "cr_change_pct": comp.get("cr_change_pct", 0),
                "abs_contribution": comp.get("abs_contribution", 0),
            })

        # Sort by absolute contribution (descending)
        segments.sort(key=lambda x: abs(x.get("abs_contribution", 0)), reverse=True)
        return segments

    def _compose_default_summary(
        self,
        trigger_result: dict[str, Any],
        city_anomalies: dict[str, Any],
    ) -> str:
        """Fallback default summary if LLM doesn't return one - deterministic."""
        target_date = trigger_result.get("target_date", "未知日期")
        overall_delta = trigger_result.get("overall_delta_pct", 0)
        top_cities = [c.get("city", "") for c in city_anomalies.get("anomalies", [])[:2]]

        summary = f"{target_date} 整体CR下降 {overall_delta:.1f}%，达到触发阈值。"
        if top_cities:
            summary += f" 异常主要集中在: {', '.join(top_cities)}。"
        return summary

    def _build_prompt(
        self,
        trigger_result: dict[str, Any],
        city_anomalies: dict[str, Any],
        company_anomalies: dict[str, Any],
        top_anomaly_segments: list[dict[str, Any]],
        instruction: str,
    ) -> str:
        return (
            "请基于以下已经计算好的异常检测结果，输出一句话总结确认。\n"
            "所有计算已经由确定性代码完成，你只需要做总结确认。\n\n"
            f"用户指令: {instruction}\n\n"
            f"整体触发评估:\n{json.dumps(trigger_result, ensure_ascii=False, indent=2)}\n\n"
            f"提取出的Top异常片段:\n{json.dumps(top_anomaly_segments, ensure_ascii=False, indent=2)}\n\n"
            "请严格输出 JSON，包含以下字段:\n"
            "{\n"
            '  "analysis_summary": "一句话总结当前异常情况，包括是否显著、主要集中在哪些城市"\n'
            "}\n"
        )
