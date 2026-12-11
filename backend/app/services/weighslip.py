"""称重联领域服务：同车分田提交、重投去重、更正核对与批量结清。

一张称重联的身份是「车辆编号 + 趟次 + 联号 + 田块编号」。同一辆车换一趟
再出现同号联属于另一张联，不能拿来串田抵消；同一身份重复提交只补打回执，
不再新增实收。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService, DomainError, next_id
from app.services import weighing
from app.services.weighing import (
    CONFIRMED,
    CORRECTION_APPLIED,
    CORRECTION_PENDING,
    PENDING,
    SETTLED,
    WITHDRAWN,
    effective_weight,
    identity_of,
    number,
    original_weight,
    receipt_no,
    settlement_no,
    settlement_slip_ids,
    slip_key,
    text,
    weight,
)
from app.store import now, stamp, store

CORRECTION_CHECKED = "已核对"


class WeighslipService(BaseModuleService):
    MODULE = "weighslip"
    ENTITY = "称重联"
    OPERATION_TERM = "提交称重"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "车辆编号", "趟次", "联号", "田块编号", "实称重量公斤",
        "过秤时间", "提交回执", "确认时间", "结清单号", "备注说明",
    ]
    REQUIRED_FIELDS = ["车辆编号", "趟次", "联号", "田块编号", "实称重量公斤"]
    STATUS_ORDER = [PENDING, CONFIRMED, SETTLED, WITHDRAWN]
    ACTION_RULES = {
        "确认称重": CONFIRMED,
        "核对更正": PENDING,
        "撤回称重": WITHDRAWN,
    }
    NEGATIVE_ACTIONS = ["撤回称重"]

    # ---- 提交 -------------------------------------------------------
    def _create_entry(self, values: dict[str, Any]):
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not text(values.get(field))
        ]
        if missing:
            return None, missing, None
        truck, trip, slip_no, field = identity_of(values)
        submitted = number(values.get("实称重量公斤"))
        if submitted is None or submitted <= 0:
            return None, [], "实称重量公斤必须是大于 0 的数字"
        rows = store.rows(self.MODULE)

        # 同车同趟同号联不能落到另一块田，否则就是串田。
        same_slip = [
            row for row in rows
            if text(row.get("车辆编号")) == truck
            and text(row.get("趟次")) == trip
            and text(row.get("联号")) == slip_no
            and row.get("status") != WITHDRAWN
        ]
        cross_field = [row for row in same_slip if text(row.get("田块编号")) != field]
        if cross_field:
            other = cross_field[0]
            raise DomainError(
                f"联号 {slip_no} 在 {truck} 号车第 {trip} 趟已登记为"
                f"{other.get('田块编号')}，不能串作{field}",
                entry=other,
            )

        existing = next(
            (row for row in same_slip if text(row.get("田块编号")) == field), None
        )
        if existing is not None:
            current = effective_weight(existing)
            if submitted != current:
                raise DomainError(
                    f"重复提交与原联重量不一致：原联 {current} 公斤，"
                    f"本次 {weight(submitted)} 公斤，请改走更正联",
                    entry=existing,
                )
            receipt = text(existing.get("提交回执")) or receipt_no(truck, trip, slip_no)
            existing["提交回执"] = receipt
            existing["最近提交时间"] = now()
            existing["重投次数"] = int(existing.get("重投次数") or 0) + 1
            if existing.get("status") == SETTLED:
                message = (
                    f"称重联 {slip_no} 已结清并计入实收 {weight(existing.get('实收重量公斤')) or current} 公斤，"
                    f"本次重投不重复计入；回执 {receipt}"
                )
            else:
                message = (
                    f"称重联 {slip_no} 已提交过，本次为重投，实收不重复计入；回执 {receipt}"
                )
            existing["本次是否新增"] = False
            stamp(existing)
            return existing, [], message

        rows_list = store.rows(self.MODULE)
        entry = {"id": next_id(rows_list)}
        entry.update({field_name: values.get(field_name) for field_name in self.LIST_FIELDS})
        entry["车辆编号"] = truck
        entry["趟次"] = trip
        entry["联号"] = slip_no
        entry["田块编号"] = field
        entry["实称重量公斤"] = weight(submitted)
        entry["过秤时间"] = text(values.get("过秤时间")) or now()
        entry["提交回执"] = receipt_no(truck, trip, slip_no)
        entry["status"] = PENDING
        entry["pending"] = True
        entry["abnormal"] = False
        entry["本次是否新增"] = True
        entry["提交时间"] = now()
        rows_list.append(entry)
        stamp(entry)
        return entry, [], f"称重联已提交，回执 {entry['提交回执']}"

    # ---- 动作 -------------------------------------------------------
    def run_action(self, entry_id: int, action: str):
        if action in ("结清本联", "结清"):
            return self._settle_single_by_id(entry_id)
        with store.edit(self.MODULE, weighing.CORRECTION_MODULE, weighing.SETTLE_MODULE):
            return self._apply_action(entry_id, action)

    def _apply_action(self, entry_id: int, action: str):
        slip = store.find(self.MODULE, entry_id)
        if slip is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "确认称重":
            return self._confirm(slip)
        if action == "核对更正":
            return self._check_correction(slip)
        if action in ("撤回称重", "撤回记录"):
            return self._withdraw(slip)
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

    def _matching_corrections(self, slip: dict[str, Any], statuses: tuple[str, ...]):
        return [
            row for row in store.rows(weighing.CORRECTION_MODULE)
            if text(row.get("车辆编号")) == text(slip.get("车辆编号"))
            and text(row.get("趟次")) == text(slip.get("趟次"))
            and text(row.get("联号")) == text(slip.get("联号"))
            and text(row.get("田块编号")) == text(slip.get("田块编号"))
            and row.get("status") in statuses
        ]

    def _confirm(self, slip: dict[str, Any]):
        status = slip.get("status")
        if status == WITHDRAWN:
            return None, f"称重联 {slip.get('联号')} 已撤回，不能确认"
        if status == SETTLED:
            raise DomainError(
                f"称重联 {slip.get('联号')} 已结清，实收 {weight(slip.get('实收重量公斤'))} 公斤，"
                f"不能重复计入",
                entry=slip,
            )
        pending = sorted(
            self._matching_corrections(slip, (CORRECTION_PENDING, CORRECTION_CHECKED)),
            key=lambda row: int(row.get("id", 0)),
        )
        applied = pending[-1] if pending else None
        before = effective_weight(slip)
        if applied is not None:
            correction_before = number(applied.get("原重量公斤"))
            if correction_before != before:
                raise DomainError(
                    f"更正联 {applied.get('登记编号')} 的原值 {weight(correction_before)} 公斤"
                    f"与本联当前 {before} 公斤不一致，不能确认",
                    entry={**slip, "更正联": applied},
                )
            if not text(slip.get("原始重量公斤")):
                slip["原始重量公斤"] = weight(correction_before)
            slip["实称重量公斤"] = weight(applied.get("更正后重量公斤"))
            slip["更正联号"] = applied.get("登记编号")
            slip["更正前公斤"] = weight(correction_before)
            slip["更正后公斤"] = weight(applied.get("更正后重量公斤"))
            applied["status"] = CORRECTION_APPLIED
            applied["生效时间"] = now()
            stamp(applied)
        slip["status"] = CONFIRMED
        slip["pending"] = False
        slip["abnormal"] = False
        slip["确认时间"] = now()
        if slip.get("更正联号"):
            slip["原始重量公斤"] = slip.get("原始重量公斤") or slip.get("更正前公斤")
            slip["更正生效时间"] = now()
        stamp(slip)
        if applied is not None:
            return slip, (
                f"称重联 {slip.get('联号')} 已确认，凭更正联 {applied.get('登记编号')} "
                f"由 {weight(applied.get('原重量公斤'))} 公斤更正为 "
                f"{weight(applied.get('更正后重量公斤'))} 公斤"
            )
        return slip, f"称重联 {slip.get('联号')} 已确认，实称 {effective_weight(slip)} 公斤"

    def _check_correction(self, slip: dict[str, Any]):
        corrections = sorted(
            self._matching_corrections(slip, (CORRECTION_PENDING, CORRECTION_CHECKED)),
            key=lambda row: int(row.get("id", 0)),
        )
        if not corrections:
            raise DomainError(
                f"称重联 {slip.get('联号')} 没有待核对的更正联，无法核对前后值",
                entry=slip,
            )
        correction = corrections[-1]
        before = number(correction.get("原重量公斤"))
        after = number(correction.get("更正后重量公斤"))
        current = effective_weight(slip)
        if before != current:
            raise DomainError(
                f"更正联 {correction.get('登记编号')} 原值 {weight(before)} 公斤与"
                f"称重联当前 {current} 公斤不一致，前后值核对不通过",
                entry={**slip, "更正联": correction},
            )
        correction["status"] = CORRECTION_CHECKED
        correction["核对时间"] = now()
        stamp(correction)
        slip["更正核对"] = {
            "更正联": correction.get("登记编号"),
            "原重量公斤": weight(before),
            "更正后重量公斤": weight(after),
            "核对时间": correction["核对时间"],
            "状态": CORRECTION_CHECKED,
        }
        stamp(slip)
        return slip, (
            f"核对通过：称重联 {slip.get('联号')}（{slip.get('田块编号')}）"
            f"原值 {weight(before)} 公斤，更正后 {weight(after)} 公斤；"
            f"确认称重后按 {weight(after)} 公斤结清"
        )

    def _withdraw(self, slip: dict[str, Any]):
        if slip.get("status") == SETTLED:
            raise DomainError(
                f"称重联 {slip.get('联号')} 已被结清单 {slip.get('结清单号')} 消费，不能撤回",
                entry=slip,
            )
        for correction in self._matching_corrections(
            slip, (CORRECTION_PENDING, CORRECTION_CHECKED)
        ):
            correction["status"] = weighing.CORRECTION_WITHDRAWN
            correction["撤回时间"] = now()
            stamp(correction)
        slip["status"] = WITHDRAWN
        slip["pending"] = False
        slip["abnormal"] = True
        slip["撤回时间"] = now()
        stamp(slip)
        return slip, f"称重联 {slip.get('联号')} 已撤回"

    # ---- 批量结清 ---------------------------------------------------
    def settle_batch(
        self,
        truck: str,
        trip: str | None = None,
        fields: list[dict[str, Any]] | None = None,
        operator: str | None = None,
        remark: str | None = None,
    ) -> dict[str, Any]:
        """Settle fields of one truck; returns per-field evidence, never silently skips.

        Each item accepts ``实收重量公斤`` (alias ``实称重量公斤``) as the
        quantity the yield clerk weighed for that field.
        """
        truck = text(truck)
        if not truck:
            raise DomainError("缺少车辆编号，无法批量结清")
        trip = text(trip) or None
        with store.edit(
            self.MODULE, weighing.SETTLE_MODULE, weighing.CORRECTION_MODULE
        ):
            return self._settle_batch(truck, trip, fields, operator, remark)

    def _settle_batch(
        self,
        truck: str,
        trip: str | None,
        fields: list[dict[str, Any]] | None,
        operator: str | None,
        remark: str | None,
    ) -> dict[str, Any]:
        targets: list[tuple[str, str, float | None]] = []
        truck_trips = sorted({
            text(slip.get("趟次"))
            for slip in weighing.slips_for(truck)
            if text(slip.get("趟次"))
        })
        if fields:
            for item in fields:
                field = text(item.get("田块编号"))
                if not field:
                    raise DomainError("结清明细缺少田块编号")
                item_trip = text(item.get("趟次")) or trip or ""
                if not item_trip:
                    if len(truck_trips) == 1:
                        item_trip = truck_trips[0]
                    elif truck_trips:
                        raise DomainError(
                            f"{truck} 号车有多趟称重（{'、'.join(truck_trips)}），"
                            f"{field} 必须指明趟次，否则可能串田",
                        )
                requested = number(
                    item.get("实收重量公斤")
                    if item.get("实收重量公斤") is not None
                    else item.get("实称重量公斤")
                )
                if requested is not None and requested < 0:
                    raise DomainError(f"{field} 的实收重量不能为负数")
                if (item_trip, field) not in [(t, f) for t, f, _ in targets]:
                    targets.append((item_trip, field, requested))
        else:
            ledger = weighing.build_ledger(truck, trip)
            for group in ledger["田块"]:
                targets.append(
                    (text(group["趟次"]), text(group["田块编号"]), None)
                )

        results = []
        for target_trip, field, requested in targets:
            results.append(
                self._settle_field(truck, target_trip, field, requested, operator, remark)
            )

        ledger = weighing.build_ledger(truck, trip)
        settled = [row for row in results if row["状态"] == SETTLED]
        waiting = [row for row in results if row["状态"] != SETTLED]
        if not results:
            ok = False
            message = f"{truck} 号车没有可结清的田块凭据"
        elif not waiting:
            ok = True
            message = "；".join(
                f"{row['田块编号']} 已结清 {row['实收重量公斤']} 公斤"
                for row in settled
            )
        else:
            ok = not settled
            message = "；".join(
                [f"{row['田块编号']} 已结清 {row['实收重量公斤']} 公斤" for row in settled]
                + [
                    f"{row['田块编号']} {row['状态']}：{row['等待原因'] or row['凭据']}"
                    for row in waiting
                ]
            )
            if settled:
                message = f"部分完成，{message}"
        return {
            "ok": ok,
            "车辆编号": truck,
            "趟次": trip,
            "结果": results,
            "本次已结清": settled,
            "等待": waiting,
            "部分完成": bool(settled) and bool(waiting),
            "message": message,
            "账本": ledger,
        }

    def _settle_field(
        self,
        truck: str,
        trip: str,
        field: str,
        requested: float | None,
        operator: str | None,
        remark: str | None,
    ) -> dict[str, Any]:
        slips = weighing.slips_for(truck, trip or None)
        field_slips = [
            slip for slip in slips
            if text(slip.get("趟次")) == trip and text(slip.get("田块编号")) == field
        ]
        settlements = weighing.settlements_for(truck, trip or None)
        field_settlements = [
            row for row in settlements
            if text(row.get("趟次")) == trip and text(row.get("田块编号")) == field
        ]
        consumed: set[int] = set()
        for settlement in field_settlements:
            consumed |= settlement_slip_ids(settlement)

        confirmed = [
            slip for slip in field_slips
            if slip.get("status") == CONFIRMED and int(slip.get("id", 0)) not in consumed
        ]
        pending = [slip for slip in field_slips if slip.get("status") == PENDING]
        corrections = [
            row for row in weighing.corrections_for(truck, trip or None)
            if text(row.get("趟次")) == trip
            and text(row.get("田块编号")) == field
            and row.get("status") in (CORRECTION_PENDING, CORRECTION_CHECKED)
        ]

        if not confirmed or pending:
            if pending:
                evidence = "；".join(
                    f"称重联 {slip.get('联号')} 仍为待确认，实称 "
                    f"{effective_weight(slip)} 公斤"
                    for slip in pending
                )
                detail = [
                    {
                        "更正联": row.get("登记编号"),
                        "原重量公斤": weight(row.get("原重量公斤")),
                        "更正后重量公斤": weight(row.get("更正后重量公斤")),
                        "状态": row.get("status"),
                    }
                    for row in corrections
                ]
                return {
                    "ok": False,
                    "车辆编号": truck,
                    "趟次": trip,
                    "田块编号": field,
                    "状态": "等待确认",
                    "可结清": False,
                    "实收重量公斤": sum(
                        number(row.get("实收重量公斤")) or 0
                        for row in field_settlements
                    ) or None,
                    "本次新增实收": 0,
                    "等待原因": evidence,
                    "凭据": evidence,
                    "更正联": detail,
                    "结清单号": [row.get("结清单号") for row in field_settlements],
                    "关联称重联": [slip.get("id") for slip in field_slips],
                }
            if field_settlements:
                existing = field_settlements[-1]
                actual = weight(existing.get("实收重量公斤"))
                if requested is not None and requested != (number(actual) or 0):
                    evidence = (
                        f"{field} 已于结清单 {existing.get('结清单号')} 结清 "
                        f"{actual} 公斤，本次提交 {weight(requested)} 公斤与原结清不一致，"
                        f"不能改写已计入的实收"
                    )
                    return {
                        "ok": False,
                        "车辆编号": truck,
                        "趟次": trip,
                        "田块编号": field,
                        "状态": "重量不一致",
                        "可结清": False,
                        "实收重量公斤": actual,
                        "本次新增实收": 0,
                        "等待原因": evidence,
                        "凭据": evidence,
                        "更正联": [],
                        "结清单号": [row.get("结清单号") for row in field_settlements],
                        "关联称重联": sorted(consumed),
                    }
                return {
                    "ok": True,
                    "车辆编号": truck,
                    "趟次": trip,
                    "田块编号": field,
                    "状态": SETTLED,
                    "可结清": False,
                    "实收重量公斤": actual,
                    "本次新增实收": 0,
                    "等待原因": "",
                    "凭据": (
                        f"结清单 {existing.get('结清单号')} 已计入 {actual} 公斤，"
                        f"关联称重联 {sorted(settlement_slip_ids(existing))}，本次重投不重复计入"
                    ),
                    "结清单号": [row.get("结清单号") for row in field_settlements],
                    "关联称重联": sorted(consumed),
                }
            if field_slips:
                evidence = "；".join(
                    f"称重联 {slip.get('联号')} 当前为{slip.get('status')}，不是可结清的有效凭据"
                    for slip in field_slips
                )
            else:
                evidence = f"缺少{field}有效称重联凭据"
            return {
                "ok": False,
                "车辆编号": truck,
                "趟次": trip,
                "田块编号": field,
                "状态": "缺少凭据",
                "可结清": False,
                "实收重量公斤": None,
                "本次新增实收": 0,
                "等待原因": evidence,
                "凭据": evidence,
                "更正联": [],
                "结清单号": [],
                "关联称重联": [],
            }

        expected = sum(effective_weight(slip) or 0 for slip in confirmed)
        if requested is not None and abs(requested - expected) > 0.009:
            evidence = (
                f"{field} 已确认称重联合计 {weight(expected)} 公斤，"
                f"本次提交 {weight(requested)} 公斤，凭据不一致，不能结清"
            )
            return {
                "ok": False,
                "车辆编号": truck,
                "趟次": trip,
                "田块编号": field,
                "状态": "重量不一致",
                "可结清": False,
                "实收重量公斤": weight(expected),
                "本次新增实收": 0,
                "等待原因": evidence,
                "凭据": evidence,
                "更正联": [],
                "结清单号": [],
                "关联称重联": [slip.get("id") for slip in confirmed],
            }

        settlement = {
            "id": next_id(store.rows(weighing.SETTLE_MODULE)),
            "结清单号": settlement_no(truck, trip, field),
            "车辆编号": truck,
            "趟次": trip,
            "田块编号": field,
            "实收重量公斤": weight(expected),
            "关联联号": ",".join(text(slip.get("联号")) for slip in confirmed),
            "关联称重联": [int(slip.get("id")) for slip in confirmed],
            "结清时间": now(),
            "操作人": text(operator) or "产量员",
            "备注说明": text(remark),
            "status": SETTLED,
            "pending": False,
            "abnormal": False,
        }
        stamp(settlement)
        store.rows(weighing.SETTLE_MODULE).append(settlement)
        for slip in confirmed:
            slip["status"] = SETTLED
            slip["pending"] = False
            slip["结清单号"] = settlement["结清单号"]
            slip["实收重量公斤"] = settlement["实收重量公斤"]
            slip["结清时间"] = settlement["结清时间"]
            stamp(slip)
        for correction in corrections:
            correction["状态说明"] = f"已随结清单 {settlement['结清单号']} 生效"
        evidence = "；".join(
            f"称重联 {slip.get('联号')}（{weight(effective_weight(slip))} 公斤）"
            for slip in confirmed
        )
        return {
            "ok": True,
            "车辆编号": truck,
            "趟次": trip,
            "田块编号": field,
            "状态": SETTLED,
            "可结清": False,
            "实收重量公斤": settlement["实收重量公斤"],
            "本次新增实收": settlement["实收重量公斤"],
            "结清单号": settlement["结清单号"],
            "等待原因": "",
            "凭据": f"{evidence} 已计入结清单 {settlement['结清单号']}",
            "更正联": [
                {
                    "更正联": row.get("登记编号"),
                    "原重量公斤": weight(row.get("原重量公斤")),
                    "更正后重量公斤": weight(row.get("更正后重量公斤")),
                    "状态": row.get("status"),
                }
                for row in corrections
            ],
            "关联称重联": settlement["关联称重联"],
            "结清单": settlement,
        }

    def _settle_single_by_id(self, entry_id: int):
        slip = store.find(self.MODULE, entry_id)
        if slip is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        return self._settle_single(slip)

    def _settle_single(self, slip: dict[str, Any]):
        if slip.get("status") != CONFIRMED:
            raise DomainError(
                f"称重联 {slip.get('联号')} 当前为{slip.get('status')}，不能单独结清",
                entry=slip,
            )
        result = self._settle_batch(
            text(slip.get("车辆编号")),
            text(slip.get("趟次")),
            [{
                "趟次": slip.get("趟次"),
                "田块编号": slip.get("田块编号"),
                "实收重量公斤": effective_weight(slip),
            }],
            None,
            None,
        )
        if not result["ok"]:
            waiting = result["等待"][0] if result["等待"] else {}
            raise DomainError(
                waiting.get("等待原因") or result["message"],
                entry=slip,
            )
        return slip, result["message"]
