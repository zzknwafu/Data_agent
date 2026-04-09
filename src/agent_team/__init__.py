"""Agent Team: Multi-sub-agent system for attribution analysis.

This module implements a team-based multi-agent architecture where:
- DataProbeSubAgent: Initial data exploration
- AnomalyDetectorSubAgent: Abnormal date and segment detection
- RootCauseAttributionSubAgent: Deep-dive root cause analysis
- BusinessReportSubAgent: Role-specific report generation
- QualityReviewSubAgent: Final quality review
- SequentialTeamOrchestrator: Sequential orchestration of the team
"""

from .base import (
    BaseSubAgent,
    TeamExecutionTrace,
    TeamOrchestrator,
    SubAgentResult,
    SubAgentTask,
)
from .data_probe_agent import DataProbeSubAgent
from .anomaly_detector_agent import AnomalyDetectorSubAgent
from .root_cause_attribution_agent import RootCauseAttributionSubAgent
from .business_report_agent import BusinessReportSubAgent
from .quality_review_agent import QualityReviewSubAgent
from .orchestrator import SequentialTeamOrchestrator

__all__ = [
    # Base types
    "BaseSubAgent",
    "TeamExecutionTrace",
    "TeamOrchestrator",
    "SubAgentResult",
    "SubAgentTask",
    # Sub-agents
    "DataProbeSubAgent",
    "AnomalyDetectorSubAgent",
    "RootCauseAttributionSubAgent",
    "BusinessReportSubAgent",
    "QualityReviewSubAgent",
    # Orchestrator
    "SequentialTeamOrchestrator",
]
