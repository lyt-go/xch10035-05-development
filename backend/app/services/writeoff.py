"""苗批分批移栽核销领域服务。

业务背景
--------
繁殖培育的苗批按母树建立成活台账；多个工地可凭现场领取资格分批选领，
每次出圃以「移栽回单」登记苗批、栽植地与实际领走数量，苗圃按苗批汇总成
「苗批核销单」供保护档案提交审核时核对实际栽植数量，档案通过后再由苗圃
确认哪些株数已作保护补植。

关键不变量
----------
1. 首次上报盘点（原盘点）与晚到的成活更正都只追加、不覆盖；已生效回单永久
   保留当时取得的领苗额度快照，旧档案复核仍能核对原出圃范围。
2. 只有「已生效」的移栽回单计入已出圃/核销数量；申领、资格、余量申请都不
   占用库存。
3. 任何回单确认都在同一事务内校验「回单实领合计 + 本次数量 <= 复点成活」
   与「工地额度剩余」，未出圃量不可能被两个工地重复核销。
4. 复点更正只调整当前可办量与待办额度协调，不修改已生效回单。
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator

from app.store import store


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _as_int(value: Any, field: str = "数量") -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field}必须是正整数")
    if isinstance(value, int):
        return value
    text = str(value if value is not None else "").strip()
    if not text:
        raise ValueError(f"缺少{field}")
    try:
        return int(float(text)) if "." in text else int(text)
    except ValueError as exc:
        raise ValueError(f"{field}必须是整数，收到：{value!r}") from exc


class WriteoffService:
    """苗批、盘点更正、工地申领、移栽回单、核销单与档案核对的统一台账。"""

    DOMAIN_KEY = "default"

    def __init__(self) -> None:
        self._lock = threading.RLock()

    # ------------------------------------------------------------------
    # 持久化：独立 JSON 文档表，与 modules 表共用同一个 sqlite 库文件
    # ------------------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(store.path), timeout=10, isolation_level=None)

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            db = self._connect()
            try:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS writeoff_domain ("
                    "key TEXT PRIMARY KEY, doc TEXT NOT NULL)"
                )
                db.execute("BEGIN IMMEDIATE")
                yield db
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
            finally:
                db.close()

    @staticmethod
    def _read_doc(db: sqlite3.Connection) -> dict[str, Any]:
        import json

        row = db.execute(
            "SELECT doc FROM writeoff_domain WHERE key=?", (WriteoffService.DOMAIN_KEY,)
        ).fetchone()
        if row is None:
            doc = WriteoffService._seed_doc()
            db.execute(
                "INSERT INTO writeoff_domain(key, doc) VALUES (?,?)",
                (WriteoffService.DOMAIN_KEY, json.dumps(doc, ensure_ascii=False)),
            )
            return doc
        return json.loads(row[0])

    @staticmethod
    def _write_doc(db: sqlite3.Connection, doc: dict[str, Any]) -> None:
        import json

        db.execute(
            "INSERT INTO writeoff_domain(key, doc) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET doc=excluded.doc",
            (WriteoffService.DOMAIN_KEY, json.dumps(doc, ensure_ascii=False)),
        )

    def ensure_seed(self) -> None:
        """确保 P6 台账已初始化，并把苗批/档案镜像同步到通用模块表。"""
        doc = self._doc()
        self.sync_external_rows(doc)

    def _doc(self) -> dict[str, Any]:
        with self._transaction() as db:
            return self._read_doc(db)

    def read_doc(self) -> dict[str, Any]:
        """只读加载台账；可在通用模块 store 事务内安全调用（不申请写锁）。"""
        import json

        db = sqlite3.connect(str(store.path), timeout=10)
        try:
            row = db.execute(
                "SELECT doc FROM writeoff_domain WHERE key=?", (WriteoffService.DOMAIN_KEY,)
            ).fetchone()
            if row is None:
                return WriteoffService._seed_doc()
            return json.loads(row[0])
        finally:
            db.close()

    def reset(self) -> dict[str, Any]:
        """重建 P6 演示场景（回到复点更正前的两份待办冲突状态）。"""
        with self._transaction() as db:
            doc = self._seed_doc()
            self._write_doc(db, doc)
        self.sync_external_rows(doc)
        return {"ok": True, "message": "P6 移栽核销场景已重置为复点更正前状态", "view": self.view()}

    # ------------------------------------------------------------------
    # 种子场景：苗批 P6 / 工地 A（原工地，先到）/ 工地 B（另一工地）
    # ------------------------------------------------------------------
    @staticmethod
    def _seed_doc() -> dict[str, Any]:
        return {
            "seq": {"event": 1, "claim": 2, "receipt": 0, "application": 0, "archive": 2},
            "batches": {
                "P6": {
                    "batch_no": "P6",
                    "batch_name": "P6 苗批·母树 TREE-0001 银杏",
                    "mother_tree_code": "TREE-0001",
                    "mother_tree_name": "银杏（约1200年）",
                    "propagation_no": "PROP-0001",
                    "nursery_location": "苗圃A区",
                    # 原盘点（首次上报成活）——永久保留
                    "original_survival": 18,
                    "reported_survival": 18,
                    # 当前可办成活量：种子停在「上报18、尚未复点更正」的冲突现场
                    "current_survival": 18,
                    "corrected": False,
                    "status": "待出圃前复点",
                    "remark": "苗批P6上报成活18株；工地A选领12株已进入装车准备但未装走，工地B已获资格等待余量",
                    "created_at": "2026-12-01 09:00",
                    "updated_at": "2026-12-07 14:00",
                }
            },
            "count_events": [
                {
                    "id": 1,
                    "event_no": "PD-P6-001",
                    "batch_no": "P6",
                    "kind": "初始上报盘点",
                    "before_survival": None,
                    "after_survival": 18,
                    "operator": "许繁殖",
                    "occurred_at": "2026-12-01 09:00",
                    "reason": "苗批P6首次盘点并上报成活18株",
                    "retained": True,
                }
            ],
            "claims": [
                {
                    "id": 1,
                    "claim_no": "WQ-2026-P6-A",
                    "batch_no": "P6",
                    "site_code": "SITE-DONGSHAN",
                    "site_name": "城东东山栽植工地（原工地）",
                    "planting_location": "东山保护补植区·TREE-0001银杏生境补植点",
                    "archive_no": "ARCH-P6-A",
                    "tree_code": "TREE-0001",
                    "arrival_seq": 1,
                    "qualified": True,
                    "qualification": "先到现场核对资格：首批到场并完成领取资格核验",
                    "qualified_at": "2026-12-06 08:30",
                    # 原选领请求 12 株（按原盘点 18 核定的领苗额度快照）
                    "requested_qty": 12,
                    "original_request_qty": 12,
                    "quota_qty": 12,
                    "quota_basis_count": 18,
                    "quota_snapshots": [
                        {
                            "qty": 12,
                            "basis_count": 18,
                            "at": "2026-12-06 09:00",
                            "reason": "工地A选领12株，按P6原盘点成活18株核定领苗额度",
                        }
                    ],
                    "original_quota_qty": 12,
                    "original_quota_basis": 18,
                    "loader_notified": True,
                    "loader_notified_at": "2026-12-07 14:05",
                    "loading_stage": "装车准备（已通知装卸工到场，尚未装走）",
                    "status": "装车准备·待复点冲突协调",
                    "received_qty": 0,
                    "remainder_applications": [],
                    "timeline": [
                        {"at": "2026-12-06 08:30", "action": "取得现场领取资格（先到）"},
                        {"at": "2026-12-06 09:00", "action": "选领12株并核定领苗额度（依据原盘点18株）"},
                        {"at": "2026-12-07 14:05", "action": "通知装卸工到场，12株请求进入装车准备"},
                    ],
                    "conflict": {
                        "type": "复点更正冲突",
                        "detail": "12株原请求已进入装车准备但未装走；出圃前复点拟更正为10株，两份待办之一",
                        "resolved": False,
                    },
                    "created_at": "2026-12-06 08:30",
                    "updated_at": "2026-12-07 14:05",
                },
                {
                    "id": 2,
                    "claim_no": "WQ-2026-P6-B",
                    "batch_no": "P6",
                    "site_code": "SITE-XISHAN",
                    "site_name": "城西西山栽植工地（另一工地）",
                    "planting_location": "西山保护补植区·TREE-0003侧柏补植点",
                    "archive_no": "ARCH-P6-B",
                    "tree_code": "TREE-0003",
                    "arrival_seq": 2,
                    "qualified": True,
                    "qualification": "已获现场领取资格：第二批到场，资格核验通过，排队等待余量",
                    "qualified_at": "2026-12-06 09:10",
                    # 按原盘点18、A选领12，B等待剩下的 6 株
                    "requested_qty": 6,
                    "original_request_qty": 6,
                    "quota_qty": None,
                    "quota_basis_count": 18,
                    "quota_snapshots": [],
                    "loader_notified": False,
                    "loader_notified_at": None,
                    "loading_stage": "等待剩下株数",
                    "status": "已获资格·等待余量（待办）",
                    "received_qty": 0,
                    "remainder_applications": [],
                    "timeline": [
                        {"at": "2026-12-06 09:10", "action": "取得现场领取资格（第二批）"},
                        {"at": "2026-12-06 09:20", "action": "知晓P6原盘点18株、A选领12株，等待剩余6株"},
                    ],
                    "conflict": {
                        "type": "复点更正冲突",
                        "detail": "同样已获现场领取资格，仍在等待原口径剩余6株；复点更正后余量口径变化，两份待办之一",
                        "resolved": False,
                    },
                    "created_at": "2026-12-06 09:10",
                    "updated_at": "2026-12-06 09:20",
                },
            ],
            "receipts": [],
            "archive_cases": [
                {
                    "archive_no": "ARCH-P6-A",
                    "archive_title": "东山栽植点保护补植档案（P6苗批·工地A）",
                    "tree_code": "TREE-0001",
                    "batch_no": "P6",
                    "claim_no": "WQ-2026-P6-A",
                    "site_name": "城东东山栽植工地（原工地）",
                    "planting_location": "东山保护补植区·TREE-0001银杏生境补植点",
                    "declared_qty": 12,
                    "declared_note": "档案按A原选领12株编制；复点更正后待按实际回单调整为现场确认数量",
                    "status": "编制中",
                    "verify_status": "待回单核对",
                    "verified_actual_qty": None,
                    "verify_message": "尚无生效移栽回单，无法核对实际栽植数量",
                    "submitted": False,
                    "approved": False,
                    "reviewer": "",
                    "replant_confirmed": False,
                    "replant_confirmed_qty": 0,
                    "next_step": "完成出圃前10株复点更正与冲突协调 → 现场确认实际装车量并开具移栽回单 → 用苗批核销单核对后提交审核",
                    "updated_at": "2026-12-07 14:20",
                },
                {
                    "archive_no": "ARCH-P6-B",
                    "archive_title": "西山栽植点保护补植档案（P6苗批·工地B）",
                    "tree_code": "TREE-0003",
                    "batch_no": "P6",
                    "claim_no": "WQ-2026-P6-B",
                    "site_name": "城西西山栽植工地（另一工地）",
                    "planting_location": "西山保护补植区·TREE-0003侧柏补植点",
                    "declared_qty": 6,
                    "declared_note": "档案按原盘点口径等待余量6株编制；余量需以A现场实领后的真实未出圃量为准",
                    "status": "编制中",
                    "verify_status": "待余量与回单",
                    "verified_actual_qty": None,
                    "verify_message": "B尚未取得回单；可先提交余量申请排队",
                    "submitted": False,
                    "approved": False,
                    "reviewer": "",
                    "replant_confirmed": False,
                    "replant_confirmed_qty": 0,
                    "next_step": "提交P6余量申请 → 待A现场实领后按真实未出圃量分批办理并开具回单 → 核销单核对 → 提交审核",
                    "updated_at": "2026-12-07 14:20",
                },
            ],
            "sheets": {},
        }

    # ------------------------------------------------------------------
    # 视图与台账查询
    # ------------------------------------------------------------------
    def view(self) -> dict[str, Any]:
        doc = self._doc()
        batches = [self.batch_summary(doc, no) for no in doc["batches"]]
        todos: list[dict[str, Any]] = []
        for claim in doc["claims"]:
            if claim["status"].startswith(("装车准备", "已获资格", "余量申请")) or (claim.get("conflict") or {}).get("type"):
                todos.append({
                    "claim_id": claim["id"],
                    "claim_no": claim["claim_no"],
                    "batch_no": claim["batch_no"],
                    "site_name": claim["site_name"],
                    "arrival_seq": claim["arrival_seq"],
                    "status": claim["status"],
                    "requested_qty": claim["requested_qty"],
                    "quota_qty": claim["quota_qty"],
                    "loader_notified": claim["loader_notified"],
                    "conflict": claim.get("conflict"),
                    "next_action": self._claim_next_action(claim, doc),
                })
        return {
            "title": "繁殖培育·苗批分批移栽核销视图",
            "rules": [
                "回单必须标明苗批、栽植地与实际领走数量；同一苗批剩余苗可继续分批办理。",
                "已生效回单保留当时取得的领苗额度与盘点依据；晚到成活更正不覆盖原盘点和已出圃回单。",
                "未出圃量=复点成活量-已生效回单实领量，两个工地不得重复核销。",
                "保护档案提交审核前以苗批核销单核对实际栽植数量；档案通过后苗圃确认保护补植株数。",
            ],
            "batches": batches,
            "todos": todos,
            "claims": [self.claim_view(c, doc) for c in doc["claims"]],
            "receipts": [dict(r) for r in doc["receipts"]],
            "archives": [dict(a) for a in doc["archive_cases"]],
        }

    def list_batches(self, mother_tree: str | None = None, keyword: str | None = None) -> list[dict[str, Any]]:
        doc = self._doc()
        result = []
        for no, batch in doc["batches"].items():
            if mother_tree and mother_tree.strip() and mother_tree.strip() not in str(batch.get("mother_tree_code", "")):
                continue
            if keyword:
                blob = f"{no}{batch.get('mother_tree_code','')}{batch.get('mother_tree_name','')}{batch.get('nursery_location','')}"
                if keyword.strip().casefold() not in blob.casefold():
                    continue
            result.append(self.batch_summary(doc, no))
        return result

    def get_batch(self, batch_no: str) -> dict[str, Any] | None:
        doc = self._doc()
        batch = doc["batches"].get(batch_no)
        if batch is None:
            return None
        return {
            "batch": dict(batch),
            "count_events": [e for e in doc["count_events"] if e["batch_no"] == batch_no],
            "claims": [self.claim_view(c, doc) for c in doc["claims"] if c["batch_no"] == batch_no],
            "receipts": [dict(r) for r in doc["receipts"] if r["batch_no"] == batch_no],
            "sheet": self.build_sheet(doc, batch_no),
            "archives": [dict(a) for a in doc["archive_cases"] if a["batch_no"] == batch_no],
        }

    def batch_summary(self, doc: dict[str, Any], batch_no: str) -> dict[str, Any]:
        batch = doc["batches"][batch_no]
        released = self._released_qty(doc, batch_no)
        unreleased = batch["current_survival"] - released
        quota_committed = sum(
            int(c.get("quota_qty") or 0)
            for c in doc["claims"]
            if c["batch_no"] == batch_no and c["status"] != "已作废"
        )
        conflicts = [
            c["claim_no"] for c in doc["claims"]
            if c["batch_no"] == batch_no and (c.get("conflict") or {}).get("type")
        ]
        abnormal = unreleased < 0
        return {
            **dict(batch),
            "released_qty": released,
            "unreleased_qty": unreleased,
            "quota_committed_qty": quota_committed,
            "receipt_count": sum(1 for r in doc["receipts"] if r["batch_no"] == batch_no and r["status"] == "已生效"),
            "conflict_claims": conflicts,
            "abnormal": abnormal,
        }

    def claim_view(self, claim: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
        receipts = [r for r in doc["receipts"] if r.get("claim_id") == claim["id"] and r["status"] == "已生效"]
        received = sum(int(r["actual_qty"]) for r in receipts)
        return {
            **dict(claim),
            "effective_receipts": [dict(r) for r in receipts],
            "received_qty": received,
            "remaining_quota": max(0, int(claim.get("quota_qty") or 0) - received) if claim.get("quota_qty") is not None else None,
            "next_action": self._claim_next_action(claim, doc),
        }

    @staticmethod
    def _claim_next_action(claim: dict[str, Any], doc: dict[str, Any]) -> str:
        status = claim["status"]
        if status.startswith("装车准备"):
            return "现场核对并确认实际装车量，开具移栽回单（实际数量以现场确认为准）"
        if status.startswith("已获资格"):
            return "提交余量申请，进入同一苗批剩余株数的分批办理队列"
        if status.startswith("余量申请已受理"):
            return "等待优先工地现场实领后按真实未出圃量分配并开具回单"
        if status.startswith("已回单"):
            return "凭回单参与保护档案核销核对与审核"
        return "按流程继续办理"

    # ------------------------------------------------------------------
    # 苗批登记与盘点更正
    # ------------------------------------------------------------------
    def create_batch(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        batch_no = str(values.get("batch_no") or "").strip()
        mother = str(values.get("mother_tree_code") or "").strip()
        if not batch_no:
            return None, "缺少苗批编号"
        if not mother:
            return None, "缺少母树编号（核销按母树与成活数量归集）"
        try:
            survival = _as_int(values.get("reported_survival", 0), "上报成活数量")
        except ValueError as exc:
            return None, str(exc)
        if survival < 0:
            return None, "上报成活数量不能为负"
        with self._transaction() as db:
            doc = self._read_doc(db)
            if batch_no in doc["batches"]:
                return None, f"苗批 {batch_no} 已存在"
            doc["seq"]["event"] += 1
            now = _now()
            batch = {
                "batch_no": batch_no,
                "batch_name": str(values.get("batch_name") or f"{batch_no} 苗批·母树 {mother}"),
                "mother_tree_code": mother,
                "mother_tree_name": str(values.get("mother_tree_name") or ""),
                "propagation_no": str(values.get("propagation_no") or ""),
                "nursery_location": str(values.get("nursery_location") or ""),
                "original_survival": survival,
                "reported_survival": survival,
                "current_survival": survival,
                "corrected": False,
                "status": "已上报成活",
                "remark": str(values.get("remark") or ""),
                "created_at": now,
                "updated_at": now,
            }
            doc["batches"][batch_no] = batch
            doc["count_events"].append({
                "id": doc["seq"]["event"],
                "event_no": f"PD-{batch_no}-001",
                "batch_no": batch_no,
                "kind": "初始上报盘点",
                "before_survival": None,
                "after_survival": survival,
                "operator": str(values.get("operator") or "苗圃"),
                "occurred_at": str(values.get("occurred_at") or now),
                "reason": "苗批登记并首次上报成活",
                "retained": True,
            })
            self._write_doc(db, doc)
        self.sync_external_rows(self._doc())
        return {"ok": True, "message": f"苗批 {batch_no} 已登记，原盘点成活 {survival} 株已留档", "batch": self.get_batch(batch_no)}, ""

    def recount(self, batch_no: str, payload: dict[str, Any]) -> dict[str, Any]:
        """出圃前/晚到的成活更正：追加更正事件，保留原盘点与全部回单，协调待办额度。"""
        try:
            new_survival = _as_int(payload.get("survival"), "更正后成活数量")
        except ValueError as exc:
            return {"ok": False, "message": str(exc)}
        if new_survival < 0:
            return {"ok": False, "message": "更正后成活数量不能为负"}
        operator = str(payload.get("operator") or "复点组")
        reason = str(payload.get("reason") or "出圃前复点更正")
        occurred_at = str(payload.get("occurred_at") or _now())

        with self._transaction() as db:
            doc = self._read_doc(db)
            batch = doc["batches"].get(batch_no)
            if batch is None:
                return {"ok": False, "message": f"苗批 {batch_no} 不存在"}
            before = int(batch["current_survival"])
            if new_survival == before and batch.get("corrected"):
                return {
                    "ok": True,
                    "message": f"苗批 {batch_no} 当前复点成活已是 {new_survival} 株，无需重复更正；原盘点与回单保持不变",
                    "batch": self.batch_summary(doc, batch_no),
                    "reconciliation": self._reconcile_claims(doc, batch_no),
                    "changed": False,
                }

            doc["seq"]["event"] += 1
            preserved_receipts = [
                r["receipt_no"] for r in doc["receipts"]
                if r["batch_no"] == batch_no and r["status"] == "已生效"
            ]
            event = {
                "id": doc["seq"]["event"],
                "event_no": f"PD-{batch_no}-{doc['seq']['event']:03d}",
                "batch_no": batch_no,
                "kind": "出圃前复点更正" if not batch.get("corrected") else "晚到成活更正",
                "before_survival": before,
                "after_survival": new_survival,
                "operator": operator,
                "occurred_at": occurred_at,
                "reason": reason,
                "retained": True,
                "preserved_receipts": preserved_receipts,
                "preserves": "原盘点事件与更正前已生效回单不覆盖、不删除",
            }
            doc["count_events"].append(event)
            batch["current_survival"] = new_survival
            batch["corrected"] = True
            batch["status"] = "复点已更正·分批核销办理中"
            batch["updated_at"] = occurred_at

            reconciliation = self._reconcile_claims(doc, batch_no, event=event)

            released = self._released_qty(doc, batch_no)
            if released > new_survival:
                batch["status"] = "复点更正低于已出圃·异常待核"
                reconciliation.append({
                    "claim_no": None,
                    "result": "异常",
                    "detail": f"已生效回单实领 {released} 株超过更正后成活 {new_survival} 株；回单与原额度快照保留，暂停新开回单待人工核验",
                })
            self._write_doc(db, doc)

        self.sync_external_rows(self._doc())
        return {
            "ok": True,
            "message": (
                f"苗批 {batch_no} 成活由 {before} 株更正为 {new_survival} 株；"
                f"原盘点 {batch['original_survival']} 株与 {released} 株已出圃回单均保留，两份待办已按先到顺序协调"
            ),
            "event": event,
            "batch": self.batch_summary(self._doc(), batch_no),
            "reconciliation": reconciliation,
            "changed": True,
        }

    def _reconcile_claims(self, doc: dict[str, Any], batch_no: str, event: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """复点后按到场先后协调未执行完的申领待办；只改额度协调，不动已生效回单。"""
        new_survival = int(doc["batches"][batch_no]["current_survival"])
        released = self._released_qty(doc, batch_no)
        active = [
            c for c in doc["claims"]
            if c["batch_no"] == batch_no and self._claim_is_open(c)
        ]
        active.sort(key=lambda c: (int(c.get("arrival_seq") or 999), c["id"]))
        remaining = max(0, new_survival - released)
        result: list[dict[str, Any]] = []
        for claim in active:
            requested = int(claim.get("requested_qty") or 0)
            if claim["arrival_seq"] == min((int(c.get("arrival_seq") or 999) for c in active), default=999):
                # 最先到的工地：保留先到现场核对资格，额度按更正后可办量与原请求取小
                old_quota = claim.get("quota_qty")
                new_quota = min(requested if requested > 0 else remaining, remaining)
                claim.setdefault("original_quota_qty", claim.get("original_quota_qty") or old_quota)
                claim.setdefault("original_quota_basis", claim.get("original_quota_basis") or new_survival)
                claim["quota_qty"] = new_quota
                claim["quota_basis_count"] = new_survival
                claim.setdefault("quota_snapshots", []).append({
                    "qty": new_quota,
                    "basis_count": new_survival,
                    "at": (event or {}).get("occurred_at", _now()),
                    "reason": f"复点更正为{new_survival}株后协调：保留先到现场核对资格，领苗额度由{old_quota}更正为{new_quota}（原请求{requested}株留档）",
                })
                claim["status"] = "装车准备·额度已按复点更正（待现场确认装车）" if claim.get("loader_notified") else "资格有效·额度已按复点更正"
                if claim.get("conflict"):
                    claim["conflict"]["resolved"] = True
                    claim["conflict"]["resolution"] = (
                        f"先到资格保留；原请求{requested}株（原额度{claim.get('original_quota_qty') or old_quota}，依据原盘点{claim.get('original_quota_basis') or 18}）"
                        f"按复点结果核定为{new_quota}株，实际装车量仍由现场确认"
                    )
                claim["updated_at"] = (event or {}).get("occurred_at", _now())
                result.append({
                    "claim_no": claim["claim_no"],
                    "site_name": claim["site_name"],
                    "result": "保留先到现场核对资格",
                    "original_request_qty": requested,
                    "original_quota": claim.get("original_quota_qty"),
                    "new_quota": new_quota,
                    "detail": f"更正后可办 {new_survival} 株，A 按先到顺序取得 {new_quota} 株核对/装车额度；原12株请求与原额度快照保留",
                })
                remaining = max(0, remaining - new_quota)
            else:
                # 后续工地：资格保留，可提交余量申请；当前计划余量为协调后剩余
                planned = remaining
                claim["planned_residual_qty"] = planned
                if not claim.get("remainder_applications"):
                    claim["status"] = "已获资格·等待余量（可提交余量申请）"
                if claim.get("conflict"):
                    claim["conflict"]["resolution"] = (
                        f"现场领取资格保留；复点与优先工地协调后当前计划余量 {planned} 株，"
                        "可提交余量申请，仅能按优先工地现场实领后的真实未出圃量办理"
                    )
                claim["updated_at"] = (event or {}).get("occurred_at", _now())
                result.append({
                    "claim_no": claim["claim_no"],
                    "site_name": claim["site_name"],
                    "result": "资格保留·可提交余量申请",
                    "planned_residual_qty": planned,
                    "detail": f"同一苗批继续办理；B 的余量申请进入排队，不预占、不重复核销未出圃量",
                })
        return result

    @staticmethod
    def _claim_is_open(claim: dict[str, Any]) -> bool:
        if claim["status"].startswith("已回单") or claim["status"] == "已作废":
            return False
        if claim.get("received_qty", 0) and int(claim.get("quota_qty") or 0) and claim["received_qty"] >= int(claim["quota_qty"]):
            return False
        return True

    # ------------------------------------------------------------------
    # 工地资格、选领、通知装卸工、余量申请
    # ------------------------------------------------------------------
    def create_claim(self, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        batch_no = str(payload.get("batch_no") or "").strip()
        site_name = str(payload.get("site_name") or "").strip()
        if not batch_no:
            return None, "缺少苗批编号"
        if not site_name:
            return None, "缺少工地/栽植地名称"
        try:
            requested = _as_int(payload["requested_qty"], "选领数量") if payload.get("requested_qty") not in (None, "") else 0
        except ValueError as exc:
            return None, str(exc)
        with self._transaction() as db:
            doc = self._read_doc(db)
            if batch_no not in doc["batches"]:
                return None, f"苗批 {batch_no} 不存在"
            doc["seq"]["claim"] += 1
            cid = doc["seq"]["claim"]
            arrival = payload.get("arrival_seq")
            arrival_seq = int(arrival) if arrival not in (None, "") else max(
                (int(c.get("arrival_seq") or 0) for c in doc["claims"] if c["batch_no"] == batch_no), default=0
            ) + 1
            now = _now()
            qualified = bool(payload.get("qualified", True))
            claim = {
                "id": cid,
                "claim_no": str(payload.get("claim_no") or f"WQ-{batch_no}-{cid:03d}"),
                "batch_no": batch_no,
                "site_code": str(payload.get("site_code") or f"SITE-{cid:03d}"),
                "site_name": site_name,
                "planting_location": str(payload.get("planting_location") or site_name),
                "archive_no": str(payload.get("archive_no") or ""),
                "tree_code": str(payload.get("tree_code") or ""),
                "contact": str(payload.get("contact") or ""),
                "arrival_seq": arrival_seq,
                "qualified": qualified,
                "qualification": str(payload.get("qualification") or ("已获现场领取资格" if qualified else "待现场资格核验")),
                "qualified_at": now if qualified else None,
                "requested_qty": requested,
                "original_request_qty": requested,
                "quota_qty": requested or None,
                "quota_basis_count": doc["batches"][batch_no]["current_survival"] if requested else None,
                "quota_snapshots": [{
                    "qty": requested,
                    "basis_count": doc["batches"][batch_no]["current_survival"],
                    "at": now,
                    "reason": "选领登记并核定领苗额度",
                }] if requested else [],
                "loader_notified": False,
                "loader_notified_at": None,
                "loading_stage": "待选领/待安排装车",
                "status": "已获资格·待选领" if qualified else "待资格核验",
                "received_qty": 0,
                "remainder_applications": [],
                "timeline": [{"at": now, "action": f"登记工地 {site_name}，到场顺序 {arrival_seq}"}],
                "conflict": None,
                "created_at": now,
                "updated_at": now,
            }
            doc["claims"].append(claim)
            self._write_doc(db, doc)
        created_view = self.claim_view(self._find_claim(None, claim_id=cid) or {}, self._doc())
        self.sync_external_rows(self._doc())
        return {"ok": True, "message": f"工地 {site_name} 的 P6 苗批领苗申请已登记", "claim": created_view}, ""

    def _find_claim(self, doc: dict[str, Any] | None, claim_id: int | None = None, claim_no: str | None = None) -> dict[str, Any] | None:
        doc = doc or self._doc()
        for claim in doc["claims"]:
            if claim_id is not None and claim["id"] == claim_id:
                return claim
            if claim_no is not None and claim["claim_no"] == claim_no:
                return claim
        return None

    def _mutate_claim(self, claim_id: int, fn, success_message: str) -> dict[str, Any]:
        with self._transaction() as db:
            doc = self._read_doc(db)
            claim = self._find_claim(doc, claim_id=claim_id)
            if claim is None:
                return {"ok": False, "message": f"领苗待办 {claim_id} 不存在"}
            try:
                result = fn(doc, claim)
            except ValueError as exc:
                return {"ok": False, "message": str(exc)}
            if result is not None and result.get("ok") is False:
                return result
            claim["updated_at"] = _now()
            self._write_doc(db, doc)
            view = self.claim_view(claim, doc)
        self.sync_external_rows(self._doc())
        return {"ok": True, "message": success_message.format(claim=claim["claim_no"], site=claim["site_name"]), "claim": view}

    def qualify_claim(self, claim_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}

        def mutate(doc: dict[str, Any], claim: dict[str, Any]) -> None:
            claim["qualified"] = True
            claim["qualified_at"] = str(payload.get("at") or _now())
            claim["qualification"] = str(payload.get("qualification") or "已获现场领取资格（先到现场核对有效）")
            claim["status"] = "已获资格·待选领" if not claim.get("requested_qty") else claim["status"]
            claim.setdefault("timeline", []).append({"at": claim["qualified_at"], "action": "现场领取资格核验通过"})

        return self._mutate_claim(claim_id, mutate, "{site}（{claim}）已取得现场领取资格")

    def select_qty(self, claim_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            qty = _as_int(payload.get("qty", payload.get("requested_qty")), "选领数量")
        except ValueError as exc:
            return {"ok": False, "message": str(exc)}
        if qty <= 0:
            return {"ok": False, "message": "选领数量必须大于 0"}

        def mutate(doc: dict[str, Any], claim: dict[str, Any]) -> None:
            batch = doc["batches"][claim["batch_no"]]
            claim["requested_qty"] = qty
            claim["original_request_qty"] = claim.get("original_request_qty") or qty
            if claim.get("quota_qty") is None:
                claim["quota_qty"] = qty
                claim["quota_basis_count"] = batch["current_survival"]
            claim.setdefault("quota_snapshots", []).append({
                "qty": claim["quota_qty"],
                "basis_count": batch["current_survival"],
                "at": _now(),
                "reason": f"工地选领 {qty} 株，核定领苗额度（依据当前成活盘点 {batch['current_survival']} 株）",
            })
            claim["status"] = "已获资格·选领已登记"
            claim.setdefault("timeline", []).append({"at": _now(), "action": f"选领 {qty} 株"})

        return self._mutate_claim(claim_id, mutate, "{site}（{claim}）选领数量已登记")

    def notify_loaders(self, claim_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}

        def mutate(doc: dict[str, Any], claim: dict[str, Any]) -> None:
            if not claim.get("qualified"):
                raise ValueError("该工地尚未取得现场领取资格，不能通知装卸工进场")
            claim["loader_notified"] = True
            claim["loader_notified_at"] = str(payload.get("at") or _now())
            claim["loading_stage"] = "装车准备（装卸工已通知到场，尚未装走）"
            if claim["status"].startswith("已获资格") or claim["status"].startswith("已获资格·选领"):
                claim["status"] = "装车准备·待现场确认装车"
            claim.setdefault("timeline", []).append({
                "at": claim["loader_notified_at"],
                "action": str(payload.get("note") or "通知装卸工到场，请求进入装车准备"),
            })

        return self._mutate_claim(claim_id, mutate, "已通知装卸工为 {site}（{claim}）到场，请求进入装车准备")

    def submit_remainder(self, claim_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """另一已获资格工地提交余量申请：只受理排队，不占用未出圃量。"""
        payload = payload or {}

        def mutate(doc: dict[str, Any], claim: dict[str, Any]) -> dict[str, Any] | None:
            if not claim.get("qualified"):
                return {"ok": False, "message": "尚未取得现场领取资格的工地不能提交余量申请"}
            batch = doc["batches"][claim["batch_no"]]
            released = self._released_qty(doc, claim["batch_no"])
            unreleased = max(0, int(batch["current_survival"]) - released)
            try:
                qty = _as_int(payload["qty"], "余量申请数量") if payload.get("qty") not in (None, "") else unreleased
            except ValueError as exc:
                return {"ok": False, "message": str(exc)}
            if qty <= 0:
                return {"ok": False, "message": "当前没有可申请的余量（复点成活已被优先额度/回单覆盖）；请填写期望申请数量作为排队意向"}
            app_no = f"YL-{claim['claim_no']}-{len(claim.get('remainder_applications', [])) + 1:02d}"
            application = {
                "application_no": app_no,
                "qty": qty,
                "basis_unreleased_qty": unreleased,
                "status": "已受理·排队待余量",
                "submitted_at": str(payload.get("at") or _now()),
                "note": str(payload.get("note") or "同一苗批余量申请；待优先工地现场实领后按真实未出圃量分批办理"),
            }
            claim.setdefault("remainder_applications", []).append(application)
            claim["status"] = "余量申请已受理·排队分配"
            claim["loading_stage"] = "余量申请排队中"
            claim.setdefault("timeline", []).append({
                "at": application["submitted_at"],
                "action": f"提交余量申请 {qty} 株（受理时真实未出圃 {unreleased} 株）",
            })
            claim["_last_application"] = application
            return None

        result = self._mutate_claim(claim_id, mutate, "余量申请已受理：{site}（{claim}）进入同一苗批分批办理队列")
        if result.get("ok"):
            doc = self._doc()
            claim = self._find_claim(doc, claim_id=claim_id)
            result["application"] = (claim.get("remainder_applications") or [])[-1]
            batch_summary = self.batch_summary(doc, claim["batch_no"])
            result["unreleased_qty"] = batch_summary["unreleased_qty"]
            result["message"] += f"；P6 当前真实未出圃量 {batch_summary['unreleased_qty']} 株，须待优先工地现场确认实际装车后按剩余量分配，不重复核销"
        return result

    # ------------------------------------------------------------------
    # 移栽回单（实际领走数量以现场确认为准）
    # ------------------------------------------------------------------
    def confirm_pickup(self, claim_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """现场确认装车/领走，开具已生效移栽回单并原子核销。"""
        try:
            actual = _as_int(payload.get("actual_qty", payload.get("qty")), "实际领走数量")
        except ValueError as exc:
            return {"ok": False, "message": str(exc)}
        if actual <= 0:
            return {"ok": False, "message": "实际领走数量必须大于 0（实际装车量由现场确认）"}
        confirmed_by = str(payload.get("confirmed_by") or "现场监装确认人")
        note = str(payload.get("note") or "实际装车量经现场核对确认")

        with self._transaction() as db:
            doc = self._read_doc(db)
            claim = self._find_claim(doc, claim_id=claim_id)
            if claim is None:
                return {"ok": False, "message": f"领苗待办 {claim_id} 不存在"}
            batch = doc["batches"].get(claim["batch_no"])
            if batch is None:
                return {"ok": False, "message": f"苗批 {claim['batch_no']} 不存在"}

            released = self._released_qty(doc, claim["batch_no"])
            unreleased = int(batch["current_survival"]) - released
            quota = claim.get("quota_qty")
            quota_remaining = None if quota is None else int(quota) - int(claim.get("received_qty") or 0)

            if quota_remaining is not None and actual > quota_remaining:
                return {
                    "ok": False,
                    "message": (
                        f"实际领走 {actual} 株超过 {claim['site_name']} 当时取得的领苗额度剩余 "
                        f"{quota_remaining} 株（额度 {quota}，盘点依据 {claim.get('quota_basis_count')}）；"
                        "请先办理额度更正或余量申请"
                    ),
                }
            if actual > unreleased:
                return {
                    "ok": False,
                    "message": (
                        f"未出圃量不足，禁止重复核销：{claim['batch_no']} 复点成活 {batch['current_survival']} 株，"
                        f"已生效回单核销 {released} 株，当前未出圃 {max(0, unreleased)} 株，本次申请 {actual} 株"
                    ),
                }
            if unreleased < 0:
                return {"ok": False, "message": "该苗批已出圃量超过复点成活量（晚到更正异常），暂停新开回单，请先人工核验"}

            doc["seq"]["receipt"] += 1
            rid = doc["seq"]["receipt"]
            receipt_no = str(payload.get("receipt_no") or f"YZ-{claim['batch_no']}-{rid:03d}")
            first_snapshot = (claim.get("quota_snapshots") or [None])[0]
            original_quota_qty = claim.get("original_quota_qty")
            if original_quota_qty is None:
                original_quota_qty = (first_snapshot or {}).get("qty") if first_snapshot else claim.get("original_request_qty")
            original_quota_basis = claim.get("original_quota_basis")
            if original_quota_basis is None:
                original_quota_basis = (first_snapshot or {}).get("basis_count") if first_snapshot else batch["original_survival"]
            # 回单必须固化「当时取得的领苗额度」，并附更正前原额度快照
            receipt = {
                "id": rid,
                "receipt_no": receipt_no,
                "batch_no": claim["batch_no"],
                "claim_id": claim["id"],
                "claim_no": claim["claim_no"],
                "site_code": claim.get("site_code", ""),
                "site_name": claim["site_name"],
                "planting_location": claim.get("planting_location", claim["site_name"]),
                "archive_no": claim.get("archive_no", ""),
                "tree_code": claim.get("tree_code", ""),
                "requested_qty": int(claim.get("requested_qty") or 0),
                "quota_qty_at_issue": quota,
                "quota_basis_count": batch["current_survival"],
                "original_quota_snapshot": {
                    "qty": original_quota_qty,
                    "basis_count": original_quota_basis,
                },
                "actual_qty": actual,
                "status": "已生效",
                "confirmed_by": confirmed_by,
                "occurred_at": str(payload.get("occurred_at") or _now()),
                "note": note,
                "created_at": _now(),
            }
            doc["receipts"].append(receipt)
            claim["received_qty"] = int(claim.get("received_qty") or 0) + actual
            claim["loading_stage"] = f"已装车出圃 {actual} 株（回单 {receipt_no}）"
            if quota is not None and claim["received_qty"] >= int(quota):
                claim["status"] = "已回单·领苗完成"
            else:
                claim["status"] = "已回单·分批领苗中"
            claim.setdefault("timeline", []).append({
                "at": receipt["occurred_at"],
                "action": f"现场确认实际领走 {actual} 株，开具回单 {receipt_no}（额度 {quota}）",
            })
            claim["updated_at"] = receipt["occurred_at"]

            # 联动档案核对状态：有了新回单，档案需重新用核销单核对
            for archive in doc["archive_cases"]:
                if archive.get("claim_no") == claim["claim_no"]:
                    archive["verify_status"] = "待核销核对"
                    archive["verify_message"] = f"回单 {receipt_no} 已生效（实领 {actual} 株），可生成核销单核对"
                    archive["updated_at"] = _now()
            sheet = self.build_sheet(doc, claim["batch_no"])
            self._write_doc(db, doc)

        self.sync_external_rows(self._doc())
        return {
            "ok": True,
            "message": (
                f"移栽回单 {receipt_no} 已生效：{claim['site_name']} 从苗批 {claim['batch_no']} "
                f"实际领走 {actual} 株（当时领苗额度 {quota}）；剩余未出圃 {sheet['unreleased_qty']} 株，可继续分批办理"
            ),
            "receipt": receipt,
            "sheet": sheet,
        }

    def register_receipt(self, payload: dict[str, Any]) -> dict[str, Any]:
        """不经过待办直接登记回单（按苗批+栽植地），自动匹配或补建工地申领。"""
        batch_no = str(payload.get("batch_no") or "").strip()
        site_name = str(payload.get("site_name") or "").strip()
        if not batch_no or not site_name:
            return {"ok": False, "message": "回单必须标明苗批与栽植地"}
        doc = self._doc()
        claim = next(
            (c for c in doc["claims"] if c["batch_no"] == batch_no and c["site_name"] == site_name),
            None,
        )
        if claim is None:
            created, err = self.create_claim({
                "batch_no": batch_no,
                "site_name": site_name,
                "planting_location": payload.get("planting_location"),
                "site_code": payload.get("site_code"),
                "archive_no": payload.get("archive_no"),
                "tree_code": payload.get("tree_code"),
                "requested_qty": payload.get("actual_qty"),
                "qualified": True,
            })
            if created is None:
                return {"ok": False, "message": err}
            claim_id = created["claim"]["id"]
        else:
            claim_id = claim["id"]
        return self.confirm_pickup(claim_id, payload)

    def void_receipt(self, receipt_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        with self._transaction() as db:
            doc = self._read_doc(db)
            receipt = next((r for r in doc["receipts"] if r["id"] == receipt_id), None)
            if receipt is None:
                return {"ok": False, "message": f"回单 {receipt_id} 不存在"}
            if receipt["status"] == "已作废":
                return {"ok": False, "message": "回单已作废，不能重复操作"}
            receipt["status"] = "已作废"
            receipt["void_reason"] = str(payload.get("reason") or "现场更正作废")
            receipt["voided_at"] = _now()
            claim = self._find_claim(doc, claim_id=receipt["claim_id"])
            if claim is not None:
                claim["received_qty"] = max(0, int(claim.get("received_qty") or 0) - int(receipt["actual_qty"]))
                claim["status"] = "装车准备·待现场确认装车" if claim.get("loader_notified") else claim["status"]
                claim.setdefault("timeline", []).append({"at": receipt["voided_at"], "action": f"回单 {receipt['receipt_no']} 作废，冲回 {receipt['actual_qty']} 株"})
            self._write_doc(db, doc)
        return {"ok": True, "message": f"回单 {receipt['receipt_no']} 已作废并冲回核销数量"}

    @staticmethod
    def _released_qty(doc: dict[str, Any], batch_no: str) -> int:
        return sum(
            int(r["actual_qty"])
            for r in doc["receipts"]
            if r["batch_no"] == batch_no and r["status"] == "已生效"
        )

    # ------------------------------------------------------------------
    # 苗批核销单
    # ------------------------------------------------------------------
    def build_sheet(self, doc: dict[str, Any], batch_no: str) -> dict[str, Any]:
        batch = doc["batches"].get(batch_no)
        if batch is None:
            return {}
        receipts = [r for r in doc["receipts"] if r["batch_no"] == batch_no and r["status"] == "已生效"]
        released = sum(int(r["actual_qty"]) for r in receipts)
        claims = [c for c in doc["claims"] if c["batch_no"] == batch_no]
        per_site = []
        for claim in claims:
            site_receipts = [r for r in receipts if r.get("claim_id") == claim["id"]]
            actual = sum(int(r["actual_qty"]) for r in site_receipts)
            archive = next((a for a in doc["archive_cases"] if a.get("claim_no") == claim["claim_no"]), None)
            per_site.append({
                "claim_no": claim["claim_no"],
                "site_code": claim.get("site_code", ""),
                "site_name": claim["site_name"],
                "planting_location": claim.get("planting_location", ""),
                "archive_no": claim.get("archive_no", ""),
                "tree_code": claim.get("tree_code", ""),
                "arrival_seq": claim.get("arrival_seq"),
                "qualified": claim.get("qualified", False),
                "requested_qty": int(claim.get("requested_qty") or 0),
                "quota_qty": claim.get("quota_qty"),
                "quota_basis_count": claim.get("quota_basis_count"),
                "original_quota_snapshot": {
                    "qty": claim.get("original_quota_qty") if claim.get("original_quota_qty") is not None else claim.get("quota_qty"),
                    "basis_count": claim.get("original_quota_basis") or (batch["original_survival"] if batch.get("corrected") else batch["current_survival"]),
                },
                "receipts": [
                    {
                        "receipt_no": r["receipt_no"],
                        "actual_qty": int(r["actual_qty"]),
                        "quota_qty_at_issue": r.get("quota_qty_at_issue"),
                        "quota_basis_count": r.get("quota_basis_count"),
                        "confirmed_by": r.get("confirmed_by"),
                        "occurred_at": r.get("occurred_at"),
                        "status": r["status"],
                    }
                    for r in site_receipts
                ],
                "actual_writeoff_qty": actual,
                "archive_verify_status": archive["verify_status"] if archive else "无关联档案",
            })
        double_check_ok = released <= int(batch["current_survival"]) and all(
            sum(int(r["actual_qty"]) for r in receipts if r.get("claim_id") == c["id"])
            <= (int(c["quota_qty"]) if c.get("quota_qty") is not None else 10**9)
            for c in claims
        )
        first_correction = next(
            (e for e in doc["count_events"] if e["batch_no"] == batch_no and "更正" in e.get("kind", "")),
            None,
        )
        preserved_nos = set((first_correction or {}).get("preserved_receipts", []))
        scope_receipts = [r for r in receipts if r["receipt_no"] in preserved_nos] if preserved_nos else list(receipts)
        return {
            "sheet_no": f"HX-{batch_no}",
            "batch_no": batch_no,
            "mother_tree_code": batch["mother_tree_code"],
            "mother_tree_name": batch.get("mother_tree_name", ""),
            "nursery_location": batch.get("nursery_location", ""),
            "original_survival": int(batch["original_survival"]),
            "reported_survival": int(batch["reported_survival"]),
            "latest_survival": int(batch["current_survival"]),
            "correction_delta": int(batch["current_survival"]) - int(batch["original_survival"]),
            "count_events": [e for e in doc["count_events"] if e["batch_no"] == batch_no],
            "total_released_qty": released,
            "unreleased_qty": int(batch["current_survival"]) - released,
            "per_site": per_site,
            "double_writeoff_check": "通过：各工地回单实领合计未超过复点成活，且未超出各自当时额度；未出圃量无重复核销"
            if double_check_ok else "异常：存在超量核销，请核查回单与额度",
            "double_writeoff_ok": double_check_ok,
            "original_release_scope": {
                "原盘点成活": int(batch["original_survival"]),
                "原请求范围": [
                    {"claim_no": c["claim_no"], "site_name": c["site_name"], "requested_qty": int(c.get("original_request_qty") or c.get("requested_qty") or 0)}
                    for c in claims
                ],
                "原已出圃回单": [
                    {"receipt_no": r["receipt_no"], "site_name": r["site_name"], "actual_qty": int(r["actual_qty"]), "occurred_at": r.get("occurred_at")}
                    for r in scope_receipts
                ],
                "更正事件保留回单号": sorted(preserved_nos),
                "note": "晚到更正保留原盘点与更正前已生效回单；旧档案复核可据此核对原出圃范围",
            },
            "generated_at": doc["sheets"].get(batch_no, {}).get("generated_at"),
        }

    def generate_sheet(self, batch_no: str) -> dict[str, Any]:
        with self._transaction() as db:
            doc = self._read_doc(db)
            if batch_no not in doc["batches"]:
                return {"ok": False, "message": f"苗批 {batch_no} 不存在"}
            sheet = self.build_sheet(doc, batch_no)
            sheet["generated_at"] = _now()
            doc["sheets"][batch_no] = {"generated_at": sheet["generated_at"]}
            self._write_doc(db, doc)
        return {"ok": True, "message": f"苗批核销单 HX-{batch_no} 已生成，可用于保护档案审核核对", "sheet": sheet}

    # ------------------------------------------------------------------
    # 保护档案：核销核对 → 提交审核 → 审核通过 → 苗圃确认保护补植
    # ------------------------------------------------------------------
    def list_archives(self) -> list[dict[str, Any]]:
        return [dict(a) for a in self._doc()["archive_cases"]]

    def get_archive(self, archive_no: str) -> dict[str, Any] | None:
        return next((dict(a) for a in self._doc()["archive_cases"] if a["archive_no"] == archive_no), None)

    def check_archive_submittable(self, archive_row: dict[str, Any]) -> tuple[bool, str]:
        """供 ArchiveReportService 通用「提交审核」动作调用的核销闸门（只读）。"""
        archive_no = str(archive_row.get("档案编号") or "").strip()
        batch_no = str(archive_row.get("苗批编号") or "").strip()
        doc = self.read_doc()
        case = next((a for a in doc["archive_cases"] if a["archive_no"] == archive_no), None)
        if case is None and not batch_no:
            return True, ""
        if case is None:
            # 仅有苗批编号的外部档案：按该批回单总量核对
            sheet = self.build_sheet(doc, batch_no)
            if sheet["total_released_qty"] <= 0:
                return False, f"档案 {archive_no} 关联苗批 {batch_no} 尚无生效移栽回单，不能用苗批核销单核对实际栽植数量"
            return True, ""
        result = self._verify_case(doc, case)
        if result["verify_status"] != "核对一致":
            return False, f"档案 {archive_no} 尚未通过苗批核销单核对：{result['verify_message']}"
        return True, ""

    def _verify_case(self, doc: dict[str, Any], archive: dict[str, Any]) -> dict[str, Any]:
        sheet = self.build_sheet(doc, archive["batch_no"])
        site = next((s for s in sheet["per_site"] if s["claim_no"] == archive["claim_no"]), None)
        actual = int(site["actual_writeoff_qty"]) if site else 0
        declared = archive.get("declared_qty")
        if actual <= 0:
            archive["verify_status"] = "缺少回单"
            archive["verified_actual_qty"] = 0
            archive["verify_message"] = "关联工地尚无已生效移栽回单，实际栽植数量未确认"
        elif declared is None:
            archive["verify_status"] = "核对一致"
            archive["verified_actual_qty"] = actual
            archive["verify_message"] = f"核销单实领/实栽 {actual} 株"
        elif int(declared) == actual:
            archive["verify_status"] = "核对一致"
            archive["verified_actual_qty"] = actual
            archive["verify_message"] = f"档案申报 {declared} 株与核销单回单实领 {actual} 株一致"
        else:
            archive["verify_status"] = "核对不符"
            archive["verified_actual_qty"] = actual
            archive["verify_message"] = f"档案申报栽植 {declared} 株与核销单实际领走 {actual} 株不一致，应以现场回单为准更正档案或补单"
        archive["updated_at"] = _now()
        return dict(archive)

    def verify_archive(self, archive_no: str) -> dict[str, Any]:
        with self._transaction() as db:
            doc = self._read_doc(db)
            archive = next((a for a in doc["archive_cases"] if a["archive_no"] == archive_no), None)
            if archive is None:
                return {"ok": False, "message": f"保护档案 {archive_no} 不存在于移栽核销台账"}
            result = self._verify_case(doc, archive)
            sheet = self.build_sheet(doc, archive["batch_no"])
            self._write_doc(db, doc)
        self.sync_external_rows(self._doc())
        ok = result["verify_status"] == "核对一致"
        return {
            "ok": ok,
            "message": result["verify_message"] if ok else f"核销核对未通过：{result['verify_message']}",
            "archive": result,
            "sheet": sheet,
        }

    def adjust_archive_declared(self, archive_no: str, qty: int) -> dict[str, Any]:
        """档案编制人按核销单实际数量更正申报栽植量（旧档案复核范围仍由回单与盘点快照保留）。"""
        with self._transaction() as db:
            doc = self._read_doc(db)
            archive = next((a for a in doc["archive_cases"] if a["archive_no"] == archive_no), None)
            if archive is None:
                return {"ok": False, "message": f"保护档案 {archive_no} 不存在"}
            old = archive.get("declared_qty")
            archive["declared_qty"] = int(qty)
            archive["declared_note"] = f"档案申报量由 {old} 按苗批核销单/现场回单更正为 {qty}；原申报与原出圃范围留档可复核"
            archive["updated_at"] = _now()
            result = self._verify_case(doc, archive)
            self._write_doc(db, doc)
        return {"ok": result["verify_status"] == "核对一致", "message": result["verify_message"], "archive": result}

    def submit_archive(self, archive_no: str) -> dict[str, Any]:
        """提交审核：先以苗批核销单核对，核对一致后联动通用保护档案动作。"""
        verified = self.verify_archive(archive_no)
        if not verified["ok"]:
            return verified
        doc = self._doc()
        archive = self.get_archive(archive_no)
        # 联动 archive_report 模块的真实状态流转（其服务内置同一核销闸门）
        from app.services.archive_report import ArchiveReportService

        row = next((r for r in store.rows("archive_report") if r.get("档案编号") == archive_no), None)
        if row is not None:
            entry, message = ArchiveReportService().run_action(int(row["id"]), "提交审核")
            if entry is None:
                return {"ok": False, "message": f"档案提交被核销闸门拦截：{message}", "archive": archive}
            archive_status = entry.get("status", "已提交")
        else:
            archive_status = "已提交"
        with self._transaction() as db:
            doc2 = self._read_doc(db)
            case = next(a for a in doc2["archive_cases"] if a["archive_no"] == archive_no)
            case["submitted"] = True
            case["status"] = archive_status
            case["updated_at"] = _now()
            self._write_doc(db, doc2)
        self.sync_external_rows(self._doc())
        return {"ok": True, "message": f"档案 {archive_no} 已经苗批核销单核对一致并提交审核（实际栽植 {archive['verified_actual_qty']} 株）", "archive": self.get_archive(archive_no)}

    def approve_archive(self, archive_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        archive = self.get_archive(archive_no)
        if archive is None:
            return {"ok": False, "message": f"保护档案 {archive_no} 不存在"}
        if not archive.get("submitted"):
            return {"ok": False, "message": f"档案 {archive_no} 尚未通过核销核对并提交审核，不能审核通过"}
        reviewer = str(payload.get("reviewer") or "王主任")
        from app.services.archive_report import ArchiveReportService

        row = next((r for r in store.rows("archive_report") if r.get("档案编号") == archive_no), None)
        if row is not None:
            entry, message = ArchiveReportService().run_action(int(row["id"]), "审核通过")
            if entry is None:
                return {"ok": False, "message": message}
            status = entry.get("status", "已审核")
        else:
            status = "已审核"
        with self._transaction() as db:
            doc = self._read_doc(db)
            case = next(a for a in doc["archive_cases"] if a["archive_no"] == archive_no)
            case["approved"] = True
            case["status"] = status
            case["reviewer"] = reviewer
            case["updated_at"] = _now()
            self._write_doc(db, doc)
        self.sync_external_rows(self._doc())
        return {"ok": True, "message": f"档案 {archive_no} 审核通过（审核人 {reviewer}）；苗圃可据此确认保护补植株数", "archive": self.get_archive(archive_no)}

    def confirm_replant(self, batch_no: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """档案通过后，苗圃确认具体哪些回单株数已作保护补植。"""
        payload = payload or {}
        archive_no = str(payload.get("archive_no") or "").strip()
        receipt_ids = payload.get("receipt_ids") or []
        with self._transaction() as db:
            doc = self._read_doc(db)
            if batch_no not in doc["batches"]:
                return {"ok": False, "message": f"苗批 {batch_no} 不存在"}
            approved_archives = [a for a in doc["archive_cases"] if a["batch_no"] == batch_no and a.get("approved")]
            if archive_no:
                target_archive = next((a for a in doc["archive_cases"] if a["archive_no"] == archive_no), None)
                if target_archive is None:
                    return {"ok": False, "message": f"档案 {archive_no} 不存在"}
                if not target_archive.get("approved"):
                    return {"ok": False, "message": f"档案 {archive_no} 尚未审核通过，苗圃不能确认保护补植"}
                allowed_claim = target_archive.get("claim_no")
            else:
                if not approved_archives:
                    return {"ok": False, "message": "该苗批尚无审核通过的保护档案，不能确认保护补植"}
                allowed_claim = None

            confirmed: list[dict[str, Any]] = []
            for receipt in doc["receipts"]:
                if receipt["batch_no"] != batch_no or receipt["status"] != "已生效":
                    continue
                if allowed_claim and receipt.get("claim_no") != allowed_claim:
                    continue
                if receipt_ids and receipt["id"] not in [int(x) for x in receipt_ids]:
                    continue
                if receipt.get("replant_confirmed"):
                    continue
                receipt["replant_confirmed"] = True
                receipt["replant_confirmed_at"] = _now()
                receipt["replant_confirmed_by"] = str(payload.get("operator") or "苗圃")
                confirmed.append({
                    "receipt_no": receipt["receipt_no"],
                    "site_name": receipt["site_name"],
                    "planting_location": receipt["planting_location"],
                    "actual_qty": int(receipt["actual_qty"]),
                    "archive_no": receipt.get("archive_no", ""),
                })
            total = sum(item["actual_qty"] for item in confirmed)
            for archive in doc["archive_cases"]:
                if archive["batch_no"] != batch_no:
                    continue
                if archive_no and archive["archive_no"] != archive_no:
                    continue
                if any(r.get("archive_no") == archive["archive_no"] and r.get("replant_confirmed") for r in doc["receipts"]):
                    archive["replant_confirmed"] = True
                    archive["replant_confirmed_qty"] = sum(
                        int(r["actual_qty"]) for r in doc["receipts"]
                        if r.get("archive_no") == archive["archive_no"] and r.get("replant_confirmed") and r["status"] == "已生效"
                    )
                    archive["updated_at"] = _now()
            self._write_doc(db, doc)
        if not confirmed:
            return {"ok": False, "message": "没有可确认的回单株数（可能已全部确认，或对应档案未通过/回单未生效）"}
        self.sync_external_rows(self._doc())
        return {
            "ok": True,
            "message": f"苗圃已确认 {len(confirmed)} 张回单合计 {total} 株作为保护补植（按栽植地/档案归集）",
            "confirmed": confirmed,
            "confirmed_qty": total,
        }

    # ------------------------------------------------------------------
    # 与既有通用模块（繁殖培育 / 保护档案）的行级同步
    # ------------------------------------------------------------------
    def sync_external_rows(self, doc: dict[str, Any] | None = None) -> None:
        """把 P6 苗批与两处档案同步到通用模块表，使既有工作台与状态闸门保持一致。"""
        doc = doc or self._doc()
        try:
            self._sync_propagation_rows(doc)
            self._sync_archive_rows(doc)
        except Exception:
            # 同步失败不应阻断核销台账本身（独立表已提交）
            pass

    @staticmethod
    def _upsert_module_row(module: str, match: dict[str, Any], build: callable, id_field: str = "id") -> None:
        from app.store import store as _store

        with _store.edit(module):
            rows = _store.rows(module)
            existing = next((r for r in rows if all(str(r.get(k)) == str(v) for k, v in match.items())), None)
            if existing is not None:
                new_values = build(existing)
                existing.update(new_values)
            else:
                new_row = build(None)
                max_id = max((int(r.get(id_field, 0)) for r in rows), default=0)
                new_row[id_field] = max_id + 1
                rows.append(new_row)

    def _sync_propagation_rows(self, doc: dict[str, Any]) -> None:
        batch = doc["batches"].get("P6")
        if batch is None:
            return

        def build(existing: dict[str, Any] | None) -> dict[str, Any]:
            base = existing or {
                "status": "已成活",
                "pending": False,
                "abnormal": False,
                "繁殖编号": "P6",
                "母树编号": batch["mother_tree_code"],
                "繁殖方式": "种子繁殖·分批移栽核销",
                "培育地点": batch.get("nursery_location", "苗圃A区"),
                "操作人": "许繁殖",
                "操作日期": "2026-12-07",
            }
            base.update({
                "繁殖编号": "P6",
                "母树编号": batch["mother_tree_code"],
                "繁殖数量": int(batch["original_survival"]),
                "成活数量": int(batch["current_survival"]),
                "培育地点": batch.get("nursery_location", "苗圃A区"),
                "苗批编号": "P6",
                "核销状态": "复点已更正" if batch.get("corrected") else "待复点更正",
                "备注说明": "P6分批移栽核销台账由移栽核销视图维护：原盘点18株保留，回单与核销单独立留档",
            })
            # 通用繁殖记录的状态与核销台账保持一致
            if self._released_qty(doc, "P6") > 0:
                base["status"] = "已移栽"
            elif batch.get("corrected"):
                base["status"] = "已成活"
            elif existing is None:
                base["status"] = "培育中"
            if existing is None:
                base["pending"] = base["status"] not in ("已成活", "已移栽")
                base["abnormal"] = False
            return base

        self._upsert_module_row("propagation", {"繁殖编号": "P6"}, build)

    def _sync_archive_rows(self, doc: dict[str, Any]) -> None:
        for case in doc["archive_cases"]:
            def build(existing: dict[str, Any] | None, case: dict[str, Any] = case) -> dict[str, Any]:
                status_map = {"编制中": "编制中", "已提交": "已提交", "已审核": "已审核", "已归档": "已归档"}
                status = status_map.get(case["status"], "编制中")
                base = existing or {
                    "档案编号": case["archive_no"],
                    "古树编号": case["tree_code"],
                    "档案类型": f"补植来源核销档案·P6（{case['site_name']}）",
                    "编制人": "施档案",
                    "编制日期": "2026-12-07",
                    "审核人": "",
                }
                base.update({
                    "档案编号": case["archive_no"],
                    "古树编号": case["tree_code"],
                    "档案类型": f"补植来源核销档案·P6（{case['site_name']}）",
                    "档案摘要": (
                        f"{case['planting_location']}；P6苗批核销核对状态：{case['verify_status']}；"
                        f"申报栽植 {case.get('declared_qty')} 株，回单实栽 {case.get('verified_actual_qty')} 株"
                    ),
                    "编制人": "施档案",
                    "编制日期": "2026-12-07",
                    "审核人": case.get("reviewer") or "",
                    "备注说明": f"关联苗批P6/{case['claim_no']}；{case['next_step']}",
                    "苗批编号": "P6",
                    "工地编号": next((c.get("site_code") for c in doc["claims"] if c["claim_no"] == case["claim_no"]), ""),
                    "核销状态": case["verify_status"],
                    "status": status,
                    "pending": status not in ("已审核", "已归档"),
                    "abnormal": case["verify_status"] == "核对不符",
                })
                return base

            self._upsert_module_row("archive_report", {"档案编号": case["archive_no"]}, build)


writeoff_service = WriteoffService()
