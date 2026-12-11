"""跨模块业务链路 API：串联多个农事领域服务。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services import SERVICES
from app.services.base import DomainError

router = APIRouter(prefix="/api/business", tags=["跨模块业务"])


@router.get("/field-soil/{field_id}")
def field_to_soil(field_id: int):
    """地块登记 → 土壤检测匹配"""
    svc = SERVICES.get("field")
    if not svc:
        raise HTTPException(500, "field 服务未就绪")
    result = svc.match_soil_data(field_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "匹配失败"))
    return result


@router.get("/field-water/{field_id}")
def field_water_sources(field_id: int):
    """地块 → 灌溉水源匹配"""
    svc = SERVICES.get("field")
    if not svc:
        raise HTTPException(500, "field 服务未就绪")
    result = svc.match_water_sources(field_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "匹配失败"))
    return result


@router.get("/seed-seaplan/{seed_id}")
def seed_to_seasonplan(seed_id: int):
    """种子选型 → 种植计划关联"""
    svc = SERVICES.get("seed")
    if not svc:
        raise HTTPException(500, "seed 服务未就绪")
    result = svc.relate_seasonplan(seed_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "关联失败"))
    return result


@router.get("/fertilize-quality/{fertilize_id}")
def fertilize_to_quality(fertilize_id: int):
    """施肥执行 → 质检建议"""
    svc = SERVICES.get("fertilize")
    if not svc:
        raise HTTPException(500, "fertilize 服务未就绪")
    result = svc.suggest_quality_check(fertilize_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "生成失败"))
    return result


@router.get("/pesticide-quality/{pesticide_id}")
def pesticide_to_quality(pesticide_id: int):
    """农药喷洒 → 药残检测建议"""
    svc = SERVICES.get("pesticide")
    if not svc:
        raise HTTPException(500, "pesticide 服务未就绪")
    result = svc.suggest_residue_check(pesticide_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "生成失败"))
    return result


@router.get("/harvest-storage/{harvest_id}")
def harvest_to_storage(harvest_id: int):
    """收割完成 → 仓储入库建议"""
    svc = SERVICES.get("harvest")
    if not svc:
        raise HTTPException(500, "harvest 服务未就绪")
    result = svc.to_storage_entry(harvest_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "生成失败"))
    return result


@router.get("/drying-quality/{batch_id}")
def drying_to_quality(batch_id: int):
    """烘干完成 → 水分质检建议"""
    svc = SERVICES.get("drying")
    if not svc:
        raise HTTPException(500, "drying 服务未就绪")
    result = svc.suggest_moisture_check(batch_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "生成失败"))
    return result


@router.get("/task-machine/{task_id}")
def task_to_machine(task_id: int):
    """任务调度 → 农机调配"""
    svc = SERVICES.get("task")
    if not svc:
        raise HTTPException(500, "task 服务未就绪")
    result = svc.match_machine(task_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "匹配失败"))
    return result


@router.get("/change-hold-plan")
def change_hold_plan():
    """变更签收 → 种植计划 action_hold 阻塞检查"""
    svc = SERVICES.get("change")
    if not svc:
        raise HTTPException(500, "change 服务未就绪")
    return svc.check_hold_plan()


@router.get("/progress-dashboard")
def progress_dashboard():
    """进度看板 → 汇总所有模块状态"""
    svc = SERVICES.get("progress")
    if not svc:
        raise HTTPException(500, "progress 服务未就绪")
    return svc.aggregate_all_modules()


@router.get("/handover-freeze")
def handover_freeze():
    """农事交接 → 冻结未完成项"""
    svc = SERVICES.get("handover")
    if not svc:
        raise HTTPException(500, "handover 服务未就绪")
    return svc.freeze_incomplete()

@router.get("/weigh-ledger")
def weigh_ledger(truck: str = Query(...), trip: str | None = Query(default=None)):
    """称重联 → 同车分田账本：逐田给出可结清或等待的凭据。"""
    from app.services import weighing

    return weighing.build_ledger(truck, trip)


@router.post("/weigh-settle")
def weigh_settle(payload: dict):
    """称重联批量结清：产量员按车提交各田实称重量，生成实收结清联。"""
    svc = SERVICES.get("weighslip")
    if not svc:
        raise HTTPException(500, "weighslip 服务未就绪")
    try:
        result = svc.settle_batch(
            payload.get("车辆编号", ""),
            payload.get("趟次"),
            payload.get("田块"),
            payload.get("操作人"),
            payload.get("备注说明"),
        )
    except DomainError as error:
        return {"ok": False, "message": str(error), "detail": error.entry, "结果": []}
    return result


@router.get("/harvest-settlement/{harvest_id}")
def harvest_settlement(harvest_id: int):
    """收获安排 → 实收结清联：确认哪块田可以结束并列出消费的称重联。"""
    svc = SERVICES.get("settlement")
    if not svc:
        raise HTTPException(500, "settlement 服务未就绪")
    try:
        return svc.harvest_view(harvest_id)
    except DomainError as error:
        raise HTTPException(404, str(error))


@router.get("/harvest-completion/{harvest_id}")
def harvest_completion(harvest_id: int):
    """收获安排 → 收尾核验：缺少有效结清凭据时整车不能标作已全部收完。"""
    svc = SERVICES.get("settlement")
    if not svc:
        raise HTTPException(500, "settlement 服务未就绪")
    try:
        return svc.harvest_completion(harvest_id)
    except DomainError as error:
        raise HTTPException(404, str(error))


@router.get("/weigh-slip/{slip_id}")
def weigh_slip_detail(slip_id: int):
    """称重联 → 原联与更正联前后值：重投后实收不变，更正值单独可见。"""
    svc = SERVICES.get("settlement")
    if not svc:
        raise HTTPException(500, "settlement 服务未就绪")
    try:
        return svc.original_slip(slip_id)
    except DomainError as error:
        raise HTTPException(404, str(error))
