from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from .model_access import ModelAccessError, OpenAICompatibleModelClient


JsonDict = dict[str, Any]


@dataclass(slots=True)
class AgentStep:
    """A single intermediate step produced by an agent pattern."""

    index: int
    phase: str
    title: str
    content: str
    tool_name: str | None = None
    tool_input: JsonDict | None = None
    tool_output: str | None = None


@dataclass(slots=True)
class AgentRunResult:
    """Final output and trace of an agent execution."""

    pattern: str
    task: str
    final_answer: str
    steps: list[AgentStep] = field(default_factory=list)
    metadata: JsonDict = field(default_factory=dict)


class AgentTool(ABC):
    """Abstract tool interface for ReAct agents."""

    name: str
    description: str

    @property
    def parameters(self) -> JsonDict:
        return {
            "type": "object",
            "properties": {},
            "additionalProperties": True,
        }

    @abstractmethod
    def run(self, tool_input: Mapping[str, Any] | None = None) -> Any:
        """Execute the tool and return the observation."""


@dataclass(slots=True)
class FunctionTool(AgentTool):
    """Convenience wrapper for wiring a Python function as an agent tool."""

    name: str
    description: str
    handler: Callable[[Mapping[str, Any]], Any]
    schema: JsonDict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {},
            "additionalProperties": True,
        }
    )

    @property
    def parameters(self) -> JsonDict:
        return self.schema

    def run(self, tool_input: Mapping[str, Any] | None = None) -> Any:
        return self.handler(dict(tool_input or {}))


class BaseAgentPattern(ABC):
    """Shared abstraction for all agent orchestration patterns."""

    pattern_name = "base"

    def __init__(
        self,
        model_client: OpenAICompatibleModelClient,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float | None = 0,
    ) -> None:
        self.model_client = model_client
        self.system_prompt = system_prompt
        self.model = model
        self.temperature = temperature

    @abstractmethod
    def run(
        self,
        task: str,
        *,
        context: str | None = None,
    ) -> AgentRunResult:
        """Run the pattern against a task."""

    def _build_messages(self, user_prompt: str, *, system_prompt: str | None = None) -> list[JsonDict]:
        effective_system_prompt = system_prompt or self.system_prompt
        messages: list[JsonDict] = []
        if effective_system_prompt:
            messages.append({"role": "system", "content": effective_system_prompt})
        messages.append({"role": "user", "content": user_prompt})
        return messages

    @staticmethod
    def _compose_task(task: str, context: str | None = None) -> str:
        if not context:
            return task
        return f"任务:\n{task}\n\n补充上下文:\n{context}"

    @staticmethod
    def _stringify(value: Any) -> str:
        if isinstance(value, str):
            return value
        try:
            return json.dumps(value, ensure_ascii=False, indent=2)
        except TypeError:
            return str(value)


