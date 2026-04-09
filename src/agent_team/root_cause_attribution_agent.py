"""Root Cause Attribution Sub-Agent: Responsible for deep-dive root cause analysis."""

from __future__ import annotations

import json
from typing import Any

from ..attribution_agent.csv_analysis import CsvFunnelAnalyzer
from .base import BaseSubAgent, SubAgentResult, SubAgentTask


class RootCauseAttributionSubAgent(BaseSubAgent):
    """Root Cause Attribution Agent does deep-dive analysis to find the root cause."""

    role_name = "root_cause_attributor"
    role_description = (
        "负责深度归因分析，基于异常检测结果继续下钻，"
        "分析迁移分组、时段分布、距离桶分布和漏斗各环节贡献，"
        "输出两层归因结论，找到根因所在环节。"
    )

    def __init__(self, model_client, csv_path: str):
        super().__init__(model_client)
        self.analyzer = CsvFunnelAnalyzer(csv_path)
        self.csv_path = csv_path

    def execute(self, task: SubAgentTask) -> SubAgentResult:
        """Execute deep attribution analysis."""
        try:
            target_date = task.context.get("target_date")
            priority_segments = task.context.get("priority_segments", [])

            # Get full root cause summary from analyzer
            root_cause_summary = self.analyzer.summarize_root_causes(
                target_date=target_date
            )

            # If we have specific priority segments, do additional targeted analysis
            targeted_results: dict[str, Any] = {}
            for seg in priority_segments:
                if seg.get("type") == "city" and seg.get("name"):
                    filters = {"city": seg["name"]}
                    seg["layered_attribution"] = self.analyzer.find_layered_attribution(
                        target_date=target_date, filters=filters
                    )
                    seg["stage_contribution"] = self.analyzer.find_stage_contribution(
                        target_date=target_date, filters=filters
                    )
                    targeted_results[seg["name"]] = {
                        "layered_attribution": seg["layered_attribution"],
                        "stage_contribution": seg["stage_contribution"],
                    }

            # Add migrated vs non-migrated comparison for top city
            if root_cause_summary.get("city_anomalies"):
                top_city = root_cause_summary["city_anomalies"][0]["city"]
                migrated_result = self.analyzer.find_segment_anomalies(
                    group_by="migrated_flag", target_date=target_date, filters={"city": top_city}
                )
                root_cause_summary["migrated_comparison"] = migrated_result

            # Model synthesis
            prompt = self._build_prompt(
                root_cause_summary, targeted_results, task.instruction
            )
            response = self.model_client.chat_json(
                [{"role": "user", "content": prompt}], temperature=0
            )

            return SubAgentResult(
                task_id=task.task_id,
                role=self.role_name,
                success=True,
                output={
                    "root_cause_summary": root_cause_summary,
                    "targeted_analysis": targeted_results,
                    "root_cause_conclusion": response.get("root_cause_conclusion", {}),
                    "dominant_segment": response.get("dominant_segment"),
                    "dominant_stage": response.get("dominant_stage"),
                    "business_interpretation": response.get("business_interpretation", ""),
                },
                message="Root cause attribution completed successfully.",
            )
        except Exception as e:
            return SubAgentResult(
                task_id=task.task_id,
                role=self.role_name,
                success=False,
                error=str(e),
            )

    def _build_prompt(
        self,
        root_cause_summary: dict[str, Any],
        targeted_results: dict[str, Any],
        instruction: str,
    ) -> str:
        return (
            "你是资深归因分析师，请基于以下分析结果，给出根因结论。\n\n"
            f"用户指令: {instruction}\n\n"
            f"根因汇总:\n{json.dumps(root_cause_summary, ensure_ascii=False, indent=2)}\n\n"
            f"目标分析结果:\n{json.dumps(targeted_results, ensure_ascii=False, indent=2)}\n\n"
            "请严格输出 JSON，包含以下字段:\n"
            "{\n"
            '  "root_cause_conclusion": {"city": "异常城市", "company": "top异常公司", "migrated_group": "是否迁移组问题", "time_bucket": "哪个时段异常显著", "distance_bucket": "哪个距离范围异常显著"},\n'
            '  "dominant_segment": "最主要的异常维度",\n'
            '  "dominant_stage": "CR下降最主要的漏斗环节（br/after_broad/after_pcaa/after_dcaa/leaf）",\n'
            '  "business_interpretation": "用业务语言解释这个根因意味着什么可能的问题"\n'
            "}\n"
        )
