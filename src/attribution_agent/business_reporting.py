from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence


ROLE_ALGORITHM = "算法"
ROLE_OPERATIONS = "运营"
ROLE_PRODUCT = "产品"


@dataclass(slots=True)
class StakeholderRecommendation:
    role: str
    priority: int
    score: int
    reasons: list[str]


class BusinessAttributionReporter:
    """Generate audience-specific attribution reports from structured evidence."""

    def __init__(self, evidence: Mapping[str, Any]):
        self.evidence = dict(evidence)

    def build_report(self) -> dict[str, Any]:
        stakeholders = self.infer_stakeholders()
        overview = self._build_overview()
        audience_reports = [
            self._build_audience_report(item.role, item.priority, item.reasons) for item in stakeholders
        ]
        return {
            "target_date": self.evidence["target_date"],
            "overview": overview,
            "recommended_stakeholders": [
                {
                    "role": item.role,
                    "priority": item.priority,
                    "score": item.score,
                    "reasons": item.reasons,
                }
                for item in stakeholders
            ],
            "audience_reports": audience_reports,
        }

    def infer_stakeholders(self) -> list[StakeholderRecommendation]:
        trigger = self.evidence.get("trigger_assessment") or {}
        top_city = self._first(self.evidence.get("city_anomalies"))
        top_city_trigger = self._find_city_trigger(top_city["city"])
        scores = {
            ROLE_ALGORITHM: 0,
            ROLE_OPERATIONS: 0,
            ROLE_PRODUCT: 0,
        }
        reasons = {
            ROLE_ALGORITHM: [],
            ROLE_OPERATIONS: [],
            ROLE_PRODUCT: [],
        }

        top_migrated = self._find_migrated_flag("migrated")
        top_non_migrated = self._find_migrated_flag("non_migrated")
        top_hour = self._first(self.evidence.get("hour_anomalies"))
        top_distance = self._first(self.evidence.get("distance_anomalies"))
        stage_contributions = self.evidence["root_segment_stage_contribution"]["stage_contributions"]
        top_stage = min(stage_contributions, key=lambda item: item["contribution_to_cr_delta"])
        top_merchants = self.evidence.get("merchant_anomalies", [])[:5]

        if not trigger.get("triggered", True) and not top_city_trigger.get("triggered", False):
            scores[ROLE_OPERATIONS] += 1
            reasons[ROLE_OPERATIONS].append(
                f"整体跌幅为 {trigger.get('delta_pp', 0):.2f}pp，未达到深挖阈值 {trigger.get('threshold_pp', -2):.2f}pp，更适合先做业务观察。"
            )
        elif not trigger.get("triggered", True) and top_city_trigger.get("triggered", False):
            scores[ROLE_OPERATIONS] += 1
            reasons[ROLE_OPERATIONS].append(
                f"整体未触发深挖阈值，但 {top_city['city']} 城市级已下降 {top_city_trigger.get('delta_pp', 0):.2f}pp，属于局部显著异常。"
            )

        if top_city and abs(top_city["lost_completed_orders"]) > 50:
            scores[ROLE_OPERATIONS] += 3
            reasons[ROLE_OPERATIONS].append(
                f"异动高度集中在 {top_city['city']}，损失完单约 {abs(top_city['lost_completed_orders'])} 单。"
            )

        if top_merchants:
            merchant_names = "、".join(item["merchant_id"] for item in top_merchants[:3])
            scores[ROLE_OPERATIONS] += 2
            reasons[ROLE_OPERATIONS].append(
                f"问题集中在具体公司/商户，典型异常对象包括 {merchant_names}。"
            )

        if top_hour and top_hour["delta_cr"] < -0.03:
            scores[ROLE_OPERATIONS] += 2
            reasons[ROLE_OPERATIONS].append(
                f"{top_hour['hour_bucket']} 承接明显变差，CR 较基线下降 {self._to_pct(abs(top_hour['delta_cr']))}。"
            )
            scores[ROLE_ALGORITHM] += 1
            reasons[ROLE_ALGORITHM].append(
                f"{top_hour['hour_bucket']} 的时段性异常明显，可能与时段策略或供需匹配策略有关。"
            )

        if top_distance and top_distance["delta_cr"] < -0.05:
            scores[ROLE_OPERATIONS] += 1
            reasons[ROLE_OPERATIONS].append(
                f"{top_distance['distance_bucket']} 单量段异常显著，需要同步看供给组织和履约承接。"
            )
            scores[ROLE_ALGORITHM] += 2
            reasons[ROLE_ALGORITHM].append(
                f"{top_distance['distance_bucket']} 单量段 CR 明显下降，说明匹配/派单策略在长距离场景下退化。"
            )

        if top_stage["stage"] in {"br", "after_broad", "after_pcaa", "after_dcaa"}:
            scores[ROLE_ALGORITHM] += 3
            reasons[ROLE_ALGORITHM].append(
                f"主导环节是 {top_stage['stage_label']}，单一阶段贡献了 {self._to_pct(abs(top_stage['contribution_to_cr_delta']))} 的 CR 跌幅。"
            )

        if top_migrated and top_non_migrated:
            migrated_gap = abs(top_migrated["delta_cr"])
            non_migrated_gap = abs(top_non_migrated["delta_cr"])
            if migrated_gap > max(non_migrated_gap * 5, 0.01):
                scores[ROLE_PRODUCT] += 4
                reasons[ROLE_PRODUCT].append(
                    f"异常几乎只发生在 migrated 组，migrated CR 下降 {self._to_pct(migrated_gap)}，而非迁移组仅下降 {self._to_pct(non_migrated_gap)}。"
                )

        if top_migrated and abs(top_migrated["lost_completed_orders"]) > 100:
            scores[ROLE_PRODUCT] += 2
            reasons[ROLE_PRODUCT].append(
                "迁移链路影响面大，优先检查迁移后的配置、规则、灰度和兜底逻辑。"
            )

        stakeholders = [
            StakeholderRecommendation(
                role=role,
                priority=0,
                score=score,
                reasons=self._deduplicate(reasons[role]),
            )
            for role, score in scores.items()
            if score > 0
        ]
        stakeholders.sort(key=lambda item: item.score, reverse=True)
        for index, item in enumerate(stakeholders, start=1):
            item.priority = index
        return stakeholders

    def _build_overview(self) -> dict[str, Any]:
        trigger = self.evidence.get("trigger_assessment") or {}
        top_city = self._first(self.evidence.get("city_anomalies"))
        top_city_trigger = self._find_city_trigger(top_city["city"])
        top_merchant = self._first(self.evidence.get("merchant_anomalies"))
        top_hour = self._first(self.evidence.get("hour_anomalies"))
        top_distance = self._first(self.evidence.get("distance_anomalies"))
        top_stage = min(
            self.evidence["root_segment_stage_contribution"]["stage_contributions"],
            key=lambda item: item["contribution_to_cr_delta"],
        )
        root_segment = self.evidence["root_segment_stage_contribution"]
        layered = self.evidence.get("root_segment_layered_attribution") or {}
        first_level = layered.get("first_level") or []
        second_level = layered.get("second_level") or []

        summary_lines = [
            (
                f"整体 trigger 判断为 {trigger.get('severity', 'unknown')}，"
                f"CR 相对基线变化 {trigger.get('delta_pp', 0):.2f}pp，"
                f"阈值为 {trigger.get('threshold_pp', -2):.2f}pp。"
            ),
            (
                f"{top_city['city']} 的城市级 trigger 判断为 {top_city_trigger.get('severity', 'unknown')}，"
                f"变化 {top_city_trigger.get('delta_pp', 0):.2f}pp。"
            ),
            (
                f"{self.evidence['target_date']} 的整体 CR 异动主要集中在 {top_city['city']}，"
                f"该城市较基线少完单约 {abs(top_city['lost_completed_orders'])} 单。"
            ),
            (
                f"具体问题集中在 {root_segment['filters'].get('migrated_flag', '重点分组')}，"
                f"该分组 CR 从 {root_segment['baseline_cr']:.4f} 降到 {root_segment['target_cr']:.4f}。"
            ),
            (
                f"最明显的业务切片是 {top_hour['hour_bucket']} 和 {top_distance['distance_bucket']}，"
                f"需要优先排查这些场景下的承接逻辑。"
            ),
            (
                f"主导环节是 {top_stage['stage_label']}，贡献了 {self._to_pct(abs(top_stage['contribution_to_cr_delta']))} 的 CR 跌幅。"
            ),
            (
                f"代表性异常公司是 {top_merchant['merchant_id']}，其 CR 较基线下降 {self._to_pct(abs(top_merchant['delta_cr']))}。"
            ),
        ]
        if first_level:
            summary_lines.append(
                f"一级归因中影响最大的是 {first_level[0]['factor']}，影响 {first_level[0]['effect_pp']:.2f}pp。"
            )
        if second_level:
            summary_lines.append(
                f"二级归因中影响最大的是 {second_level[0]['factor']}，影响 {second_level[0]['effect_pp']:.2f}pp。"
            )
        external_context = self.evidence.get("external_city_context")
        if external_context:
            summary_lines.append(self._external_context_summary(external_context))
        return {
            "summary": " ".join(summary_lines),
            "trigger_assessment": trigger,
            "top_city_trigger": top_city_trigger,
            "top_city": top_city,
            "top_merchant": top_merchant,
            "top_hour": top_hour,
            "top_distance": top_distance,
            "top_stage": top_stage,
            "root_segment_layered_attribution": layered,
            "external_city_context": external_context,
        }

    def _build_audience_report(
        self,
        role: str,
        priority: int,
        reasons: Sequence[str],
    ) -> dict[str, Any]:
        if role == ROLE_ALGORITHM:
            report = self._algorithm_report()
        elif role == ROLE_OPERATIONS:
            report = self._operations_report()
        else:
            report = self._product_report()

        report["role"] = role
        report["priority"] = priority
        report["why_this_role"] = list(reasons)
        report["markdown"] = self._render_markdown_report(report)
        return report

    def _algorithm_report(self) -> dict[str, Any]:
        trigger = self.evidence.get("trigger_assessment") or {}
        top_city = self._first(self.evidence["city_anomalies"])
        top_city_trigger = self._find_city_trigger(top_city["city"])
        root_segment = self.evidence["root_segment_stage_contribution"]
        layered = self.evidence.get("root_segment_layered_attribution") or {}
        top_stage = min(
            root_segment["stage_contributions"],
            key=lambda item: item["contribution_to_cr_delta"],
        )
        top_hour = self._first(self.evidence["hour_anomalies"])
        top_distance = self._first(self.evidence["distance_anomalies"])
        first_level = layered.get("first_level") or []
        second_level = layered.get("second_level") or []

        findings = [
            (
                f"整体 trigger 结果为 {trigger.get('severity', 'unknown')}，"
                f"CR 变化 {trigger.get('delta_pp', 0):.2f}pp。"
            ),
            (
                f"{top_city['city']} 城市级 trigger 为 {top_city_trigger.get('severity', 'unknown')}，"
                f"变化 {top_city_trigger.get('delta_pp', 0):.2f}pp。"
            ),
            (
                f"深圳 migrated 组 CR 从 {root_segment['baseline_cr']:.4f} 降至 {root_segment['target_cr']:.4f}，"
                f"整体下降 {self._to_pct(abs(root_segment['delta_cr']))}。"
            ),
            (
                f"主导退化环节是 {top_stage['stage_label']}，基线 {top_stage['baseline_rate']:.4f}，"
                f"当天 {top_stage['target_rate']:.4f}，单环节贡献 {self._to_pct(abs(top_stage['contribution_to_cr_delta']))}。"
            ),
            (
                f"异常强集中在 {top_hour['hour_bucket']} + {top_distance['distance_bucket']}，"
                f"说明问题更像策略在高压长距离场景下退化，而不是全局随机波动。"
            ),
        ]
        if first_level:
            findings.append(
                f"一级归因显示 {first_level[0]['factor']} 是最大贡献因子，影响 {first_level[0]['effect_pp']:.2f}pp。"
            )
        if second_level:
            findings.append(
                f"二级归因显示 {second_level[0]['factor']} 是 AR 内部的最大贡献因子，影响 {second_level[0]['effect_pp']:.2f}pp。"
            )
        actions = [
            "对比深圳 migrated 与 non_migrated 的广播、派单、接驾前取消相关策略参数，确认是否存在配置偏差。",
            "抽查晚高峰 6km+ 场景下的候选司机覆盖、派单成功率、重试次数和超时阈值。",
            "核查 2025-03-18 当天是否上线了城市定制策略、迁移分组实验、长距离加权或供需预测变更。",
            "优先建立按城市 x migrated_flag x 时段 x 距离桶的 BR/后链路监控，避免问题只在 CR 汇总层暴露。",
        ]
        external_context = self.evidence.get("external_city_context")
        if external_context:
            actions.append(
                "将天气、节假日和本地新闻作为外部特征纳入异常分析，区分策略退化与外部冲击。"
            )
        return {
            "title": "给算法侧的归因报告",
            "tone": "使用指标和漏斗术语，强调策略退化与验证方向。",
            "key_findings": findings,
            "metrics_to_watch": [
                "广播成功率（BR）",
                "播单后取消率（CBA_after_broad）",
                "广播后留存率",
                "接驾前留存率",
                "派前留存率",
                "晚高峰 x 6km+ 场景 CR",
            ],
            "actions": actions,
        }

    def _operations_report(self) -> dict[str, Any]:
        trigger = self.evidence.get("trigger_assessment") or {}
        top_city = self._first(self.evidence["city_anomalies"])
        top_city_trigger = self._find_city_trigger(top_city["city"])
        top_merchants = self.evidence["merchant_anomalies"][:5]
        top_hour = self._first(self.evidence["hour_anomalies"])
        top_distance = self._first(self.evidence["distance_anomalies"])
        layered = self.evidence.get("root_segment_layered_attribution") or {}
        merchant_names = "、".join(item["merchant_id"] for item in top_merchants)

        findings = [
            (
                f"整体 trigger 判断为 {trigger.get('severity', 'unknown')}，"
                f"CR 变化 {trigger.get('delta_pp', 0):.2f}pp。"
            ),
            (
                f"但 {top_city['city']} 城市级 trigger 已达到 {top_city_trigger.get('severity', 'unknown')}，"
                f"变化 {top_city_trigger.get('delta_pp', 0):.2f}pp。"
            ),
            (
                f"CR 下滑主要发生在 {top_city['city']}，约少完单 {abs(top_city['lost_completed_orders'])} 单，"
                "其他城市基本稳定。"
            ),
            (
                f"异常对象集中在 {merchant_names} 等一批深圳迁移公司，"
                "不是零散个例，更像一组同类商家的系统性承接问题。"
            ),
            (
                f"问题主要出现在 {top_hour['hour_bucket']} 的 {top_distance['distance_bucket']} 单子，"
                "说明高峰期长距离单的履约承接最弱。"
            ),
        ]
        if layered.get("first_level"):
            findings.append(
                f"一级归因显示前链路问题更突出，首要因素是 {layered['first_level'][0]['factor']}。"
            )
        actions = [
            "先拉深圳迁移公司名单逐个核查当日供给、接单、取消、人工运营策略和司机侧反馈。",
            "重点看晚高峰 6km+ 是否存在运力不足、司机不愿接、补贴不足或调度规则未覆盖。",
            "针对异常公司先做临时运营兜底，如高峰运力补充、长距离激励、重点商家人工巡检。",
            "建立城市 x 公司 x 时段 x 距离桶的日报告警，避免只看到总 CR 下降后再追查。",
        ]
        external_context = self.evidence.get("external_city_context")
        if external_context:
            actions.append(
                "结合天气、节假日和本地新闻判断是否存在外部扰动，避免把外部事件误判为纯内部运营问题。"
            )
        return {
            "title": "给运营侧的归因报告",
            "tone": "弱化模型术语，强调城市、公司、场景和落地动作。",
            "key_findings": findings,
            "metrics_to_watch": [
                "城市 CR",
                "公司/商户 CR",
                "晚高峰承接率",
                "长距离单完单率",
                "异常公司损失完单数",
            ],
            "actions": actions,
        }

    def _product_report(self) -> dict[str, Any]:
        top_migrated = self._find_migrated_flag("migrated")
        top_non_migrated = self._find_migrated_flag("non_migrated")
        root_segment = self.evidence["root_segment_stage_contribution"]
        layered = self.evidence.get("root_segment_layered_attribution") or {}

        findings = [
            (
                f"问题几乎只出现在 migrated 组，migrated CR 下降 {self._to_pct(abs(top_migrated['delta_cr']))}，"
                f"而 non_migrated 仅下降 {self._to_pct(abs(top_non_migrated['delta_cr']))}。"
            ),
            (
                f"这意味着更可能是迁移后的产品配置、链路规则、默认参数或灰度逻辑差异，"
                "而不是全站性业务波动。"
            ),
            (
                f"从漏斗看，问题最先暴露在 {root_segment['stage_contributions'][0]['stage_label']} 一段，"
                "说明迁移链路上游规则就已经影响了承接。"
            ),
        ]
        if layered.get("first_level"):
            findings.append(
                f"一级归因里 {layered['first_level'][0]['factor']} 贡献最大，说明迁移后的关键规则先影响了前链路。"
            )
        actions = [
            "核对深圳 migrated 与 non_migrated 的产品配置差异，包括开关、规则模板、默认阈值和兜底逻辑。",
            "复盘 2025-03-18 前后是否有迁移批次、灰度范围扩张、配置发布或实验切流。",
            "补充迁移链路专项监控，至少覆盖 migrated_flag x 城市 x 时段 x 距离桶 的关键漏斗指标。",
            "如果确认是迁移侧配置问题，优先支持快速回滚或按城市/公司关闭问题配置。",
        ]
        if self.evidence.get("external_city_context"):
            actions.append("在迁移链路监控中增加外部环境标签，提升对外部事件冲击的解释能力。")
        return {
            "title": "给产品侧的归因报告",
            "tone": "强调迁移链路、配置一致性、功能开关和监控设计。",
            "key_findings": findings,
            "metrics_to_watch": [
                "migrated vs non_migrated CR",
                "迁移链路广播成功率",
                "迁移批次/灰度范围",
                "配置一致性校验结果",
            ],
            "actions": actions,
        }

    def _render_markdown_report(self, report: Mapping[str, Any]) -> str:
        lines = [
            f"# {report['title']}",
            "",
            "## 为什么需要这个角色介入",
        ]
        lines.extend(f"- {item}" for item in report["why_this_role"])
        lines.extend(
            [
                "",
                "## 关键结论",
            ]
        )
        lines.extend(f"- {item}" for item in report["key_findings"])
        lines.extend(
            [
                "",
                "## 建议重点关注指标",
            ]
        )
        lines.extend(f"- {item}" for item in report["metrics_to_watch"])
        lines.extend(
            [
                "",
                "## 建议动作",
            ]
        )
        lines.extend(f"- {item}" for item in report["actions"])
        return "\n".join(lines)

    def _external_context_summary(self, external_context: Mapping[str, Any]) -> str:
        weather = external_context.get("weather") or {}
        holidays = external_context.get("holidays") or {}
        news = external_context.get("news") or {}

        parts = []
        if weather:
            parts.append(
                f"外部环境上，{external_context.get('city')} 在 {external_context.get('target_date')} 的天气为 {weather.get('summary')}。"
            )
        if holidays.get("is_holiday"):
            holiday_name = None
            candidates = holidays.get("holidays_on_date") or holidays.get("local_holidays_on_date") or []
            if candidates:
                holiday_name = candidates[0].get("local_name") or candidates[0].get("name")
            if holiday_name:
                parts.append(f"当天是节假日：{holiday_name}。")
            else:
                parts.append("当天落在节假日。")
        elif holidays.get("nearby_holidays"):
            nearest = holidays["nearby_holidays"][0]
            parts.append(
                f"目标日期附近存在节假日 {nearest.get('local_name') or nearest.get('name')}，需关注假期扰动。"
            )
        if news.get("available") and news.get("article_count", 0) > 0:
            top_title = news["articles"][0].get("title")
            if top_title:
                parts.append(f"同期本地新闻样本显示：{top_title}。")
        return " ".join(parts)

    def _find_migrated_flag(self, flag: str) -> Mapping[str, Any]:
        for item in self.evidence.get("migrated_anomalies", []):
            if item.get("migrated_flag") == flag:
                return item
        raise KeyError(f"migrated_flag {flag!r} not found in evidence")

    def _find_city_trigger(self, city: str) -> Mapping[str, Any]:
        for item in self.evidence.get("city_trigger_summary", []):
            if item.get("city") == city:
                return item
        return {}

    @staticmethod
    def _first(items: Sequence[Mapping[str, Any]] | None) -> Mapping[str, Any]:
        if not items:
            raise ValueError("Expected a non-empty sequence.")
        return items[0]

    @staticmethod
    def _to_pct(value: float) -> str:
        return f"{value * 100:.2f}pp"

    @staticmethod
    def _deduplicate(items: Sequence[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for item in items:
            if item in seen:
                continue
            seen.add(item)
            result.append(item)
        return result