class ReActAgentPattern(BaseAgentPattern):
    """Reason-act loop driven by an OpenAI-compatible chat model."""

    pattern_name = "react"

    def __init__(
        self,
        model_client: OpenAICompatibleModelClient,
        *,
        tools: Sequence[AgentTool] | None = None,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float | None = 0,
        max_steps: int = 6,
    ) -> None:
        super().__init__(
            model_client,
            system_prompt=system_prompt or DEFAULT_REACT_SYSTEM_PROMPT,
            model=model,
            temperature=temperature,
        )
        self.tools = {tool.name: tool for tool in tools or []}
        self.max_steps = max_steps

    def run(
        self,
        task: str,
        *,
        context: str | None = None,
    ) -> AgentRunResult:
        steps: list[AgentStep] = []
        trajectory: list[str] = []
        composed_task = self._compose_task(task, context)

        for step_index in range(1, self.max_steps + 1):
            decision = self.model_client.chat_json(
                self._build_messages(
                    self._build_react_user_prompt(composed_task, trajectory),
                    system_prompt=self.system_prompt,
                ),
                model=self.model,
                temperature=self.temperature,
            )

            reasoning_summary = str(decision.get("reasoning_summary", "")).strip()
            action = str(decision.get("action", "")).strip().lower()

            if action == "final":
                final_answer = str(decision.get("final_answer", "")).strip()
                if not final_answer:
                    raise ModelAccessError("ReAct agent returned action=final without final_answer.")
                steps.append(
                    AgentStep(
                        index=step_index,
                        phase="final",
                        title=f"Final Step {step_index}",
                        content=reasoning_summary or "模型生成最终回答。",
                    )
                )
                return AgentRunResult(
                    pattern=self.pattern_name,
                    task=task,
                    final_answer=final_answer,
                    steps=steps,
                    metadata={"total_steps": step_index, "used_tools": self._collect_used_tools(steps)},
                )

            if action != "tool":
                raise ModelAccessError(f"Unsupported ReAct action: {action or '<empty>'}")

            tool_name = str(decision.get("tool_name", "")).strip()
            tool_input = decision.get("tool_input") or {}
            if not isinstance(tool_input, dict):
                raise ModelAccessError("tool_input must be a JSON object.")
            if tool_name not in self.tools:
                raise ModelAccessError(f"Unknown tool requested by ReAct agent: {tool_name}")

            observation = self.tools[tool_name].run(tool_input)
            observation_text = self._stringify(observation)

            steps.append(
                AgentStep(
                    index=step_index,
                    phase="tool",
                    title=f"Tool Step {step_index}",
                    content=reasoning_summary or f"调用工具 {tool_name}",
                    tool_name=tool_name,
                    tool_input=tool_input,
                    tool_output=observation_text,
                )
            )
            trajectory.append(
                "\n".join(
                    [
                        f"Step {step_index}",
                        f"Reasoning Summary: {reasoning_summary or 'N/A'}",
                        f"Action: tool",
                        f"Tool Name: {tool_name}",
                        f"Tool Input: {self._stringify(tool_input)}",
                        f"Observation: {observation_text}",
                    ]
                )
            )

        raise ModelAccessError(f"ReAct agent exceeded max_steps={self.max_steps} without finishing.")

    def _build_react_user_prompt(self, task: str, trajectory: Sequence[str]) -> str:
        tool_descriptions = self._stringify(
            [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                }
                for tool in self.tools.values()
            ]
        )
        history = "\n\n".join(trajectory) if trajectory else "暂无历史步骤。"
        return (
            "请根据任务决定下一步动作。\n\n"
            f"当前任务:\n{task}\n\n"
            f"可用工具:\n{tool_descriptions}\n\n"
            f"历史轨迹:\n{history}\n\n"
            "请严格输出 JSON，对象字段必须符合以下约束:\n"
            "{\n"
            '  "reasoning_summary": "一句话说明当前判断依据，避免暴露冗长思维过程",\n'
            '  "action": "tool 或 final",\n'
            '  "tool_name": "当 action=tool 时必填",\n'
            '  "tool_input": {"任意入参": "值"},\n'
            '  "final_answer": "当 action=final 时必填"\n'
            "}\n"
        )

    @staticmethod
    def _collect_used_tools(steps: Sequence[AgentStep]) -> list[str]:
        return [step.tool_name for step in steps if step.tool_name]


