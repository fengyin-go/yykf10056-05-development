"""实收结清联领域服务：收获安排凭结清单确认哪块田的作业可以结束。"""
from __future__ import annotations

from typing import Any

from app.services import weighing
from app.services.base import BaseModuleService, DomainError
from app.services.weighing import SETTLED, text, weight
from app.store import now, stamp, store

# 延迟导入避免与 services 注册表循环依赖。
SERVICES: dict = {}


def register(services: dict) -> None:
    global SERVICES
    SERVICES = services


class SettlementService(BaseModuleService):
    MODULE = "settlement"
    ENTITY = "实收结清联"
    OPERATION_TERM = "确认结清"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "结清单号", "车辆编号", "趟次", "田块编号", "实收重量公斤",
        "关联联号", "结清时间", "操作人", "备注说明",
    ]
    REQUIRED_FIELDS = ["车辆编号", "田块编号", "实收重量公斤"]
    STATUS_ORDER = [SETTLED, "已撤回"]
    ACTION_RULES = {"撤回结清": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回结清"]

    def create_entry(self, values: dict):
        """结清联只能由称重联结清产生，手工登记同样走同一套凭据校验。"""
        truck = text(values.get("车辆编号"))
        field = text(values.get("田块编号"))
        if not truck or not field:
            return None, [name for name in ("车辆编号", "田块编号") if not text(values.get(name))], None
        service = SERVICES.get("weighslip") if SERVICES else None
        if service is None:
            return None, [], "称重联服务未就绪，无法生成结清联"
        result = service.settle_batch(
            truck,
            text(values.get("趟次")) or None,
            [{
                "田块编号": field,
                "实收重量公斤": values.get("实收重量公斤"),
            }],
            values.get("操作人"),
            values.get("备注说明"),
        )
        settled = [row for row in result["结果"] if row["状态"] == SETTLED and row.get("结清单")]
        if not settled:
            return None, [], result["message"]
        return settled[0]["结清单"], [], (
            f"实收结清联 {settled[0]['结清单号']} 已生成，关联称重联 {settled[0]['关联称重联']}"
        )

    def run_action(self, entry_id: int, action: str):
        with store.edit(self.MODULE, weighing.WEIGH_MODULE):
            if action != "撤回结清":
                return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            settlement = store.find(self.MODULE, entry_id)
            if settlement is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if settlement.get("status") == "已撤回":
                return settlement, "实收结清联已撤回，无需重复操作"
            slip_ids = weighing.settlement_slip_ids(settlement)
            for slip in store.rows(weighing.WEIGH_MODULE):
                if int(slip.get("id", 0)) in slip_ids and slip.get("status") == SETTLED:
                    slip["status"] = weighing.CONFIRMED
                    slip["pending"] = False
                    slip["结清单号"] = ""
                    slip["结清时间"] = ""
                    slip.pop("实收重量公斤", None)
                    stamp(slip)
            settlement["status"] = "已撤回"
            settlement["pending"] = True
            settlement["abnormal"] = True
            settlement["撤回时间"] = now()
            stamp(settlement)
            return settlement, f"结清单 {settlement.get('结清单号')} 已撤回，称重联恢复为已确认"

    # ---- 收获安排读取 ----------------------------------------------
    def harvest_view(self, harvest_id: int) -> dict[str, Any]:
        harvest = store.find("harvest", harvest_id)
        if harvest is None:
            raise DomainError(f"收获安排 {harvest_id} 不存在或已归档")
        return weighing.harvest_settlement(harvest)

    def harvest_completion(self, harvest_id: int) -> dict[str, Any]:
        """Whether the harvest row may be closed: all fields need settled evidence."""
        harvest = store.find("harvest", harvest_id)
        if harvest is None:
            raise DomainError(f"收获安排 {harvest_id} 不存在或已归档")
        view = weighing.harvest_settlement(harvest)
        ledger = view["账本"]
        return {
            "ok": True,
            "harvest_id": harvest_id,
            "车辆编号": text(harvest.get("运输车辆")),
            "趟次": text(harvest.get("运输趟次")) or None,
            "可全部收完": ledger["可全部收完"],
            "缺失凭据": ledger["缺失凭据"],
            "已结清田块": ledger["已结清田块"],
            "待办田块": ledger["待办田块"],
            "实收合计公斤": ledger["实收合计公斤"],
            "message": view["message"],
        }

    def original_slip(self, slip_id: int) -> dict[str, Any]:
        """Show the original slip together with any correction trail."""
        slip = store.find(weighing.WEIGH_MODULE, slip_id)
        if slip is None:
            raise DomainError(f"称重联 {slip_id} 不存在或已归档")
        corrections = [
            row for row in store.rows(weighing.CORRECTION_MODULE)
            if text(row.get("车辆编号")) == text(slip.get("车辆编号"))
            and text(row.get("趟次")) == text(slip.get("趟次"))
            and text(row.get("联号")) == text(slip.get("联号"))
            and text(row.get("田块编号")) == text(slip.get("田块编号"))
        ]
        return {
            "ok": True,
            "称重联": {
                "id": slip.get("id"),
                "联号": slip.get("联号"),
                "趟次": slip.get("趟次"),
                "田块编号": slip.get("田块编号"),
                "原始重量公斤": weighing.original_weight(slip),
                "当前重量公斤": weighing.effective_weight(slip),
                "实收重量公斤": weight(slip.get("实收重量公斤")),
                "状态": slip.get("status"),
                "提交回执": slip.get("提交回执") or "（回执丢失，待补登）",
                "结清单号": slip.get("结清单号") or "",
            },
            "更正联": [
                {
                    "登记编号": row.get("登记编号"),
                    "原重量公斤": weight(row.get("原重量公斤")),
                    "更正后重量公斤": weight(row.get("更正后重量公斤")),
                    "状态": row.get("status"),
                }
                for row in sorted(corrections, key=lambda row: int(row.get("id", 0)))
            ],
        }
