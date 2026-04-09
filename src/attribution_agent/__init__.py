"""Attribution agent package."""

from .agent_patterns import (
    AgentRunResult,
    AgentStep,
    AgentTool,
    BaseAgentPattern,
    FunctionTool,
    PlanAndSolveAgentPattern,
    ReActAgentPattern,
)
from .business_reporting import BusinessAttributionReporter
from .cr_attribution_agent import CRAttributionAgent, CRAttributionAgentResult
from .csv_analysis import CsvFunnelAnalyzer
from .external_context import BrazilExternalContextService, ExternalContextConfig, ExternalContextError
from .layered_attribution import build_layered_attribution
from .model_access import ModelConfig, OpenAICompatibleModelClient
from .triggering import TriggerDecision, assess_anomaly_trigger

__all__ = [
    "AgentRunResult",
    "AgentStep",
    "AgentTool",
    "BaseAgentPattern",
    "BusinessAttributionReporter",
    "BrazilExternalContextService",
    "CRAttributionAgent",
    "CRAttributionAgentResult",
    "CsvFunnelAnalyzer",
    "ExternalContextConfig",
    "ExternalContextError",
    "FunctionTool",
    "ModelConfig",
    "OpenAICompatibleModelClient",
    "PlanAndSolveAgentPattern",
    "ReActAgentPattern",
    "TriggerDecision",
    "assess_anomaly_trigger",
    "build_layered_attribution",
]
