"""称重结清领域逻辑：同车分田称重联、更正联与实收结清联的共同读模型。

这里的函数只负责计算，不直接开放接口；写操作由称重联服务在同一个
``store.edit`` 事务里调用，保证「称重联被消费」与「结清联生成」要么一起
成功，要么一起回滚。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

WEIGH_MODULE = "weighslip"
SETTLE_MODULE = "settlement"
CORRECTION_MODULE = "correction"

PENDING = "待确认"
CONFIRMED = "已确认"
SETTLED = "已结清"
WITHDRAWN = "已撤回"

CORRECTION_PENDING = "待核对"
CORRECTION_APPLIED = "已生效"
CORRECTION_WITHDRAWN = "已撤回"


def text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def number(value: Any) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def weight(value: Any) -> int | float | None:
    parsed = number(value)
    if parsed is None:
        return None
    return int(parsed) if parsed.is_integer() else round(parsed, 2)


def effective_weight(slip: dict[str, Any]) -> int | float | None:
    """The weight a slip currently counts as (corrections rewrite 实称重量公斤)."""
    return weight(slip.get("实称重量公斤"))


def original_weight(slip: dict[str, Any]) -> int | float | None:
    original = slip.get("原始重量公斤")
    return weight(original) if text(original) else effective_weight(slip)


def slip_key(slip: dict[str, Any]) -> tuple[str, str, str, str]:
    """Identity of one weigh slip: truck + trip + slip number + field.

    The same slip number may legitimately appear in another trip of the same
    truck; scoping the key by trip and field keeps those slips from being
    consumed for the wrong field.
    """
    return (
        text(slip.get("车辆编号")),
        text(slip.get("趟次")),
        text(slip.get("联号")),
        text(slip.get("田块编号")),
    )


def identity_of(values: dict[str, Any]) -> tuple[str, str, str, str]:
    return (
        text(values.get("车辆编号")),
        text(values.get("趟次")),
        text(values.get("联号")),
        text(values.get("田块编号")),
    )


def receipt_no(truck: str, trip: str, slip_no: str) -> str:
    """Deterministic receipt number so a retried submission gets the same receipt."""
    return f"RCPT-{truck}-{trip or '0'}-{slip_no or 'NA'}"


def settlement_no(truck: str, trip: str, field: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    return f"SET-{truck}-{trip or '0'}-{field}-{stamp}"


def _scoped(rows: list[dict[str, Any]], truck: str, trip: str | None) -> list[dict[str, Any]]:
    result = []
    for row in rows:
        if text(row.get("车辆编号")) != truck:
            continue
        if trip not in (None, "") and text(row.get("趟次")) != trip:
            continue
        result.append(row)
    return result


def slips_for(truck: str, trip: str | None = None) -> list[dict[str, Any]]:
    rows = _scoped(store.rows(WEIGH_MODULE), truck, trip)
    return [row for row in rows if row.get("status") != WITHDRAWN]


def settlements_for(truck: str, trip: str | None = None) -> list[dict[str, Any]]:
    rows = _scoped(store.rows(SETTLE_MODULE), truck, trip)
    return [row for row in rows if row.get("status") != WITHDRAWN]


def corrections_for(truck: str, trip: str | None = None) -> list[dict[str, Any]]:
    rows = _scoped(store.rows(CORRECTION_MODULE), truck, trip)
    return [row for row in rows if row.get("status") != CORRECTION_WITHDRAWN]


def settlement_slip_ids(settlement: dict[str, Any]) -> set[int]:
    raw = settlement.get("关联称重联")
    if isinstance(raw, list):
        ids = raw
    else:
        ids = text(raw).replace("，", ",").split(",")
    result: set[int] = set()
    for item in ids:
        try:
            result.add(int(str(item).strip()))
        except (TypeError, ValueError):
            continue
    return result


def _settlement_amount(settlement: dict[str, Any]) -> float:
    return number(settlement.get("实收重量公斤")) or 0.0


def _slip_brief(slip: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": slip.get("id"),
        "联号": slip.get("联号"),
        "趟次": slip.get("趟次"),
        "田块编号": slip.get("田块编号"),
        "原始重量公斤": original_weight(slip),
        "当前重量公斤": effective_weight(slip),
        "状态": slip.get("status"),
        "提交回执": slip.get("提交回执") or "",
        "结清单号": slip.get("结清单号") or "",
        "实收重量公斤": weight(slip.get("实收重量公斤")),
    }


def _correction_brief(correction: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": correction.get("id"),
        "登记编号": correction.get("登记编号"),
        "联号": correction.get("联号"),
        "田块编号": correction.get("田块编号"),
        "原重量公斤": weight(correction.get("原重量公斤")),
        "更正后重量公斤": weight(correction.get("更正后重量公斤")),
        "状态": correction.get("status"),
    }


def _field_groups(truck: str, trip: str | None):
    slips = slips_for(truck, trip)
    settlements = settlements_for(truck, trip)
    corrections = corrections_for(truck, trip)

    keys: set[tuple[str, str]] = set()
    for slip in slips:
        keys.add((text(slip.get("趟次")), text(slip.get("田块编号"))))
    for settlement in settlements:
        keys.add((text(settlement.get("趟次")), text(settlement.get("田块编号"))))
    for correction in corrections:
        keys.add((text(correction.get("趟次")), text(correction.get("田块编号"))))
    return slips, settlements, corrections, sorted(keys)


def _build_group(
    truck: str,
    trip: str | None,
    field: str,
    slips: list[dict[str, Any]],
    settlements: list[dict[str, Any]],
    corrections: list[dict[str, Any]],
) -> dict[str, Any]:
    field_slips = [
        slip for slip in slips
        if text(slip.get("趟次")) == trip and text(slip.get("田块编号")) == field
    ]
    field_settlements = [
        row for row in settlements
        if text(row.get("趟次")) == trip and text(row.get("田块编号")) == field
    ]
    field_corrections = [
        row for row in corrections
        if text(row.get("趟次")) == trip and text(row.get("田块编号")) == field
    ]
    consumed = set()
    for settlement in field_settlements:
        consumed |= settlement_slip_ids(settlement)

    pending = [slip for slip in field_slips if slip.get("status") == PENDING]
    confirmed = [slip for slip in field_slips if slip.get("status") == CONFIRMED]
    settled_slips = [
        slip for slip in field_slips
        if slip.get("status") == SETTLED or int(slip.get("id", 0)) in consumed
    ]
    withdrawn = [
        slip for slip in _scoped(store.rows(WEIGH_MODULE), truck, trip)
        if text(slip.get("田块编号")) == field and slip.get("status") == WITHDRAWN
    ]

    actual = sum(_settlement_amount(row) for row in field_settlements)
    current = sum(
        number(slip.get("实称重量公斤")) or 0 for slip in field_slips
    )
    pending_corrections = [
        row for row in field_corrections if row.get("status") == CORRECTION_PENDING
    ]

    evidence_parts: list[str] = []
    if pending:
        for slip in pending:
            evidence_parts.append(
                f"称重联 {slip.get('联号')}（{field}，"
                f"{weight(slip.get('实称重量公斤'))} 公斤）尚未确认"
            )
            for correction in pending_corrections:
                if text(correction.get("联号")) in ("", text(slip.get("联号"))):
                    evidence_parts.append(
                        f"更正联 {correction.get('登记编号')} 核对前后值 "
                        f"{weight(correction.get('原重量公斤'))}→"
                        f"{weight(correction.get('更正后重量公斤'))} 公斤，"
                        f"确认后按 {weight(correction.get('更正后重量公斤'))} 公斤结清"
                    )
    if confirmed:
        for slip in confirmed:
            evidence_parts.append(
                f"称重联 {slip.get('联号')}（{field}，"
                f"{weight(slip.get('实称重量公斤'))} 公斤）已确认，可结清"
            )
    if settled_slips or field_settlements:
        for settlement in field_settlements:
            evidence_parts.append(
                f"结清单 {settlement.get('结清单号')} 已计入 "
                f"{weight(settlement.get('实收重量公斤'))} 公斤"
            )
    if not evidence_parts:
        if withdrawn:
            evidence_parts.append(f"{field} 的称重联已撤回，缺少有效凭据")
        else:
            evidence_parts.append(f"缺少{field}有效称重联凭据")

    if pending:
        status = "等待确认"
        can_settle = False
        waiting_reason = "；".join(evidence_parts)
    elif confirmed:
        status = "可结清"
        can_settle = True
        waiting_reason = ""
    elif settled_slips or field_settlements:
        status = SETTLED
        can_settle = False
        waiting_reason = ""
    else:
        status = "缺少凭据"
        can_settle = False
        waiting_reason = "；".join(evidence_parts)

    return {
        "车辆编号": truck,
        "趟次": trip,
        "田块编号": field,
        "状态": status,
        "可结清": can_settle,
        "实收重量公斤": weight(actual) if field_settlements else None,
        "当前称重合计公斤": weight(current),
        "原始称重合计公斤": weight(
            sum(number(slip.get("原始重量公斤")) or number(slip.get("实称重量公斤")) or 0
                for slip in field_slips)
        ),
        "关联称重联": [_slip_brief(slip) for slip in field_slips],
        "结清单号": [row.get("结清单号") for row in field_settlements],
        "更正联": [_correction_brief(row) for row in field_corrections],
        "等待原因": waiting_reason,
        "凭据": "；".join(evidence_parts),
    }


def build_ledger(truck: str, trip: str | None = None) -> dict[str, Any]:
    """Read model for one truck (optionally one trip) and all of its fields."""
    truck = text(truck)
    trip = text(trip) or None
    slips, settlements, corrections, keys = _field_groups(truck, trip)
    groups = [
        _build_group(truck, key_trip, key_field, slips, settlements, corrections)
        for key_trip, key_field in keys
    ]
    total_actual = sum(number(row.get("实收重量公斤")) or 0 for row in settlements)
    completed = [group for group in groups if group["状态"] == SETTLED]
    waiting = [group for group in groups if group["状态"] != SETTLED]
    missing = [
        {
            "趟次": group["趟次"],
            "田块编号": group["田块编号"],
            "状态": group["状态"],
            "原因": group["等待原因"] or group["凭据"],
            "凭据": group["凭据"],
        }
        for group in waiting
    ]
    can_complete = bool(groups) and not waiting
    return {
        "ok": True,
        "车辆编号": truck,
        "趟次": trip,
        "田块": groups,
        "称重联": [_slip_brief(slip) for slip in slips],
        "结清": [
            {
                "id": row.get("id"),
                "结清单号": row.get("结清单号"),
                "趟次": row.get("趟次"),
                "田块编号": row.get("田块编号"),
                "实收重量公斤": weight(row.get("实收重量公斤")),
                "关联称重联": sorted(settlement_slip_ids(row)),
                "关联联号": row.get("关联联号"),
                "结清时间": row.get("结清时间"),
                "状态": row.get("status"),
            }
            for row in settlements
        ],
        "更正联": [_correction_brief(row) for row in corrections],
        "实收合计公斤": weight(total_actual),
        "已结清田块": [
            {"趟次": group["趟次"], "田块编号": group["田块编号"],
             "实收重量公斤": group["实收重量公斤"]}
            for group in completed
        ],
        "待办田块": [
            {"趟次": group["趟次"], "田块编号": group["田块编号"],
             "状态": group["状态"], "原因": group["等待原因"] or group["凭据"]}
            for group in waiting
        ],
        "可全部收完": can_complete,
        "缺失凭据": missing,
        "汇总说明": (
            f"{truck} 号车各田块均已结清，可以收尾"
            if can_complete
            else f"{truck} 号车还有 {len(waiting)} 块田缺少有效结清凭据，不能标作已全部收完"
            if groups
            else f"{truck} 号车尚无称重联凭据"
        ),
        "生成时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def harvest_settlement(harvest: dict[str, Any]) -> dict[str, Any]:
    """Harvest-side view: which field can end, backed by consumed weigh slips."""
    truck = text(harvest.get("运输车辆"))
    trip = text(harvest.get("运输趟次")) or None
    ledger = build_ledger(truck, trip)
    original_slips = [
        {
            "联号": slip.get("联号"),
            "趟次": slip.get("趟次"),
            "田块编号": slip.get("田块编号"),
            "原始重量公斤": original_weight(slip),
            "当前重量公斤": effective_weight(slip),
            "状态": slip.get("status"),
            "提交回执": slip.get("提交回执") or "（回执丢失，待补登）",
            "结清单号": slip.get("结清单号") or "",
            "实收重量公斤": weight(slip.get("实收重量公斤")),
        }
        for slip in _scoped(store.rows(WEIGH_MODULE), truck, trip)
    ]
    return {
        "ok": bool(truck),
        "收获安排": {
            "id": harvest.get("id"),
            "登记编号": harvest.get("登记编号"),
            "车辆编号": truck,
            "趟次": trip,
            "状态": harvest.get("status"),
            "收获日期": harvest.get("收获日期"),
            "预计产量": harvest.get("预计产量"),
            "实收合计公斤": weight(harvest.get("实收合计公斤")),
        },
        "原始称重联": original_slips,
        "田块结清": ledger["田块"],
        "实收合计公斤": ledger["实收合计公斤"],
        "可全部收完": ledger["可全部收完"],
        "缺失凭据": ledger["缺失凭据"],
        "账本": ledger,
        "message": (
            f"可以办理收尾：{ledger['汇总说明']}"
            if ledger["可全部收完"]
            else ledger["汇总说明"]
        ),
    }
