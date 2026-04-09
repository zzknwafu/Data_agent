"""Business Report Sub-Agent: Generates reports for different business roles."""

from __future__ import annotations

from ..attribution_agent.business_reporting import BusinessAttributionReporter
from .base import BaseSubAgent, SubAgentResult, SubAgentTask


class BusinessReportSubAgent(BaseSubAgent):
    """Business Report Agent generates role-specific reports from attribution results."""

    role_name = "business_reporter"
    role_description = (
        "负责生成面向不同业务角色的报告，"
        "给运营、算法、产品不同版本，使用对方能理解的语言，"
        "包含可行动建议。"
    )

    def __init__(self, model_client):
        super().__init__(model_client)

    def execute(self, task: SubAgentTask) -> SubAgentResult:
        """Generate business reports from attribution results."""
        try:
            # Get structured evidence from previous steps
            structured_evidence = task.context.get("structured_evidence", {})
            root_cause_conclusion = task.context.get("root_cause_conclusion", {})

            # Use the existing BusinessAttributionReporter
            reporter = BusinessAttributionReporter(structured_evidence)
            full_report = reporter.build_report()

            # Add extra insights based on attribution conclusion
            enhanced_report = self._enhance_report(full_report, root_cause_conclusion)

            return SubAgentResult(
                task_id=task.task_id,
                role=self.role_name,
                success=True,
                output={
                    "full_report": enhanced_report,
                    "report_by_role": enhanced_report,
                },
                message="Business report generation completed successfully.",
            )
        except Exception as e:
            return SubAgentResult(
                task_id=task.task_id,
                role=self.role_name,
                success=False,
                error=str(e),
            )

    def _enhance_report(
        self,
        original_report: dict[str, Any],
        root_cause_conclusion: dict[str, Any],
    ) -> dict[str, Any]:
        """Add actionable recommendations based on attribution conclusion."""
        conclusion_biz = root_cause_conclusion.get("business_interpretation", "")
        dominant_stage = root_cause_conclusion.get("dominant_stage", "")

        # Add actionable recommendations based on stage
        recommendations: dict[str, list[str]] = {
            "br": [
                "优先检查广播策略配置是否变更",
                "检查司机分群规则是否调整",
                "确认流量分配比例是否变化",
            ],
            "after_broad": [
                "检查应答率下降原因",
                "分析司机侧激励是否变化",
                "排查派单顺序调整影响",
            ],
            "after_pcaa": [
                "检查接驾环节转化率变化",
                "确认接驾距离预估是否偏差",
                "分析司机取消率是否上升",
            ],
            "after_dcaa": [
                "检查派前取消环节",
                "分析预估价和实估价差异",
                "确认加价策略是否变化",
            ],
            "leaf": [
                "检查完单环节问题",
                "分析用户取消率变化",
                "确认路径导航是否异常",
            ],
        }

        # Add recommendations to each role's report
        enhanced = original_report.copy()
        if dominant_stage in recommendations:
            for role in enhanced:
                if "actionable_suggestions" not in enhanced[role]:
                    enhanced[role]["actionable_suggestions"] = []
                enhanced[role]["actionable_suggestions"].extend(
                    recommendations[dominant_stage]
                )
                if conclusion_biz:
                    enhanced[role]["root_cause_interpretation"] = conclusion_biz

        return enhanced
