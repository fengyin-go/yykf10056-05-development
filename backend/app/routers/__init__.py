"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import business, resource

# 固定路径的跨模块路由必须先注册：资源路由的 /api/{module}/{entry_id}
# 会把 /api/business/change-hold-plan 这类两段路径当成记录详情截走。
ROUTERS = [business, resource]
