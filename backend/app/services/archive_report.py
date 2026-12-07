"""保护档案领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

P6 补植来源核销场景下，带「苗批编号」的档案在「提交审核」时必须先通过
苗批核销单核对实际栽植数量；闸门逻辑落在移栽核销领域服务中，路由层不做
业务判断。
"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.store import store


class ArchiveReportService(BaseModuleService):
    MODULE = "archive_report"
    ENTITY = "档案记录"
    OPERATION_TERM = "提交审核"
    ACTION_HOLD = None
    LIST_FIELDS = ["档案编号", "古树编号", "档案类型", "档案摘要", "编制人", "编制日期", "审核人", "备注说明"]
    REQUIRED_FIELDS = ["档案编号", "古树编号", "档案类型"]
    STATUS_ORDER = ["编制中", "已提交", "已审核", "已归档"]
    ACTION_RULES = {"提交审核": "已提交", "审核通过": "已审核", "归档档案": "已归档"}
    NEGATIVE_ACTIONS = []

    def _run_action(self, entry_id: int, action: str):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        # 补植来源档案：提交审核前必须用苗批核销单核对实际栽植数量
        if action == "提交审核" and entry.get("苗批编号"):
            from app.services.writeoff import writeoff_service

            allowed, message = writeoff_service.check_archive_submittable(entry)
            if not allowed:
                return None, message

        return super()._run_action(entry_id, action)
