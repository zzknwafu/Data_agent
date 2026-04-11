#!/usr/bin/env python3
"""
Run the full Agent Team attribution analysis.
This is the entry point for the multi-sub-agent team approach.

Example usage:
    python run_agent_team.py --csv simulated_metrics_2025-03-18.csv --target-date 2025-03-18
"""

import argparse
import json

from src.attribution_agent.model_access import (
    ModelAccessError,
    ModelConfig,
    OpenAICompatibleModelClient,
)
from src.agent_team import (
    SequentialTeamOrchestrator,
    DataProbeSubAgent,
    AnomalyDetectorSubAgent,
    RootCauseAttributionSubAgent,
    BusinessReportSubAgent,
    QualityReviewSubAgent,
)


def main():
    parser = argparse.ArgumentParser(
        description="Run a full attribution analysis using Agent Team."
    )
    parser.add_argument("--csv", required=True, help="Path to the CSV data file")
    parser.add_argument("--target-date", help="Target date to analyze (YYYY-MM-DD)")
    parser.add_argument(
        "--output-json", help="Path to save full output JSON", default=None
    )
    parser.add_argument(
        "--output-trace", help="Path to save execution trace JSON", default=None
    )
    args = parser.parse_args()

    # Initialize model client from environment
    try:
        model_client = OpenAICompatibleModelClient(ModelConfig.from_env())
    except ModelAccessError as exc:
        print(
            "Error: failed to initialize model client.\n"
            f"{exc}\n"
            "Required env vars:\n"
            "  export OPENAI_API_KEY=your-key\n"
            "Optional env vars:\n"
            "  export OPENAI_BASE_URL=https://your-openai-compatible-endpoint/v1\n"
            "  export OPENAI_MODEL=gpt-4o-mini"
        )
        raise SystemExit(1)

    # Build the agent team
    print("Building agent team...")
    sub_agents = [
        DataProbeSubAgent(model_client, csv_path=args.csv),
        AnomalyDetectorSubAgent(model_client, csv_path=args.csv),
        RootCauseAttributionSubAgent(model_client, csv_path=args.csv),
        BusinessReportSubAgent(model_client),
        QualityReviewSubAgent(model_client),
    ]

    # Create orchestrator
    orchestrator = SequentialTeamOrchestrator(model_client, sub_agents)

    # Global context
    global_context = {}
    if args.target_date:
        global_context["target_date"] = args.target_date

    # User request
    user_request = (
        f"请分析 {args.csv} 中 {args.target_date or '异动日'} 的 CR 下降原因，"
        "定位异常城市和异常公司，找出哪个漏斗环节是主要原因，"
        "生成面向不同业务角色的归因报告。"
    )

    print(f"Starting agent team execution...")
    print(f"User request: {user_request}")
    print("=" * 80)

    # Run the team
    final_output, trace = orchestrator.run(user_request, global_context)

    # Print results
    print("\n" + "=" * 80)
    print("EXECUTION COMPLETE")
    print("=" * 80)

    print(f"\n✅ Success: {final_output.get('success', False)}")
    print(f"📋 Completed steps: {', '.join(final_output.get('completed_steps', []))}")

    if "executive_summary" in final_output:
        print("\n" + "=" * 80)
        print("📊 EXECUTIVE SUMMARY")
        print("=" * 80)
        print(final_output["executive_summary"])

    # Print reports by role
    if "reports" in final_output:
        reports = final_output["reports"]
        for role_name, report in reports.items():
            print("\n" + "=" * 80)
            print(f"📝 REPORT FOR {role_name.upper()}")
            print("=" * 80)
            if "content" in report:
                print(report["content"])

    # Quality review result
    if "quality_review" in final_output:
        qr = final_output["quality_review"]
        print("\n" + "=" * 80)
        print("🔍 QUALITY REVIEW")
        print("=" * 80)
        print(f"Confidence: {qr.get('overall_confidence', 0)}/10")
        print(f"Complete: {qr.get('is_analysis_complete', True)}")
        if qr.get("missing_checks"):
            print("Missing checks:")
            for check in qr["missing_checks"]:
                print(f"  - {check}")
        print(f"Summary: {qr.get('review_summary', '')}")

    # Save outputs if requested
    if args.output_json:
        with open(args.output_json, "w", encoding="utf-8") as f:
            json.dump(final_output, f, ensure_ascii=False, indent=2)
        print(f"\nFull output saved to: {args.output_json}")

    if args.output_trace:
        # Convert trace to serializable format
        trace_dict = {
            "orchestrator_thinking": trace.orchestrator_thinking,
            "task_results": [
                {
                    "task_id": r.task_id,
                    "role": r.role,
                    "success": r.success,
                    "message": r.message,
                    "error": r.error,
                }
                for r in trace.task_results
            ],
            "metadata": trace.metadata,
        }
        with open(args.output_trace, "w", encoding="utf-8") as f:
            json.dump(trace_dict, f, ensure_ascii=False, indent=2)
        print(f"Execution trace saved to: {args.output_trace}")

    print("\nDone!")


if __name__ == "__main__":
    main()
