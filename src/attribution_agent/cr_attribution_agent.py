from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Mapping

from .agent_patterns import (
    AgentRunResult,
    FunctionTool,
    PlanAndSolveAgentPattern,
    ReActAgentPattern,
)
from .business_reporting import BusinessAttributionReporter
from .csv_analysis import CsvFunnelAnalyzer
from .external_context import BrazilExternalContextService
from .model_access import OpenAICompatibleModelClient


@dataclass(slots=True)
class CRAttributionAgentResult:
    target_date: str
    plan: dict[str, Any]
    react_runs: list[AgentRunResult]
    final_answer: str
    structured_evidence: dict[str, Any] = field(default_factory=dict)
    business_report: dict[str, Any] = field(default_factory=dict)


class CRAttributionAgent:
    """Composite attribution agent using Plan-and-Solve plus ReAct."""

    def __init__(
        self,
        *,
        csv_path: str,
        model_client: OpenAICompatibleModelClient,
        target_date: str | None = None,
        country_code: str = "BR",
        external_context_service: BrazilExternalContextService | None = None,
    ) -> None:
        self.csv_path = csv_path
        self.model_client = model_client
        self.analyzer = CsvFunnelAnalyzer(csv_path)
        self.target_date = self.analyzer.get_target_date(target_date)
        self.country_code = country_code
        self.external_context_service = external_context_service
        self.plan_agent = PlanAndSolveAgentPattern(
            model_client=model_client,
            system_prompt=PLAN_SYSTEM_PROMPT,
            planner_temperature=0,
            solver_temperature=0,
            max_plan_steps=4,
        )
        self.react_agent = ReActAgentPattern(
            model_client=model_client,
            tools=self._build_tools(),
            system_prompt=REACT_SYSTEM_PROMPT,
            temperature=0,
            max_steps=4,
        )

    def run(self) -> CRAttributionAgentResult:
        evidence = self.analyzer.summarize_root_causes(target_date=self.target_date)
        evidence = self._attach_external_context(evidence)
        plan = self.plan_agent.create_plan(self._planning_task(evidence))

        react_runs: list[AgentRunResult] = []
        accumulated_evidence: list[str] = [self._compact_json(evidence)]
        for step in plan.get("steps", []):
            if not isinstance(step, dict):
                continue
            step_title = str(step.get("title", "")).strip() or "分析步骤"
            step_objective = str(step.get("objective", "")).strip()
            react_result = self.react_agent.run(
                f"{step_title}: {step_objective}",
                context="\n\n".join(accumulated_evidence),
            )
            react_runs.append(react_result)
            accumulated_evidence.append(
                self._compact_json(
                    {
                        "step_title": step_title,
                        "final_answer": react_result.final_answer,
                        "steps": [self._step_to_dict(item) for item in react_result.steps],
                    }
                )
            )

        final_answer = self.model_client.chat_text(
            [
                {"role": "system", "content": SYNTHESIS_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        "请基于以下归因分析证据，输出最终结论。\n\n"
                        f"任务: 分析 {self.target_date} 的 CR 下降由哪个城市、哪个公司、哪个环节导致。\n\n"
                        f"结构化证据:\n{self._compact_json(evidence)}\n\n"
                        f"Plan-and-Solve 规划:\n{self._compact_json(plan)}\n\n"
                        f"ReAct 执行结果:\n{self._compact_json([self._react_result_to_dict(item) for item in react_runs])}\n\n"
                        "请用中文输出，要求包括：1. 异动城市 2. 异动公司 3. 核心环节归因 4. 进一步排查建议。"
                    ),
                },
            ],
            temperature=0,
        )

        business_report = BusinessAttributionReporter(evidence).build_report()

        return CRAttributionAgentResult(
            target_date=self.target_date,
            plan=plan,
            react_runs=react_runs,
            final_answer=final_answer,
            structured_evidence=evidence,
            business_report=business_report,
        )

    def _build_tools(self) -> list[FunctionTool]:
        tools = [
            FunctionTool(
                name="dataset_overview",
                description="查看 CSV 数据集概况，包括日期范围、城市数量、公司数量和分桶结构。",
                handler=lambda _: self.analyzer.dataset_overview(),
            ),
            FunctionTool(
                name="overall_trigger_assessment",
                description="评估整体 CR 是否达到显著异常阈值，决定是否需要进一步深挖。",
                handler=lambda params: self.analyzer.overall_trigger_assessment(
                    target_date=self._coalesce_date(params.get("target_date"))
                ),
                schema={
                    "type": "object",
                    "properties": {
                        "target_date": {"type": "string"},
                    },
                    "additionalProperties": False,
                },
            ),
            FunctionTool(
                name="daily_cr_overview",
                description="查看每天的整体 CR，识别哪一天出现明显下降。",
                handler=lambda _: self.analyzer.overall_daily_cr(),
            ),
            FunctionTool(
                name="find_segment_anomalies",
                description=(
                    "按指定维度查找 CR 异动对象。"
                    "入参支持 group_by、target_date、top_n，以及可选 filters。"
                    "group_by 可选 city、merchant_id、migrated_flag、hour_bucket、distance_bucket。"
                ),
                handler=lambda params: self.analyzer.find_segment_anomalies(
                    group_by=str(params["group_by"]),
                    target_date=self._coalesce_date(params.get("target_date")),
                    filters=params.get("filters"),
                    top_n=int(params.get("top_n", 10)),
                ),
                schema={
                    "type": "object",
                    "properties": {
                        "group_by": {"type": "string"},
                        "target_date": {"type": "string"},
                        "top_n": {"type": "integer"},
                        "filters": {"type": "object"},
                    },
                    "required": ["group_by"],
                    "additionalProperties": False,
                },
            ),
            FunctionTool(
                name="find_stage_contribution",
                description=(
                    "针对指定过滤条件，计算 CR 下降来自漏斗哪个环节。"
                    "入参支持 target_date 和 filters。"
                ),
                handler=lambda params: self.analyzer.find_stage_contribution(
                    target_date=self._coalesce_date(params.get("target_date")),
                    filters=params.get("filters"),
                ),
                schema={
                    "type": "object",
                    "properties": {
                        "target_date": {"type": "string"},
                        "filters": {"type": "object"},
                    },
                    "additionalProperties": False,
                },
            ),
            FunctionTool(
                name="find_layered_attribution",
                description=(
                    "输出更适合业务解读的两层归因结果。"
                    "一级归因: BR / CBA_after_broad / AR；二级归因: PCAA / DCAA / CR。"
                ),
                handler=lambda params: self.analyzer.find_layered_attribution(
                    target_date=self._coalesce_date(params.get("target_date")),
                    filters=params.get("filters"),
                ),
                schema={
                    "type": "object",
                    "properties": {
                        "target_date": {"type": "string"},
                        "filters": {"type": "object"},
                    },
                    "additionalProperties": False,
                },
            ),
            FunctionTool(
                name="root_cause_summary",
                description="直接返回一份结构化的根因摘要，包含城市、公司、迁移分组、时段、距离桶和阶段贡献。",
                handler=lambda params: self.analyzer.summarize_root_causes(
                    target_date=self._coalesce_date(params.get("target_date"))
                ),
                schema={
                    "type": "object",
                    "properties": {
                        "target_date": {"type": "string"},
                    },
                    "additionalProperties": False,
                },
            ),
        ]
        if self.external_context_service:
            tools.extend(
                [
                    FunctionTool(
                        name="get_brazil_city_weather",
                        description="查询巴西城市在指定日期的天气，包括是否下雨、风速和阵风等。",
                        handler=lambda params: self.external_context_service.get_city_weather(
                            city=str(params["city"]),
                            target_date=params.get("target_date"),
                        ),
                        schema={
                            "type": "object",
                            "properties": {
                                "city": {"type": "string"},
                                "target_date": {"type": "string"},
                            },
                            "required": ["city"],
                            "additionalProperties": False,
                        },
                    ),
                    FunctionTool(
                        name="get_brazil_city_holidays",
                        description="查询巴西城市指定日期附近是否有法定节假日或本地节假日。",
                        handler=lambda params: self.external_context_service.get_city_holidays(
                            city=str(params["city"]),
                            target_date=params.get("target_date"),
                        ),
                        schema={
                            "type": "object",
                            "properties": {
                                "city": {"type": "string"},
                                "target_date": {"type": "string"},
                            },
                            "required": ["city"],
                            "additionalProperties": False,
                        },
                    ),
                    FunctionTool(
                        name="get_brazil_city_news",
                        description="查询巴西城市在指定日期附近的本地新闻或 breaking news。",
                        handler=lambda params: self.external_context_service.get_city_news(
                            city=str(params["city"]),
                            target_date=params.get("target_date"),
                            limit=int(params.get("limit", 5)),
                        ),
                        schema={
                            "type": "object",
                            "properties": {
                                "city": {"type": "string"},
                                "target_date": {"type": "string"},
                                "limit": {"type": "integer"},
                            },
                            "required": ["city"],
                            "additionalProperties": False,
                        },
                    ),
                    FunctionTool(
                        name="get_brazil_city_context",
                        description="一次性查询巴西城市的天气、节假日和本地新闻。",
                        handler=lambda params: self.external_context_service.get_city_context(
                            city=str(params["city"]),
                            target_date=params.get("target_date"),
                            include_news=bool(params.get("include_news", True)),
                        ),
                        schema={
                            "type": "object",
                            "properties": {
                                "city": {"type": "string"},
                                "target_date": {"type": "string"},
                                "include_news": {"type": "boolean"},
                            },
                            "required": ["city"],
                            "additionalProperties": False,
                        },
                    ),
                ]
            )
        return tools

    def _planning_task(self, evidence: Mapping[str, Any]) -> str:
        return (
            f"请规划如何分析 {self.target_date} 的 CR 异动。\n\n"
            "目标:\n"
            "1. 先判断是否达到深挖 trigger\n"
            "2. 找出异动城市\n"
            "3. 找出异动公司\n"
            "4. 识别 CR 下降主导环节，并输出两层归因表达\n"
            "5. 必要时补充天气、节假日或本地新闻等外部情境\n"
            "6. 给出进一步排查建议\n\n"
            f"已知结构化证据:\n{self._compact_json(evidence)}"
        )

    def _attach_external_context(self, evidence: dict[str, Any]) -> dict[str, Any]:
        if not self.external_context_service:
            return evidence
        city_anomalies = evidence.get("city_anomalies") or []
        if not city_anomalies:
            return evidence
        top_city = city_anomalies[0].get("city")
        if not top_city:
            return evidence
        try:
            evidence["external_city_context"] = self.external_context_service.get_city_context(
                city=str(top_city),
                target_date=self.target_date,
            )
        except Exception as exc:
            evidence["external_city_context"] = {
                "city": top_city,
                "target_date": self.target_date,
                "available": False,
                "error": str(exc),
            }
        return evidence

    @staticmethod
    def _step_to_dict(step: Any) -> dict[str, Any]:
        return {
            "index": step.index,
            "phase": step.phase,
            "title": step.title,
            "content": step.content,
            "tool_name": step.tool_name,
            "tool_input": step.tool_input,
            "tool_output": step.tool_output,
        }

    def _react_result_to_dict(self, result: AgentRunResult) -> dict[str, Any]:
        return {
            "pattern": result.pattern,
            "task": result.task,
            "final_answer": result.final_answer,
            "metadata": result.metadata,
            "steps": [self._step_to_dict(step) for step in result.steps],
        }

    def _coalesce_date(self, maybe_date: str | None) -> str:
        return maybe_date or self.target_date

    @staticmethod
    def _compact_json(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, indent=2)


PLAN_SYSTEM_PROMPT = (
    "你是一个资深数据分析负责人。"
    "请先拆解归因任务，再规划最少但充分的分析步骤。"
    "优先关注城市、公司、迁移分组和漏斗阶段。"
)


REACT_SYSTEM_PROMPT = (
    "你是一个做归因分析的 ReAct 智能体。"
    "你可以调用数据分析工具逐步收集证据。"
    "先判断 trigger，再定位异常对象，再下钻到迁移分组、时段、距离和漏斗环节。"
    "当需要给业务解释时，优先使用一级/二级归因表达。"
    "当城市在巴西且外部工具可用时，还应检查天气、节假日和本地新闻等外部因素。"
    "如果证据已经充分，就直接给出阶段性结论。"
)


SYNTHESIS_SYSTEM_PROMPT = (
    "你是一个严谨的数据分析专家。"
    "请综合结构化证据和中间步骤，输出明确、可执行的归因结论。"
)
