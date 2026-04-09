from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from attribution_agent import (  # noqa: E402
    BusinessAttributionReporter,
    BrazilExternalContextService,
    CRAttributionAgent,
    CsvFunnelAnalyzer,
    ExternalContextConfig,
    ModelConfig,
    OpenAICompatibleModelClient,
)


def attach_external_context(
    evidence: dict[str, Any],
    context_service: BrazilExternalContextService,
) -> dict[str, Any]:
    city_anomalies = evidence.get("city_anomalies") or []
    if not city_anomalies:
        return evidence
    top_city = city_anomalies[0].get("city")
    if not top_city:
        return evidence
    try:
        evidence["external_city_context"] = context_service.get_city_context(
            city=str(top_city),
            target_date=evidence.get("target_date"),
        )
    except Exception as exc:
        evidence["external_city_context"] = {
            "city": top_city,
            "target_date": evidence.get("target_date"),
            "available": False,
            "error": str(exc),
        }
    return evidence


def main() -> None:
    parser = argparse.ArgumentParser(description="Run CR attribution analysis on a CSV file.")
    parser.add_argument("--csv", help="Path to the source CSV file.")
    parser.add_argument("--date", help="Target date to analyze. Defaults to the latest date in CSV.")
    parser.add_argument("--city", help="City name for standalone external context lookup.")
    parser.add_argument("--country-code", default="BR", help="Country code for external context lookup.")
    parser.add_argument(
        "--external-context",
        action="store_true",
        help="Enrich the top anomaly city with weather, holidays, and local news context.",
    )
    parser.add_argument(
        "--mode",
        choices=("evidence", "report", "agent", "city-context"),
        default="report",
        help="Use deterministic evidence mode, business report mode, or full LLM agent mode.",
    )
    args = parser.parse_args()

    context_service = (
        BrazilExternalContextService(ExternalContextConfig(country_code=args.country_code))
        if args.external_context or args.mode == "city-context"
        else None
    )

    if args.mode == "city-context":
        if not args.city:
            raise SystemExit("--city is required for --mode city-context")
        result = context_service.get_city_context(city=args.city, target_date=args.date)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if not args.csv:
        raise SystemExit("--csv is required unless --mode city-context is used")
    csv_path = str(Path(args.csv).resolve())

    if args.mode == "evidence":
        analyzer = CsvFunnelAnalyzer(csv_path)
        result = analyzer.summarize_root_causes(target_date=args.date)
        if context_service:
            result = attach_external_context(result, context_service)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.mode == "report":
        analyzer = CsvFunnelAnalyzer(csv_path)
        evidence = analyzer.summarize_root_causes(target_date=args.date)
        if context_service:
            evidence = attach_external_context(evidence, context_service)
        report = BusinessAttributionReporter(evidence).build_report()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    client = OpenAICompatibleModelClient(ModelConfig.from_env())
    agent = CRAttributionAgent(
        csv_path=csv_path,
        model_client=client,
        target_date=args.date,
        country_code=args.country_code,
        external_context_service=context_service,
    )
    result = agent.run()
    payload = {
        "target_date": result.target_date,
        "plan": result.plan,
        "structured_evidence": result.structured_evidence,
        "business_report": result.business_report,
        "final_answer": result.final_answer,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
