"""P6 苗批分批移栽核销场景测试。

覆盖任务书的全部关键判定：
1. 复点 18→10 保留原盘点与原额度快照，原工地 A 保留对 10 株的先到现场核对资格；
2. 另一已获资格工地 B 可以提交余量申请，但只能按真实未出圃量继续办理；
3. 回单标明苗批/栽植地/实际领走数量并固化当时领苗额度；未出圃量不得重复核销；
4. 两处保护档案按核销单核对后分别推进：A 可走完全流程并由苗圃确认补植，
   B 在 A 实领 10 株时无回单可核、只能排队；A 短装时 B 可接真实余量；
5. 晚到更正不覆盖原盘点与已生效回单，旧档案仍能核对原出圃范围。
"""
from __future__ import annotations

import os
import sys
import tempfile

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def fresh_client():
    """每个测试使用独立临时数据库并重新加载 app，保证种子场景隔离。"""
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    old_db = os.environ.get("WORKBENCH_DB")
    os.environ["WORKBENCH_DB"] = path

    for mod in list(sys.modules):
        if mod.startswith("app"):
            del sys.modules[mod]

    from app.main import app

    client = TestClient(app)
    yield client

    if old_db is not None:
        os.environ["WORKBENCH_DB"] = old_db
    else:
        os.environ.pop("WORKBENCH_DB", None)
    try:
        os.unlink(path)
    except OSError:
        pass


def _post(client, path, body=None):
    return client.post(path, json=body or {})


