"""更正联领域服务：待确认的称重可以凭更正联核对前后值，确认后按更正值结清。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService, DomainError, next_id
from app.services import weighing
from app.services.weighing import (
    CONFIRMED,
    CORRECTION_APPLIED,
    CORRECTION_PENDING,
    CORRECTION_WITHDRAWN,
    number,
    text,
    weight,
)
from app.store import now, stamp, store


class CorrectionService(BaseModuleService):
    MODULE = "correction"
    ENTITY = "更正联"
    OPERATION_TERM = "登记更正"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "登记编号", "车辆编号", "趟次", "联号", "田块编号",
        "原重量公斤", "更正后重量公斤", "更正原因", "生效时间", "备注说明",
    ]
    REQUIRED_FIELDS = [
        "车辆编号", "联号", "田块编号", "原重量公斤", "更正后重量公斤",
    ]
    STATUS_ORDER = [CORRECTION_PENDING, "已核对", CORRECTION_APPLIED, CORRECTION_WITHDRAWN]
    ACTION_RULES = {"撤回更正": CORRECTION_WITHDRAWN}
    NEGATIVE_ACTIONS = ["撤回更正"]

    def _target_slip(self, correction: dict[str, Any]) -> dict[str, Any] | None:
        identity = (
            text(correction.get("车辆编号")),
            text(correction.get("趟次")),
            text(correction.get("联号")),
            text(correction.get("田块编号")),
        )
        matches = [
            slip for slip in store.rows(weighing.WEIGH_MODULE)
            if weighing.slip_key(slip) == identity
            and slip.get("status") != weighing.WITHDRAWN
        ]
        return max(matches, key=lambda row: int(row.get("id", 0))) if matches else None

    def create_entry(self, values: dict[str, Any]):
        with store.edit(self.MODULE, weighing.WEIGH_MODULE):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]):
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not text(values.get(field))
        ]
        if missing:
            return None, missing, None
        before = number(values.get("原重量公斤"))
        after = number(values.get("更正后重量公斤"))
        if before is None or after is None:
            return None, [], "更正联的原重量和更正后重量必须是数字"
        if before <= 0 or after <= 0:
            return None, [], "更正联的原重量和更正后重量必须大于 0"
        rows = store.rows(self.MODULE)
        correction = {"id": next_id(rows)}
        correction.update({field: values.get(field) for field in self.LIST_FIELDS})
        correction["车辆编号"] = text(values.get("车辆编号"))
        correction["趟次"] = text(values.get("趟次"))
        correction["联号"] = text(values.get("联号"))
        correction["田块编号"] = text(values.get("田块编号"))
        correction["原重量公斤"] = weight(before)
        correction["更正后重量公斤"] = weight(after)
        correction["登记编号"] = text(values.get("登记编号")) or (
            f"CORR-{correction['车辆编号']}-{correction['趟次'] or '0'}"
            f"-{correction['联号']}-{correction['id']}"
        )
        correction["status"] = CORRECTION_PENDING
        correction["pending"] = True
        correction["abnormal"] = False
        correction["登记时间"] = now()

        slip = self._target_slip(correction)
        if slip is None:
            return None, [], (
                f"{correction['车辆编号']} 号车第 {correction['趟次'] or '—'} 趟"
                f"没有联号 {correction['联号']}（{correction['田块编号']}）的称重联，更正联无法登记"
            )
        if slip.get("status") == CONFIRMED:
            return None, [], (
                f"称重联 {correction['联号']} 已确认，不能再用更正联修改；"
                f"请撤回原联后重新提交"
            )
        if slip.get("status") == weighing.SETTLED:
            return None, [], (
                f"称重联 {correction['联号']} 已结清，不能再用更正联修改"
            )
        current = weighing.effective_weight(slip)
        if before != current:
            return None, [], (
                f"更正联原值 {weight(before)} 公斤与称重联当前 {current} 公斤不一致，"
                f"前后值对不上"
            )
        # 同一张待确认称重联只保留最后一张更正联，避免重复改重。
        for old in rows:
            if (
                old.get("status") in (CORRECTION_PENDING, "已核对")
                and weighing.slip_key(old) == weighing.slip_key(correction)
            ):
                old["status"] = CORRECTION_WITHDRAWN
                old["撤回时间"] = now()
                old["备注说明"] = f"被更正联 {correction['登记编号']} 替代"
                stamp(old)
        slip["更正联号"] = correction["登记编号"]
        slip["更正前公斤"] = weight(before)
        slip["更正后公斤"] = weight(after)
        stamp(slip)
        rows.append(correction)
        stamp(correction)
        return correction, [], (
            f"更正联已登记：{correction['田块编号']} {weight(before)}→{weight(after)} 公斤，"
            f"待核对确认"
        )

    def run_action(self, entry_id: int, action: str):
        with store.edit(self.MODULE):
            correction = store.find(self.MODULE, entry_id)
            if correction is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if action != "撤回更正":
                return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            if correction.get("status") == CORRECTION_WITHDRAWN:
                return correction, "更正联已撤回，无需重复操作"
            if correction.get("status") == CORRECTION_APPLIED:
                raise DomainError(
                    f"更正联 {correction.get('登记编号')} 已生效，不能撤回",
                    entry=correction,
                )
            correction["status"] = CORRECTION_WITHDRAWN
            correction["pending"] = False
            correction["abnormal"] = True
            correction["撤回时间"] = now()
            stamp(correction)
            return correction, f"更正联 {correction.get('登记编号')} 已撤回"