class PlanAndSolveAgentPattern(BaseAgentPattern):
    """Plan first, then execute each step with the same model client."""

    pattern_name = "plan_and_solve"

    def __init__(
        self,
        model_client: OpenAICompatibleModelClient,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        planner_temperature: float | None = 0,
        solver_temperature: float | None = 0,
        max_plan_steps: int = 8,
    ) -> None:
        super().__init__(
            model_client,
            system_prompt=system_prompt or DEFAULT_PLAN_AND_SOLVE_SYSTEM_PROMPT,
            model=model,
            temperature=solver_temperature,
        )
        self.planner_temperature = planner_temperature
        self.solver_temperature = solver_temperature
        self.max_plan_steps = max_plan_steps

    def run(
        self,
        task: str,
        *,
        context: str | None = None,
    ) -> AgentRunResult:
        steps: list[AgentStep] = []
        composed_task = self._compose_task(task, context)

        plan = self.create_plan(composed_task)
        plan_steps = plan.get("steps") or []
        if not isinstance(plan_steps, list) or not plan_steps:
            raise ModelAccessError("Plan-and-Solve agent did not return a valid non-empty plan.")

        executed_summaries: list[str] = []
        for index, plan_step in enumerate(plan_steps[: self.max_plan_steps], start=1):
            if not isinstance(plan_step, dict):
                raise ModelAccessError("Each plan step must be a JSON object.")

            title = str(plan_step.get("title", f"Step {index}")).strip() or f"Step {index}"
            objective = str(plan_step.get("objective", "")).strip()
            step_output = self.solve_step(
                task=composed_task,
                current_step_title=title,
                current_step_objective=objective,
                completed_steps=executed_summaries,
            )

            executed_summaries.append(
                "\n".join(
                    [
                        f"Step {index}: {title}",
                        f"Objective: {objective or 'N/A'}",
                        f"Output: {step_output}",
                    ]
                )
            )
            steps.append(
                AgentStep(
                    index=index,
                    phase="solve",
                    title=title,
                    content=step_output,
                )
            )

        final_answer = self.synthesize_answer(composed_task, executed_summaries)
        return AgentRunResult(
            pattern=self.pattern_name,
            task=task,
            final_answer=final_answer,
            steps=steps,
            metadata={
                "plan_overview": plan.get("plan_overview", ""),
                "total_steps": len(steps),
            },
        )

    def create_plan(self, task: str) -> JsonDict:
        return self.model_client.chat_json(
            self._build_messages(
                (
                    "请先为任务制定一个可执行计划。\n\n"
                    f"任务内容:\n{task}\n\n"
                    f"最多规划 {self.max_plan_steps} 个步骤。\n"
                    "请严格输出 JSON，格式如下:\n"
                    "{\n"
                    '  "plan_overview": "一句话概括整体计划",\n'
                    '  "steps": [\n'
                    '    {"title": "步骤标题", "objective": "这个步骤要解决的问题"}\n'
                    "  ]\n"
                    "}\n"
                ),
                system_prompt=self.system_prompt,
            ),
            model=self.model,
            temperature=self.planner_temperature,
        )

    def solve_step(
        self,
        *,
        task: str,
        current_step_title: str,
        current_step_objective: str,
        completed_steps: Sequence[str],
    ) -> str:
        completed_context = "\n\n".join(completed_steps) if completed_steps else "暂无已完成步骤。"
        return self.model_client.chat_text(
            self._build_messages(
                (
                    "请执行当前步骤，并给出该步骤的结论或产出。\n\n"
                    f"原始任务:\n{task}\n\n"
                    f"当前步骤标题:\n{current_step_title}\n\n"
                    f"当前步骤目标:\n{current_step_objective or '无'}\n\n"
                    f"已完成步骤:\n{completed_context}\n\n"
                    "请直接输出该步骤产出，要求清晰、可被后续步骤继续使用。"
                ),
                system_prompt=self.system_prompt,
            ),
            model=self.model,
            temperature=self.solver_temperature,
        )

    def synthesize_answer(self, task: str, completed_steps: Sequence[str]) -> str:
        completed_context = "\n\n".join(completed_steps)
        return self.model_client.chat_text(
            self._build_messages(
                (
                    "请基于全部步骤结果，整合成最终回答。\n\n"
                    f"原始任务:\n{task}\n\n"
                    f"步骤结果:\n{completed_context}\n\n"
                    "请输出最终结论，要求结构清晰、结论明确。"
                ),
                system_prompt=self.system_prompt,
            ),
            model=self.model,
            temperature=self.solver_temperature,
        )


DEFAULT_REACT_SYSTEM_PROMPT = (
    "你是一个严谨的智能体调度器。"
    "你需要在可用工具和最终回答之间做选择。"
    "优先基于证据行动，避免跳步。"
)


DEFAULT_PLAN_AND_SOLVE_SYSTEM_PROMPT = (
    "你是一个严谨的数据分析型智能体。"
    "先拆解问题，再逐步求解，最后汇总结论。"
    "每个步骤都要服务于最终任务，避免无关扩展。"
)
