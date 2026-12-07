"""业务路由汇总：跨模块路由必须优先注册，避免被动态/{module}路由抢先匹配。"""
from __future__ import annotations

from app.routers import cross_module, resource, transplant_writeoff

ROUTERS = [cross_module, transplant_writeoff, resource]
