"""Quality Review Sub-Agent: Reviews the entire analysis for quality and consistency."""

from __future__ import annotations

import json
from typing import Any

from .base import BaseSubAgent, SubAgentResult, SubAgentTask


class QualityReviewSubAgent(BaseSubAgent):
    """Quality Review Agent checks the entire analysis for completeness, consistency, and confidence."""

    role_name = "quality_reviewer"
    role_description = (
        "负责最终质量审核，检查分析过程是否完整，结论是否一致，"
        "给出置信度评分，补充遗漏排查点，提供复审建议。"
    )

    def __init__(self, model_client):
        super().__init__(model_client)

    def execute(self, task: SubAgentTask) -> SubAgentResult:
        """Review the entire analysis workflow."""
        try:
            all_results = task.context.get("all_previous_results", {})

            prompt = self._build_review_prompt(all_results, task.instruction)
            response = self.model_client.chat_json(
                [{"role": "user", "content": prompt}], temperature=0
            )

            return SubAgentResult(
                task_id=task.task_id,
                role=self.role_name,
                success=True,
                output={
                    "overall_confidence": response.get("overall_confidence", 0),
                    "is_analysis_complete": response.get("is_analysis_complete", True),
                    "inconsistency_found": response.get("inconsistency_found", False),
                    "inconsistency_details": response.get("inconsistency_details", []),
                    "missing_checks": response.get("missing_checks", []),
                    "final_recommendation": response.get("final_recommendation", ""),
                    "review_summary": response.get("review_summary", ""),
                },
                message="Quality review completed.",
            )
        except Exception as e:
            return SubAgentResult(
                task_id=task.task_id,
                role=self.role_name,
                success=False,
                error=str(e),
            )

    def _build_review_prompt(self, all_results: dict[str, Any], instruction: str) -> str:
        return (
            "你是质量审核专家，请评审整个归因分析过程和结论，检查完整性和一致性。\n\n"
            f"原始用户需求: {instruction}\n\n"
            f"各子智能体输出结果:\n{json.dumps(all_results, ensure_ascii=False, indent=2)}\n\n"
            "请严格输出 JSON，包含以下字段:\n"
            "{\n"
            '  "overall_confidence": 0-10 的置信度评分，越高表示结论越可靠,\n'
            '  "is_analysis_complete": true/false，分析是否完整回答了用户问题,\n'
            '  "inconsistency_found": true/false，不同步骤结论是否存在不一致,\n'
            '  "inconsistency_details": ["如果有不一致，请列出具体问题"],\n'
            '  "missing_checks": ["列出还应该补充检查哪些内容"],\n'
            '  "final_recommendation": "建议直接发布结论还是需要进一步分析",\n'
            '  "review_summary": "一句话总结你的评审结论"\n'
            "}\n"
        )