class TestP6RecountAndPriority:
    """复点更正与两份待办冲突的协调。"""

    def test_seed_has_two_conflicting_todos(self, fresh_client):
        data = fresh_client.get("/api/propagation/writeoff/view").json()
        p6 = next(b for b in data["batches"] if b["batch_no"] == "P6")
        assert p6["original_survival"] == 18
        assert p6["current_survival"] == 18
        assert p6["unreleased_qty"] == 18
        by_no = {c["claim_no"]: c for c in data["claims"]}
        a = by_no["WQ-2026-P6-A"]
        b = by_no["WQ-2026-P6-B"]
        assert a["arrival_seq"] == 1 and a["qualified"] is True
        assert a["requested_qty"] == 12 and a["quota_qty"] == 12
        assert a["loader_notified"] is True and "装车准备" in a["loading_stage"]
        assert a["received_qty"] == 0  # 已进入装车准备但未装走，尚无回单
        assert b["arrival_seq"] == 2 and b["qualified"] is True
        assert b["requested_qty"] == 6  # 原口径等待 18-12 的余量
        assert len(data["receipts"]) == 0

    def test_recount_preserves_original_inventory_and_snapshots(self, fresh_client):
        resp = _post(fresh_client, "/api/propagation/writeoff/batches/P6/recount", {
            "survival": 10,
            "reason": "出圃前复点：3株枯萎、5株规格/根系不达标",
            "operator": "苗点复点组",
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["changed"] is True

        detail = fresh_client.get("/api/propagation/writeoff/batches/P6").json()
        batch = detail["batch"]
        assert batch["original_survival"] == 18          # 原盘点保留
        assert batch["reported_survival"] == 18
        assert batch["current_survival"] == 10          # 更正生效
        events = detail["count_events"]
        assert len(events) == 2
        original = events[0]
        assert original["kind"] == "初始上报盘点" and original["after_survival"] == 18
        correction = events[1]
        assert correction["before_survival"] == 18 and correction["after_survival"] == 10
        assert correction["retained"] is True

        a = next(c for c in detail["claims"] if c["claim_no"] == "WQ-2026-P6-A")
        # 原工地保留对这 10 株的先到现场核对资格
        assert a["qualified"] is True and a["arrival_seq"] == 1
        assert a["quota_qty"] == 10                     # 额度由 12 协调为 10
        assert a["quota_basis_count"] == 10
        assert a["original_request_qty"] == 12          # 原请求留档
        snap0 = a["quota_snapshots"][0]
        assert snap0["qty"] == 12 and snap0["basis_count"] == 18  # 当时额度快照
        assert any(s["qty"] == 10 and s["basis_count"] == 10 for s in a["quota_snapshots"])
        assert a["conflict"]["resolved"] is True

        b = next(c for c in detail["claims"] if c["claim_no"] == "WQ-2026-P6-B")
        assert b["qualified"] is True                   # 另一工地资格不被取消
        assert b["planned_residual_qty"] == 0           # A 优先 10 后计划余量为 0
        assert b["conflict"]["resolution"]

        recon = {r["claim_no"]: r for r in body["reconciliation"]}
        assert recon["WQ-2026-P6-A"]["result"] == "保留先到现场核对资格"
        assert recon["WQ-2026-P6-A"]["new_quota"] == 10
        assert recon["WQ-2026-P6-B"]["result"] == "资格保留·可提交余量申请"
        assert recon["WQ-2026-P6-B"]["planned_residual_qty"] == 0

    def test_recount_same_value_is_idempotent(self, fresh_client):
        _post(fresh_client, "/api/propagation/writeoff/batches/P6/recount", {"survival": 10})
        again = _post(fresh_client, "/api/propagation/writeoff/batches/P6/recount", {"survival": 10})
        body = again.json()
        assert body["ok"] is True and body["changed"] is False
        events = fresh_client.get("/api/propagation/writeoff/batches/P6").json()["count_events"]
        assert len(events) == 2  # 不重复追加更正事件


class TestP6ReceiptsAndNoDoubleWriteoff:
    """回单、实际装车量现场确认与重复核销防护。"""

    def _recount_to_ten(self, client):
        return _post(client, "/api/propagation/writeoff/batches/P6/recount", {"survival": 10})

    def test_site_a_confirms_actual_ten_and_receipt_carries_quota(self, fresh_client):
        self._recount_to_ten(fresh_client)
        resp = _post(fresh_client, "/api/propagation/writeoff/claims/1/confirm-pickup", {
            "actual_qty": 10,
            "confirmed_by": "现场监装老周 + 装卸工班",
            "note": "现场逐株核对装车 10 株",
        })
        body = resp.json()
        assert body["ok"] is True, body
        receipt = body["receipt"]
        assert receipt["receipt_no"] == "YZ-P6-001"
        assert receipt["batch_no"] == "P6"
        assert receipt["site_name"] == "城东东山栽植工地（原工地）"
        assert "东山保护补植区" in receipt["planting_location"]      # 标明栽植地
        assert receipt["actual_qty"] == 10                            # 实际领走数量
        assert receipt["status"] == "已生效"
        assert receipt["quota_qty_at_issue"] == 10                  # 回单说明当时额度
        assert receipt["quota_basis_count"] == 10
        assert receipt["original_quota_snapshot"] == {"qty": 12, "basis_count": 18}

        sheet = fresh_client.get("/api/propagation/writeoff/batches/P6/sheet").json()["sheet"]
        assert sheet["original_survival"] == 18
        assert sheet["latest_survival"] == 10
        assert sheet["total_released_qty"] == 10
        assert sheet["unreleased_qty"] == 0
        assert sheet["double_writeoff_ok"] is True
        site_a = next(s for s in sheet["per_site"] if s["claim_no"] == "WQ-2026-P6-A")
        assert site_a["actual_writeoff_qty"] == 10
        assert site_a["receipts"][0]["actual_qty"] == 10

    def test_over_quota_and_duplicate_site_writeoff_are_rejected(self, fresh_client):
        self._recount_to_ten(fresh_client)
        ok = _post(fresh_client, "/api/propagation/writeoff/claims/1/confirm-pickup", {"actual_qty": 10})
        assert ok.json()["ok"] is True

        # A 额度已用尽，再开 1 株回单被额度剩余拦截
        again_a = _post(fresh_client, "/api/propagation/writeoff/claims/1/confirm-pickup", {"actual_qty": 1})
        assert again_a.json()["ok"] is False
        assert "领苗额度" in again_a.json()["message"]

        # B 即便已获资格，也不能对同一批已出圃的 10 株重复核销
        b_pickup = _post(fresh_client, "/api/propagation/writeoff/claims/2/confirm-pickup", {"actual_qty": 1})
        assert b_pickup.json()["ok"] is False
        assert "未出圃量不足" in b_pickup.json()["message"]
        assert "重复核销" in b_pickup.json()["message"]

        # 台账仍然只有一张 10 株回单
        receipts = fresh_client.get("/api/propagation/writeoff/receipts?batch_no=P6").json()["items"]
        assert len(receipts) == 1 and receipts[0]["actual_qty"] == 10

    def test_site_b_can_submit_remainder_but_not_consume_stock(self, fresh_client):
        self._recount_to_ten(fresh_client)
        resp = _post(fresh_client, "/api/propagation/writeoff/claims/2/remainder", {"qty": 6, "note": "申请承接A更正后的余量"})
        body = resp.json()
        assert body["ok"] is True, body
        assert body["application"]["status"] == "已受理·排队待余量"
        assert body["unreleased_qty"] == 10  # 尚未有回单，真实未出圃仍是 10
        claim_b = next(c for c in fresh_client.get("/api/propagation/writeoff/claims?batch_no=P6").json()["items"]
                       if c["claim_no"] == "WQ-2026-P6-B")
        assert len(claim_b["remainder_applications"]) == 1
        assert claim_b["status"] == "余量申请已受理·排队分配"
        # 余量申请不产生回单、不核销
        assert fresh_client.get("/api/propagation/writeoff/receipts?batch_no=P6").json()["items"] == []

    def test_short_loading_releases_real_remainder_to_site_b(self, fresh_client):
        """A 现场只装走 8 株（实际装车量现场确认），剩下 2 株可由 B 继续办理。"""
        self._recount_to_ten(fresh_client)
        a = _post(fresh_client, "/api/propagation/writeoff/claims/1/confirm-pickup", {"actual_qty": 8})
        assert a.json()["ok"] is True
        sheet = fresh_client.get("/api/propagation/writeoff/batches/P6/sheet").json()["sheet"]
        assert sheet["unreleased_qty"] == 2

        b_app = _post(fresh_client, "/api/propagation/writeoff/claims/2/remainder", {"qty": 2})
        assert b_app.json()["ok"] is True and b_app.json()["unreleased_qty"] == 2

        b = _post(fresh_client, "/api/propagation/writeoff/claims/2/confirm-pickup", {"actual_qty": 2})
        assert b.json()["ok"] is True, b.json()
        assert b.json()["receipt"]["site_name"].startswith("城西西山")
        sheet = fresh_client.get("/api/propagation/writeoff/batches/P6/sheet").json()["sheet"]
        assert sheet["total_released_qty"] == 10
        assert sheet["unreleased_qty"] == 0
        assert sheet["double_writeoff_ok"] is True


class TestTwoArchivesNextSteps:
    """两处保护档案分别能办哪一步。"""

    def _drive_site_a_to_receipt(self, client, actual=10):
        _post(client, "/api/propagation/writeoff/batches/P6/recount", {"survival": 10})
        return _post(client, "/api/propagation/writeoff/claims/1/confirm-pickup", {"actual_qty": actual})

    def _mirror_archive_id(self, client, archive_no):
        from app.store import store

        return next(r["id"] for r in store.rows("archive_report") if r.get("档案编号") == archive_no)

    def test_archive_submit_is_gated_by_writeoff_sheet(self, fresh_client):
        # 复点前/无回单时，通用保护档案动作也必须被核销闸门拦截
        arch_id = self._mirror_archive_id(fresh_client, "ARCH-P6-A")
        resp = _post(fresh_client, f"/api/archive_report/{arch_id}/actions", {"action": "提交审核"})
        data = resp.json()
        assert data["ok"] is False
        assert "核销" in data["message"] or "回单" in data["message"]

        # 专用核对接口同样给出「缺少回单」
        verify = _post(fresh_client, "/api/propagation/writeoff/archives/ARCH-P6-A/verify")
        assert verify.json()["ok"] is False
        assert verify.json()["archive"]["verify_status"] == "缺少回单"

    def test_archive_a_full_flow_verify_submit_approve_nursery_confirm(self, fresh_client):
        self._drive_site_a_to_receipt(fresh_client, 10)

        # 档案原申报 12 与回单实领 10 不符 → 核对不符
        verify1 = _post(fresh_client, "/api/propagation/writeoff/archives/ARCH-P6-A/verify").json()
        assert verify1["ok"] is False
        assert verify1["archive"]["verify_status"] == "核对不符"
        assert verify1["archive"]["verified_actual_qty"] == 10

        # 档案按核销单更正申报量为 10 → 核对一致
        adjust = _post(fresh_client, "/api/propagation/writeoff/archives/ARCH-P6-A/adjust-declared", {"qty": 10}).json()
        assert adjust["ok"] is True and adjust["archive"]["verify_status"] == "核对一致"

        # 提交审核：联动 archive_report 模块状态为已提交
        submit = _post(fresh_client, "/api/propagation/writeoff/archives/ARCH-P6-A/submit").json()
        assert submit["ok"] is True, submit
        arch_id = self._mirror_archive_id(fresh_client, "ARCH-P6-A")
        from app.store import store

        row = store.find("archive_report", arch_id)
        assert row["status"] == "已提交"

        # 审核通过
        approve = _post(fresh_client, "/api/propagation/writeoff/archives/ARCH-P6-A/approve", {"reviewer": "王主任"}).json()
        assert approve["ok"] is True
        assert store.find("archive_report", arch_id)["status"] == "已审核"

        # 档案通过后苗圃确认 10 株已作保护补植
        confirm = _post(fresh_client, "/api/propagation/writeoff/batches/P6/confirm-replant",
                        {"archive_no": "ARCH-P6-A", "operator": "苗圃林科长"}).json()
        assert confirm["ok"] is True
        assert confirm["confirmed_qty"] == 10
        assert confirm["confirmed"][0]["receipt_no"] == "YZ-P6-001"

        archive = _fresh_archive(fresh_client, "ARCH-P6-A")
        assert archive["replant_confirmed"] is True
        assert archive["replant_confirmed_qty"] == 10
        # 回单被标记为保护补植已确认
        receipts = fresh_client.get("/api/propagation/writeoff/receipts?batch_no=P6").json()["items"]
        assert receipts[0]["replant_confirmed"] is True

    def test_archive_b_blocked_until_residual_receipt_exists(self, fresh_client):
        # A 实领 10 株，P6 无余量；B 已提交余量申请但没有回单
        self._drive_site_a_to_receipt(fresh_client, 10)
        _post(fresh_client, "/api/propagation/writeoff/claims/2/remainder", {"qty": 6})

        verify = _post(fresh_client, "/api/propagation/writeoff/archives/ARCH-P6-B/verify").json()
        assert verify["ok"] is False
        assert verify["archive"]["verify_status"] == "缺少回单"
        submit = _post(fresh_client, "/api/propagation/writeoff/archives/ARCH-P6-B/submit").json()
        assert submit["ok"] is False
        assert "回单" in submit["message"]

        b_arch = _fresh_archive(fresh_client, "ARCH-P6-B")
        assert b_arch["status"] == "编制中"
        assert "余量" in b_arch["next_step"]

    def test_archive_b_completes_via_short_load_residual(self, fresh_client):
        # A 短装 8 → B 接 2 株余量回单 → B 档案按 2 株核对、提交、通过、苗圃确认
        self._drive_site_a_to_receipt(fresh_client, 8)
        _post(fresh_client, "/api/propagation/writeoff/claims/2/confirm-pickup", {"actual_qty": 2})

        adjust = _post(fresh_client, "/api/propagation/writeoff/archives/ARCH-P6-B/adjust-declared", {"qty": 2}).json()
        assert adjust["ok"] is True
        submit = _post(fresh_client, "/api/propagation/writeoff/archives/ARCH-P6-B/submit").json()
        assert submit["ok"] is True, submit
        approve = _post(fresh_client, "/api/propagation/writeoff/archives/ARCH-P6-B/approve").json()
        assert approve["ok"] is True
        confirm = _post(fresh_client, "/api/propagation/writeoff/batches/P6/confirm-replant",
                        {"archive_no": "ARCH-P6-B"}).json()
        assert confirm["ok"] is True and confirm["confirmed_qty"] == 2

        # A 的档案未审核时，不能确认 A 的补植
        blocked = _post(fresh_client, "/api/propagation/writeoff/batches/P6/confirm-replant",
                        {"archive_no": "ARCH-P6-A"}).json()
        assert blocked["ok"] is False
        assert "尚未审核通过" in blocked["message"]


class TestLateCorrectionPreservesReleasedScope:
    """晚到成活更正保留原盘点与已出圃回单，旧档案可核对原出圃范围。"""

    def test_correction_after_receipt_keeps_receipt_and_original_scope(self, fresh_client):
        create = _post(fresh_client, "/api/propagation/writeoff/batches", {
            "batch_no": "P7", "mother_tree_code": "TREE-0002",
            "mother_tree_name": "国槐", "reported_survival": 20,
        }).json()
        assert create["ok"] is True
        claim = _post(fresh_client, "/api/propagation/writeoff/claims", {
            "batch_no": "P7", "site_name": "北关补植工地", "requested_qty": 5,
        }).json()["claim"]
        pickup = _post(fresh_client, f"/api/propagation/writeoff/claims/{claim['id']}/confirm-pickup",
                       {"actual_qty": 5}).json()
        assert pickup["ok"] is True
        old_receipt_no = pickup["receipt"]["receipt_no"]

        # 晚到更正 20 → 15：回单不动
        recount = _post(fresh_client, "/api/propagation/writeoff/batches/P7/recount",
                        {"survival": 15, "reason": "晚到复点更正"}).json()
        assert recount["ok"] is True
        detail = fresh_client.get("/api/propagation/writeoff/batches/P7").json()
        assert detail["batch"]["original_survival"] == 20
        assert detail["batch"]["current_survival"] == 15
        receipts = detail["receipts"]
        assert len(receipts) == 1
        assert receipts[0]["receipt_no"] == old_receipt_no
        assert receipts[0]["actual_qty"] == 5 and receipts[0]["status"] == "已生效"

        sheet = detail["sheet"]
        assert sheet["total_released_qty"] == 5
        assert sheet["unreleased_qty"] == 10
        scope = sheet["original_release_scope"]
        assert scope["原盘点成活"] == 20
        assert any(r["receipt_no"] == old_receipt_no and r["actual_qty"] == 5 for r in scope["原已出圃回单"])

    def test_correction_below_released_flags_abnormal_and_blocks_new_receipt(self, fresh_client):
        _post(fresh_client, "/api/propagation/writeoff/batches", {
            "batch_no": "P8", "mother_tree_code": "TREE-0004", "reported_survival": 10,
        })
        claim = _post(fresh_client, "/api/propagation/writeoff/claims", {
            "batch_no": "P8", "site_name": "南关工地", "requested_qty": 8,
        }).json()["claim"]
        assert _post(fresh_client, f"/api/propagation/writeoff/claims/{claim['id']}/confirm-pickup",
                     {"actual_qty": 8}).json()["ok"] is True
        recount = _post(fresh_client, "/api/propagation/writeoff/batches/P8/recount", {"survival": 3}).json()
        assert recount["ok"] is True
        assert recount["batch"]["abnormal"] is True
        again = _post(fresh_client, f"/api/propagation/writeoff/claims/{claim['id']}/confirm-pickup",
                      {"actual_qty": 1})
        assert again.json()["ok"] is False


class TestAliasesAndReset:
    def test_alias_prefix_serves_same_view(self, fresh_client):
        r1 = fresh_client.get("/api/writeoff/view")
        r2 = fresh_client.get("/api/propagation/writeoff/view")
        assert r1.status_code == 200 and r2.status_code == 200
        assert r1.json()["title"] == r2.json()["title"]

    def test_reset_restores_initial_conflict(self, fresh_client):
        _post(fresh_client, "/api/propagation/writeoff/batches/P6/recount", {"survival": 10})
        _post(fresh_client, "/api/propagation/writeoff/claims/1/confirm-pickup", {"actual_qty": 10})
        reset = _post(fresh_client, "/api/propagation/writeoff/reset").json()
        assert reset["ok"] is True
        view = fresh_client.get("/api/propagation/writeoff/view").json()
        p6 = next(b for b in view["batches"] if b["batch_no"] == "P6")
        assert p6["current_survival"] == 18 and p6["released_qty"] == 0
        assert len(view["receipts"]) == 0


def _fresh_archive(client, archive_no):
    return next(a for a in client.get("/api/propagation/writeoff/archives").json()["items"]
                if a["archive_no"] == archive_no)
