"""Base types and abstractions for Agent Team architecture."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Sequence

from ..attribution_agent.model_access import OpenAICompatibleModelClient


JsonDict = dict[str, Any]


@dataclass(slots=True)
class SubAgentTask:
    """A task assigned to a sub-agent by the orchestrator."""

    task_id: str
    role: str
    instruction: str
    context: JsonDict = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)


@dataclass(slots=True)
class SubAgentResult:
    """Result from a completed sub-agent task."""

    task_id: str
    role: str
    success: bool
    output: JsonDict = field(default_factory=dict)
    message: str = ""
    error: str | None = None


@dataclass(slots=True)
class TeamExecutionTrace:
    """Full trace of the team execution."""

    orchestrator_thinking: list[str] = field(default_factory=list)
    task_results: list[SubAgentResult] = field(default_factory=list)
    metadata: JsonDict = field(default_factory=dict)


class BaseSubAgent(ABC):
    """Abstract base class for all sub-agents in the team."""

    role_name: str
    role_description: str

    def __init__(self, model_client: OpenAICompatibleModelClient):
        self.model_client = model_client

    @abstractmethod
    def execute(self, task: SubAgentTask) -> SubAgentResult:
        """Execute the assigned task and return the result."""


class TeamOrchestrator(ABC):
    """Orchestrator coordinates the execution of the sub-agent team."""

    def __init__(
        self,
        model_client: OpenAICompatibleModelClient,
        sub_agents: Sequence[BaseSubAgent],
    ):
        self.model_client = model_client
        self.agents = {agent.role_name: agent for agent in sub_agents}

    @abstractmethod
    def run(
        self,
        user_request: str,
        global_context: JsonDict | None = None,
    ) -> tuple[JsonDict, TeamExecutionTrace]:
        """Run the entire team on a user request and return final result."""
