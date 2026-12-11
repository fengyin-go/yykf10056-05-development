"""收获安排领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.store import now, stamp, store


class HarvestService(BaseModuleService):
    MODULE = "harvest"
    ENTITY = "收获安排"
    OPERATION_TERM = "确认收获"
    ACTION_HOLD = None
    LIST_FIELDS = ["收获日期", "预计产量", "收割方式", "运输车辆", "运输趟次", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["收获日期", "预计产量", "收割方式"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认收获": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def run_action(self, entry_id: int, action: str):
        """完成收获 needs every field of the truck trip to have a settlement."""
        if action not in ("确认收获", "完成收获", "收尾完成"):
            return super().run_action(entry_id, action)
        from app.services import weighing

        def attempt():
            harvest = store.find(self.MODULE, entry_id)
            if harvest is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            truck = weighing.text(harvest.get("运输车辆"))
            if not truck:
                return None, "收获安排缺少运输车辆，无法核对实收结清联"
            ledger = weighing.build_ledger(truck, weighing.text(harvest.get("运输趟次")) or None)
            if not ledger["可全部收完"]:
                missing = "；".join(
                    f"{item['田块编号']}（{item['状态']}）：{item['原因']}"
                    for item in ledger["缺失凭据"]
                )
                return None, (
                    f"缺少有效结清凭据，不能标作已全部收完：{missing}"
                    if missing
                    else ledger["汇总说明"]
                )
            harvest["status"] = "已确认"
            harvest["pending"] = False
            harvest["abnormal"] = False
            harvest["实收合计公斤"] = ledger["实收合计公斤"]
            harvest["结清田块"] = ",".join(
                f"{group['趟次'] or '—'}趟/{group['田块编号']}={group['实收重量公斤']}公斤"
                for group in ledger["田块"]
            )
            harvest["收尾时间"] = now()
            stamp(harvest)
            return harvest, "收获安排已凭实收结清联完成收尾"

        with store.edit(self.MODULE):
            return attempt()

    def to_storage_entry(self, harvest_id: int) -> dict:
        """收割完成 → 仓储入库建议：生成入库建议信息。"""
        harvest = store.find(self.MODULE, harvest_id)
        if not harvest:
            return {"ok": False, "error": f"收获安排 {harvest_id} 不存在"}
        storages = store.rows("storage")
        running = [s for s in storages if s.get("status") == "待确认"]
        return {
            "ok": True,
            "harvest_date": harvest.get("收获日期"),
            "expected_yield": harvest.get("预计产量"),
            "method": harvest.get("收割方式"),
            "storage_pending": len(running),
            "suggest_entry": {
                "入库日期": harvest.get("收获日期"),
                "入库重量": harvest.get("预计产量"),
                "品质等级": "待检测",
            },
        }
