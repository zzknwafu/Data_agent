"""Sequential Team Orchestrator: Coordinates the execution of the sub-agent team."""

from __future__ import annotations

import json
from typing import Any, Sequence

from .base import (
    BaseSubAgent,
    TeamExecutionTrace,
    TeamOrchestrator,
    SubAgentResult,
    SubAgentTask,
)
from ..attribution_agent.model_access import OpenAICompatibleModelClient


class SequentialTeamOrchestrator(TeamOrchestrator):
    """Sequential orchestrator runs sub-agents in a predefined pipeline:
    1. Data Probe -> 2. Anomaly Detector -> 3. Root Cause Attributor -> 4. Business Reporter -> 5. Quality Reviewer
    """

    def __init__(
        self,
        model_client: OpenAICompatibleModelClient,
        sub_agents: Sequence[BaseSubAgent],
    ):
        super().__init__(model_client, sub_agents)
        # Define the default execution pipeline
        self.default_pipeline = [
            "data_probe",
            "anomaly_detector",
            "root_cause_attributor",
            "business_reporter",
            "quality_reviewer",
        ]

    def run(
        self,
        user_request: str,
        global_context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], TeamExecutionTrace]:
        """Run the team sequentially through the pipeline."""
        trace = TeamExecutionTrace()
        trace.metadata["user_request"] = user_request
        trace.metadata["started_at"] = None  # could add timestamp if needed

        if global_context is None:
            global_context = {}

        results: dict[str, SubAgentResult] = {}
        accumulated_context: dict[str, Any] = dict(global_context)
        task_counter = 1

        # Step through the pipeline
        for role_name in self.default_pipeline:
            if role_name not in self.agents:
                trace.orchestrator_thinking.append(
                    f"Warning: Agent {role_name} not found in team, skipping."
                )
                continue

            agent = self.agents[role_name]
            task_id = f"task_{task_counter:03d}"
            task_counter += 1

            # Build task based on current stage and accumulated context
            task = self._build_task_for_stage(
                task_id, role_name, user_request, accumulated_context
            )

            trace.orchestrator_thinking.append(
                f"Assigning task to {role_name}, task_id: {task_id}"
            )

            # Execute
            result = agent.execute(task)
            results[role_name] = result
            trace.task_results.append(result)

            if not result.success:
                trace.orchestrator_thinking.append(
                    f"Task {task_id} by {role_name} failed: {result.error}"
                )
                # Return early with what we have
                return self._package_results(results, accumulated_context, trace), trace

            # Update accumulated context with new results
            accumulated_context[role_name] = result.output
            trace.orchestrator_thinking.append(
                f"Task {task_id} by {role_name} completed successfully"
            )

        # Package final result
        final_output = self._package_results(results, accumulated_context, trace)
        return final_output, trace

    def _build_task_for_stage(
        self,
        task_id: str,
        role_name: str,
        user_request: str,
        accumulated_context: dict[str, Any],
    ) -> SubAgentTask:
        """Build the appropriate task based on the current stage."""
        instruction = self._get_instruction_for_role(role_name, user_request)

        # Extract shared context
        context = {
            "target_date": accumulated_context.get("target_date"),
        }

        # Add stage-specific context from previous results
        if role_name == "anomaly_detector":
            # Pass data probe results
            if "data_probe" in accumulated_context:
                context["preliminary_observations"] = accumulated_context[
                    "data_probe"
                ].get("preliminary_observations", [])

        elif role_name == "root_cause_attributor":
            # Pass anomaly detection results
            if "anomaly_detector" in accumulated_context:
                anomaly_out = accumulated_context["anomaly_detector"]
                context["target_date"] = anomaly_out.get("trigger_result", {}).get(
                    "target_date"
                ) or context.get("target_date")
                context["priority_segments"] = anomaly_out.get(
                    "top_anomaly_segments", []
                )
                context["should_proceed"] = anomaly_out.get(
                    "should_proceed_to_attribution", True
                )

        elif role_name == "business_reporter":
            # Pass attribution results
            if "root_cause_attributor" in accumulated_context:
                attribution_out = accumulated_context["root_cause_attributor"]
                context["structured_evidence"] = attribution_out.get(
                    "root_cause_summary", {}
                )
                context["root_cause_conclusion"] = attribution_out.get(
                    "root_cause_conclusion", {}
                )

        elif role_name == "quality_reviewer":
            # Pass all previous results for review
            context["all_previous_results"] = accumulated_context

        return SubAgentTask(
            task_id=task_id,
            role=role_name,
            instruction=instruction,
            context=context,
        )

    def _get_instruction_for_role(self, role_name: str, user_request: str) -> str:
        """Get the specific instruction for this role given the user request."""
        base_instructions = {
            "data_probe": (
                f"请完成初始数据探查。用户需求: {user_request}\n"
                "目标: 了解数据集结构，检查数据质量，给出初步观察。"
            ),
            "anomaly_detector": (
                f"请完成异常检测。用户需求: {user_request}\n"
                "目标: 判断是否达到触发阈值，找出异常城市和异常公司，排序输出。"
            ),
            "root_cause_attributor": (
                f"请完成根因归因。用户需求: {user_request}\n"
                "目标: 下钻分析迁移组、时段、距离桶、漏斗环节，找到主导异常的根因。"
            ),
            "business_reporter": (
                f"请生成业务报告。用户需求: {user_request}\n"
                "目标: 基于归因结果，生成面向运营、算法、产品的不同版本报告。"
            ),
            "quality_reviewer": (
                f"请完成质量审核。用户需求: {user_request}\n"
                "目标: 检查分析完整性，确认结论一致性，给出置信度评分和最终建议。"
            ),
        }
        return base_instructions.get(role_name, user_request)

    def _package_results(
        self,
        results: dict[str, SubAgentResult],
        accumulated_context: dict[str, Any],
        trace: TeamExecutionTrace,
    ) -> dict[str, Any]:
        """Package the final output from all sub-agent results."""
        final_output: dict[str, Any] = {
            "success": all(r.success for r in results.values()),
            "completed_steps": list(results.keys()),
        }

        # Extract key outputs from each stage
        if "data_probe" in results:
            final_output["data_overview"] = results["data_probe"].output

        if "anomaly_detector" in results:
            final_output["anomaly_detection"] = results["anomaly_detector"].output
            # Check if we found any anomaly
            if not results["anomaly_detector"].output.get("anomalies_found", True):
                final_output["should_stop"] = True
                final_output["final_message"] = (
                    "未发现显著CR异动，分析提前结束。"
                )
                return final_output

        if "root_cause_attributor" in results:
            final_output["attribution"] = results["root_cause_attributor"].output

        if "business_reporter" in results:
            final_output["reports"] = results["business_reporter"].output.get(
                "full_report", {}
            )

        if "quality_reviewer" in results:
            final_output["quality_review"] = results["quality_reviewer"].output

        # Compose executive summary
        final_output["executive_summary"] = self._compose_executive_summary(
            final_output
        )

        return final_output

    def _compose_executive_summary(self, output: dict[str, Any]) -> str:
        """Compose a concise executive summary."""
        parts: list[str] = []

        if "anomaly_detection" in output:
            trigger = output["anomaly_detection"].get("trigger_result", {})
            target_date = trigger.get("target_date", "未知日期")
            overall_delta = trigger.get("overall_delta_pct", 0)
            parts.append(
                f"{target_date} 整体CR变化 {overall_delta:.1f}%，触发异常检测。"
            )

        if "attribution" in output:
            conclusion = output["attribution"].get("root_cause_conclusion", {})
            city = conclusion.get("city", "")
            company = conclusion.get("company", "")
            stage = conclusion.get("dominant_stage", "")
            if city:
                parts.append(f"异常主要集中在 {city}")
            if company:
                parts.append(f"重点异常公司: {company}")
            if stage:
                parts.append(f"主导环节: {stage}")

        if "quality_review" in output:
            confidence = output["quality_review"].get("overall_confidence", 0)
            parts.append(f"分析置信度评分: {confidence}/10")

        return " ".join(parts)
