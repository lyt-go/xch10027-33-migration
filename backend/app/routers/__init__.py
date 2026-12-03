"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import resource, analysis, stats, audit

# audit 的 /api/audit/* 固定路径必须先于 resource 的 /api/{module} 注册。
ROUTERS = [audit, resource, analysis, stats]