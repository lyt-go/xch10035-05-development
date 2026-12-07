<template>
  <section class="page wo-page" data-testid="wo-view">
    <header class="page-head">
      <div>
        <h2>繁殖培育 · 苗批分批移栽核销视图</h2>
        <p class="page-desc">
          按母树与成活数量建立苗批台账；工地凭现场领取资格分批选领，每次出圃开具标明苗批、栽植地与实际领走数量的移栽回单，
          苗圃汇总苗批核销单供保护档案核对栽植来源，档案通过后确认保护补植株数。
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn wo-link-btn" to="/propagation">返回繁殖培育</RouterLink>
        <button class="btn" data-testid="wo-reset" type="button" :disabled="busy !== ''" @click="resetScenario">
          重置 P6 场景
        </button>
        <button class="btn primary" data-testid="wo-reload" type="button" @click="refresh">刷新台账</button>
      </div>
    </header>

    <!-- P6 处置结论 -->
    <article class="verdict-card" data-testid="wo-verdict">
      <div class="verdict-head">
        <h3>P6 冲突处置结论（上报 18 株 → 出圃前复点更正 10 株）</h3>
        <span class="verdict-badge">规则已在台账中强制执行</span>
      </div>
      <ol class="verdict-list">
        <li>
          <strong>原工地 A（东山栽植点）：</strong>
          12 株原请求虽已进入装车准备、通知装卸工到场，但<b>未装走、无已生效回单</b>；复点更正后其
          <b>先到现场核对资格保留</b>，可对更正后的 <b>10 株</b>继续现场核对与装车，原 12 株请求及当时「额度 12 / 盘点依据 18」快照留档。
        </li>
        <li>
          <strong>另一工地 B（西山栽植点）：</strong>
          同样已获现场领取资格，<b>可以提交余量申请</b>进入同一苗批分批办理队列；但申请不预占库存，只有 A 现场确认实际装车后，
          按<b>真实未出圃量</b>分配并开回单，当前 A 足额领走 10 株时余量为 0，不得重复核销。
        </li>
        <li>
          <strong>档案 ARCH-P6-A：</strong>
          下一步为「现场确认 A 实际装车量 → 开具回单 → 核销单核对（申报量更正为实领量）→ 提交审核 → 审核通过 → 苗圃确认 10 株保护补植」。
        </li>
        <li>
          <strong>档案 ARCH-P6-B：</strong>
          下一步为「提交余量申请 → 等待 A 短装形成的真实余量并开回单 → 核销核对 → 提交审核」；A 足额装走时该档案暂无回单可核，保持编制中。
        </li>
        <li class="verdict-foot">实际装车量始终由现场确认；晚到更正只追加盘点事件，原盘点与已生效回单、原出圃范围永久可复核。</li>
      </ol>
    </article>

    <p v-if="notice" class="notice-text" role="status" data-testid="wo-notice">{{ notice }}</p>
    <p v-if="errorMessage" class="error-text" role="alert" data-testid="wo-error">{{ errorMessage }}</p>
    <p v-if="loading" class="muted-text">正在读取核销台账…</p>

    <!-- 统计 -->
    <div class="stat-row">
      <article class="stat-card"><span class="stat-label">苗批数</span><strong class="stat-value">{{ view?.batches?.length ?? 0 }}</strong></article>
      <article class="stat-card"><span class="stat-label">复点更正批次</span><strong class="stat-value">{{ correctedCount }}</strong></article>
      <article class="stat-card"><span class="stat-label">已生效回单核销（株）</span><strong class="stat-value">{{ totalReleased }}</strong></article>
      <article class="stat-card"><span class="stat-label">当前未出圃（株）</span><strong class="stat-value">{{ totalUnreleased }}</strong></article>
      <article class="stat-card"><span class="stat-label">待办冲突</span><strong class="stat-value">{{ view?.todos?.length ?? 0 }}</strong></article>
    </div>

    <!-- 苗批台账 -->
    <section class="block">
      <div class="block-head">
        <h3>苗批核销台账（按母树与成活数量归集）</h3>
        <button class="btn ghost" type="button" @click="showCreateBatch = !showCreateBatch">{{ showCreateBatch ? '收起登记' : '登记新苗批' }}</button>
      </div>
      <form v-if="showCreateBatch" class="analysis-form" data-testid="wo-create-batch" @submit.prevent="createBatch">
        <label>苗批编号<input v-model="newBatch.batch_no" data-testid="wo-new-batch-no" placeholder="如 P9" /></label>
        <label>母树编号<input v-model="newBatch.mother_tree_code" data-testid="wo-new-mother" placeholder="如 TREE-0002" /></label>
        <label>上报成活数<input v-model.number="newBatch.reported_survival" type="number" min="0" data-testid="wo-new-survival" /></label>
        <button class="btn primary" type="submit" data-testid="wo-create-batch-submit">登记并建原盘点</button>
      </form>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>苗批</th><th>母树</th><th>原盘点成活</th><th>最近复点成活</th>
              <th>已出圃回单</th><th>未出圃</th><th>额度承诺</th><th>状态</th><th></th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="b in view?.batches ?? []"
              :key="b.batch_no"
              :data-testid="`wo-batch-${b.batch_no}`"
              :class="{ 'row-selected': selectedBatch === b.batch_no }"
              @click="selectBatch(b.batch_no)"
            >
              <td><strong>{{ b.batch_no }}</strong><div class="cell-sub">{{ b.nursery_location }}</div></td>
              <td>{{ b.mother_tree_code }}<div class="cell-sub">{{ b.mother_tree_name }}</div></td>
              <td>{{ b.original_survival }}</td>
              <td>
                {{ b.current_survival }}
                <span v-if="b.corrected" class="tag tag-warn">已更正 {{ b.current_survival - b.original_survival >= 0 ? '+' : '' }}{{ b.current_survival - b.original_survival }}</span>
              </td>
              <td>{{ b.released_qty }}（{{ b.receipt_count }} 单）</td>
              <td :class="{ 'num-danger': b.unreleased_qty < 0 }">{{ b.unreleased_qty }}</td>
              <td>{{ b.quota_committed_qty }}</td>
              <td><span class="tag" :class="b.abnormal ? 'tag-danger' : 'tag-ok'">{{ b.status }}</span></td>
              <td><button class="link" type="button" @click.stop="selectBatch(b.batch_no)" :data-testid="`wo-open-${b.batch_no}`">办理/核销</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <template v-if="detail">
      <!-- 盘点更正 -->
      <section class="block">
        <h3>盘点与复点历史（原盘点与更正只追加、不覆盖）</h3>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>事件号</th><th>类型</th><th>更正前</th><th>更正后</th><th>操作人</th><th>时间</th><th>原因/保留范围</th></tr></thead>
            <tbody>
              <tr v-for="e in detail.count_events" :key="e.id" :data-testid="`wo-event-${e.event_no}`">
                <td>{{ e.event_no }}</td><td>{{ e.kind }}</td>
                <td>{{ e.before_survival ?? '—' }}</td><td><strong>{{ e.after_survival }}</strong></td>
                <td>{{ e.operator }}</td><td>{{ e.occurred_at }}</td>
                <td>{{ e.reason }}<div v-if="e.preserved_receipts?.length" class="cell-sub">更正时保留回单：{{ e.preserved_receipts.join('、') }}</div></td>
              </tr>
            </tbody>
          </table>
        </div>
        <form class="analysis-form wo-recount-form" data-testid="wo-recount-form" @submit.prevent="submitRecount">
          <label>复点后成活数量<input v-model.number="recountQty" type="number" min="0" data-testid="wo-recount-qty" /></label>
          <label class="grow">更正原因<input v-model="recountReason" data-testid="wo-recount-reason" /></label>
          <label>复点人<input v-model="recountOperator" data-testid="wo-recount-operator" /></label>
          <button class="btn primary" type="submit" data-testid="wo-recount-submit" :disabled="busy === 'recount'">
            {{ busy === 'recount' ? '更正中…' : '提交复点更正并协调待办' }}
          </button>
        </form>
      </section>

      <!-- 工地申领待办 -->
      <section class="block">
        <h3>工地领取资格、待办与分批办理</h3>
        <div class="claim-grid">
          <article v-for="c in detail.claims" :key="c.id" class="claim-card" :data-testid="`wo-claim-${c.id}`">
            <div class="claim-head">
              <div>
                <strong>{{ c.site_name }}</strong>
                <div class="cell-sub">{{ c.claim_no }} · 到场顺序第 {{ c.arrival_seq }} 位 · {{ c.planting_location }}</div>
              </div>
              <span class="tag" :class="c.qualified ? 'tag-ok' : 'tag-warn'">{{ c.qualified ? '已获现场领取资格' : '待资格核验' }}</span>
            </div>
            <p class="claim-qual">{{ c.qualification }}</p>
            <div class="claim-nums">
              <span>原选领 <b>{{ c.requested_qty }}</b></span>
              <span>当前额度 <b>{{ c.quota_qty ?? '待核定' }}</b></span>
              <span>已回单实领 <b>{{ c.received_qty }}</b></span>
              <span>额度剩余 <b>{{ c.remaining_quota ?? '—' }}</b></span>
              <span v-if="c.loader_notified">装卸工已通知</span>
            </div>
            <p class="claim-stage">状态：{{ c.status }}<br /><span class="cell-sub">{{ c.loading_stage }}</span></p>
            <div v-if="c.conflict?.resolution" class="conflict-note">冲突协调：{{ c.conflict.resolution }}</div>
            <div v-if="c.remainder_applications?.length" class="remainder-list">
              <div v-for="app in c.remainder_applications" :key="app.application_no" class="cell-sub">
                余量申请 {{ app.application_no }}：{{ app.qty }} 株（{{ app.status }}，受理时未出圃 {{ app.basis_unreleased_qty }}）
              </div>
            </div>
            <div class="claim-actions">
              <input
                v-model.number="pickupQty[c.id]"
                class="qty-input"
                type="number"
                min="1"
                aria-label="实际装车/领走数量"
                :data-testid="`wo-pickup-qty-${c.id}`"
                placeholder="实际装车量"
              />
              <button class="btn primary" type="button" :data-testid="`wo-pickup-${c.id}`" :disabled="busy === `pickup-${c.id}`" @click="confirmPickup(c)">
                现场确认装车·开回单
              </button>
              <input
                v-model="remainderQty[c.id]"
                class="qty-input"
                type="number"
                min="1"
                aria-label="余量申请数量"
                :data-testid="`wo-remainder-qty-${c.id}`"
                placeholder="余量申请数(可选)"
              />
              <button class="btn" type="button" :data-testid="`wo-remainder-${c.id}`" :disabled="busy === `remainder-${c.id}`" @click="submitRemainder(c)">
                提交余量申请
              </button>
              <button v-if="!c.loader_notified" class="btn ghost" type="button" :data-testid="`wo-notify-${c.id}`" @click="notifyLoaders(c)">
                通知装卸工到场
              </button>
            </div>
          </article>
        </div>

        <h4>移栽回单（苗批 / 栽植地 / 实际领走数量 / 当时额度）</h4>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>回单号</th><th>苗批</th><th>栽植地/工地</th><th>当时领苗额度</th><th>额度依据盘点</th><th>实际领走</th><th>现场确认人</th><th>时间</th><th>状态</th><th></th></tr>
            </thead>
            <tbody>
              <tr v-for="r in detail.receipts" :key="r.id" :data-testid="`wo-receipt-${r.id}`" :class="{ 'row-void': r.status === '已作废' }">
                <td>{{ r.receipt_no }}</td><td>{{ r.batch_no }}</td>
                <td>{{ r.site_name }}<div class="cell-sub">{{ r.planting_location }}</div></td>
                <td>{{ r.quota_qty_at_issue ?? '—' }}<div class="cell-sub">原额度 {{ r.original_quota_snapshot?.qty ?? '—' }} / 依据 {{ r.original_quota_snapshot?.basis_count ?? '—' }}</div></td>
                <td>{{ r.quota_basis_count }}</td>
                <td><strong>{{ r.actual_qty }}</strong></td>
                <td>{{ r.confirmed_by }}</td><td>{{ r.occurred_at }}</td>
                <td><span class="tag" :class="r.status === '已生效' ? 'tag-ok' : 'tag-danger'">{{ r.status }}</span><div v-if="r.replant_confirmed" class="cell-sub">已确认保护补植</div></td>
                <td><button v-if="r.status === '已生效'" class="link" type="button" :data-testid="`wo-void-${r.id}`" @click="voidReceipt(r)">作废冲回</button></td>
              </tr>
              <tr v-if="!detail.receipts.length"><td colspan="10" class="empty-state">尚无生效回单；实际装车量由现场确认后开具回单，剩余苗可从同一批继续办理</td></tr>
            </tbody>
          </table>
        </div>
      </section>

      <!-- 苗批核销单 -->
      <section class="block">
        <div class="block-head">
          <h3>苗批核销单 {{ detail.sheet?.sheet_no }}（保护档案核对依据）</h3>
          <button class="btn" type="button" data-testid="wo-sheet-generate" @click="generateSheet">生成/刷新核销单快照</button>
        </div>
        <div class="sheet-summary">
          <div><span>原盘点成活</span><b>{{ detail.sheet?.original_survival }}</b></div>
          <div><span>最近复点成活</span><b>{{ detail.sheet?.latest_survival }}</b></div>
          <div><span>回单核销合计</span><b>{{ detail.sheet?.total_released_qty }}</b></div>
          <div><span>未出圃量</span><b :class="{ 'num-danger': detail.sheet?.unreleased_qty < 0 }">{{ detail.sheet?.unreleased_qty }}</b></div>
          <div class="sheet-check" :class="detail.sheet?.double_writeoff_ok ? 'ok' : 'bad'">{{ detail.sheet?.double_writeoff_check }}</div>
        </div>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>工地/栽植地</th><th>档案</th><th>到场顺序</th><th>原请求</th><th>当前额度</th><th>回单实领（核销）</th><th>档案核对状态</th></tr></thead>
            <tbody>
              <tr v-for="s in detail.sheet?.per_site ?? []" :key="s.claim_no">
                <td>{{ s.site_name }}<div class="cell-sub">{{ s.planting_location }}</div></td>
                <td>{{ s.archive_no || '—' }}</td>
                <td>第 {{ s.arrival_seq }} 位</td>
                <td>{{ s.requested_qty }}</td>
                <td>{{ s.quota_qty ?? '待核定' }}<div class="cell-sub">依据盘点 {{ s.quota_basis_count ?? '—' }}</div></td>
                <td><strong>{{ s.actual_writeoff_qty }}</strong>
                  <div v-for="rc in s.receipts" :key="rc.receipt_no" class="cell-sub">{{ rc.receipt_no }}：{{ rc.actual_qty }} 株（额度 {{ rc.quota_qty_at_issue }}）</div>
                </td>
                <td><span class="tag" :class="verifyTagClass(s.archive_verify_status)">{{ s.archive_verify_status }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
        <details class="scope-box">
          <summary>旧档案复核：原出圃范围（原盘点 + 更正前回单）</summary>
          <pre class="scope-json">{{ JSON.stringify(detail.sheet?.original_release_scope, null, 2) }}</pre>
        </details>
      </section>

      <!-- 两处保护档案 -->
      <section class="block">
        <h3>两处保护档案：核销核对、提交审核与保护补植确认</h3>
        <div class="claim-grid">
          <article v-for="a in detail.archives" :key="a.archive_no" class="archive-card" :data-testid="`wo-archive-${a.archive_no}`">
            <div class="claim-head">
              <div>
                <strong>{{ a.archive_no }} · {{ a.tree_code }}</strong>
                <div class="cell-sub">{{ a.archive_title }}</div>
              </div>
              <span class="tag" :class="a.status === '已审核' || a.status === '已归档' ? 'tag-ok' : 'tag-warn'">{{ a.status }}</span>
            </div>
            <p class="claim-qual">{{ a.planting_location }}</p>
            <div class="claim-nums">
              <span>档案申报栽植 <b>{{ a.declared_qty ?? '—' }}</b></span>
              <span>核销单实栽 <b>{{ a.verified_actual_qty ?? '未核对' }}</b></span>
              <span>核对状态 <b>{{ a.verify_status }}</b></span>
              <span v-if="a.approved">审核人 {{ a.reviewer }}</span>
              <span v-if="a.replant_confirmed">已确认补植 {{ a.replant_confirmed_qty }} 株</span>
            </div>
            <p class="verify-msg" :class="a.verify_status === '核对一致' ? 'ok' : a.verify_status === '核对不符' ? 'bad' : ''">{{ a.verify_message }}</p>
            <p class="next-step"><strong>下一步：</strong>{{ a.next_step }}</p>
            <div class="archive-actions">
              <button class="btn" type="button" :data-testid="`wo-archive-verify-${a.archive_no}`" :disabled="busy === `verify-${a.archive_no}`" @click="verifyArchive(a)">用核销单核对</button>
              <label class="inline-qty">
                申报量更正为
                <input v-model.number="declaredQty[a.archive_no]" type="number" min="0" class="qty-input" :data-testid="`wo-declared-${a.archive_no}`" />
                <button class="btn ghost" type="button" :data-testid="`wo-adjust-${a.archive_no}`" @click="adjustDeclared(a)">更正申报</button>
              </label>
              <button class="btn primary" type="button" :data-testid="`wo-archive-submit-${a.archive_no}`" :disabled="busy === `submit-${a.archive_no}`" @click="submitArchive(a)">核对一致并提交审核</button>
              <button class="btn" type="button" :data-testid="`wo-archive-approve-${a.archive_no}`" :disabled="busy === `approve-${a.archive_no}`" @click="approveArchive(a)">审核通过</button>
              <button class="btn primary" type="button" :data-testid="`wo-replant-${a.archive_no}`" :disabled="busy === `replant-${a.archive_no}`" @click="confirmReplant(a)">苗圃确认保护补植</button>
            </div>
          </article>
        </div>
      </section>
    </template>

    <footer class="page-foot">
      <span>苗批分批移栽核销 · 数据与后端 /api/propagation/writeoff 台账一致</span>
      <span v-if="loading" class="muted-text">加载中…</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { writeoffApi, type WoRecord } from '@/api/writeoff'

const view = ref<WoRecord | null>(null)
const detail = ref<WoRecord | null>(null)
const selectedBatch = ref('P6')
const loading = ref(false)
const busy = ref('')
const errorMessage = ref('')
const notice = ref('')

const showCreateBatch = ref(false)
const newBatch = ref({ batch_no: '', mother_tree_code: '', reported_survival: 18 })

const recountQty = ref<number | ''>(10)
const recountReason = ref('出圃前复点：3株枯萎、5株根系/规格不达标，成活更正为10株')
const recountOperator = ref('苗点复点组')

const pickupQty = ref<Record<number, number>>({})
const remainderQty = ref<Record<number, number | string>>({})
const declaredQty = ref<Record<string, number>>({})

const correctedCount = computed(
  () => (view.value?.batches ?? []).filter((b: WoRecord) => b.corrected).length,
)
const totalReleased = computed(() =>
  (view.value?.batches ?? []).reduce((sum: number, b: WoRecord) => sum + Number(b.released_qty ?? 0), 0),
)
const totalUnreleased = computed(() =>
  (view.value?.batches ?? []).reduce((sum: number, b: WoRecord) => sum + Number(b.unreleased_qty ?? 0), 0),
)

function verifyTagClass(status: string): string {
  if (status === '核对一致') return 'tag-ok'
  if (status === '核对不符' || status === '缺少回单') return 'tag-danger'
  return 'tag-warn'
}

function initializeInputs() {
  const claims: WoRecord[] = detail.value?.claims ?? []
  pickupQty.value = Object.fromEntries(
    claims.map((c) => [c.id, Number(c.remaining_quota ?? c.quota_qty ?? c.requested_qty ?? 0)]),
  )
  remainderQty.value = {}
  const archives: WoRecord[] = detail.value?.archives ?? []
  declaredQty.value = Object.fromEntries(archives.map((a) => [a.archive_no, Number(a.declared_qty ?? 0)]))
}

async function loadView() {
  view.value = await writeoffApi.view()
}

async function loadDetail(batchNo: string) {
  detail.value = await writeoffApi.batchDetail(batchNo)
  initializeInputs()
}

async function refresh() {
  loading.value = true
  errorMessage.value = ''
  try {
    await loadView()
    await loadDetail(selectedBatch.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '台账读取失败'
  } finally {
    loading.value = false
  }
}

async function selectBatch(batchNo: string) {
  selectedBatch.value = batchNo
  notice.value = ''
  errorMessage.value = ''
  try {
    await loadDetail(batchNo)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '苗批明细读取失败'
  }
}

async function runAction(key: string, action: () => Promise<WoRecord>, successPrefix = '') {
  busy.value = key
  errorMessage.value = ''
  notice.value = ''
  try {
    const result = await action()
    if (result && result.ok === false) throw new Error(result.message || '业务校验未通过')
    notice.value = `${successPrefix}${result?.message ?? '操作已完成'}`
    await refresh()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  } finally {
    busy.value = ''
  }
}

function submitRecount() {
  if (recountQty.value === '' || Number.isNaN(Number(recountQty.value))) {
    errorMessage.value = '请填写复点后成活数量'
    return
  }
  void runAction(
    'recount',
    () => writeoffApi.recount(selectedBatch.value, {
      survival: Number(recountQty.value),
      reason: recountReason.value,
      operator: recountOperator.value,
    }),
    '复点更正：',
  )
}

function createBatch() {
  if (!newBatch.value.batch_no.trim() || !newBatch.value.mother_tree_code.trim()) {
    errorMessage.value = '苗批编号与母树编号为必填'
    return
  }
  void runAction('create-batch', () => writeoffApi.createBatch({ ...newBatch.value }), '苗批登记：')
    .then(async () => {
      selectedBatch.value = newBatch.value.batch_no.trim()
      await refresh()
    })
}

function confirmPickup(claim: WoRecord) {
  const qty = Number(pickupQty.value[claim.id])
  if (!qty || qty <= 0) {
    errorMessage.value = `请填写 ${claim.site_name} 现场确认的实际装车量`
    return
  }
  void runAction(
    `pickup-${claim.id}`,
    () => writeoffApi.confirmPickup(claim.id, {
      actual_qty: qty,
      confirmed_by: '现场监装确认人',
      note: '实际装车量经现场核对确认',
    }),
    '移栽回单：',
  )
}

function submitRemainder(claim: WoRecord) {
  const raw = remainderQty.value[claim.id]
  const qty = raw === '' || raw === undefined ? undefined : Number(raw)
  void runAction(
    `remainder-${claim.id}`,
    () => writeoffApi.submitRemainder(claim.id, qty),
    '余量申请：',
  )
}

function notifyLoaders(claim: WoRecord) {
  void runAction(
    `notify-${claim.id}`,
    () => writeoffApi.notifyLoaders(claim.id, '工地选领后通知装卸工到场准备装车'),
    '装卸工通知：',
  )
}

function voidReceipt(receipt: WoRecord) {
  if (!window.confirm(`确认作废回单 ${receipt.receipt_no} 并冲回 ${receipt.actual_qty} 株核销？`)) return
  void runAction(`void-${receipt.id}`, () => writeoffApi.voidReceipt(receipt.id, '现场更正作废'), '回单作废：')
}

function generateSheet() {
  void runAction('sheet', () => writeoffApi.generateSheet(selectedBatch.value), '核销单：')
}

function verifyArchive(archive: WoRecord) {
  void runAction(`verify-${archive.archive_no}`, () => writeoffApi.verifyArchive(archive.archive_no), '核销核对：')
}

function adjustDeclared(archive: WoRecord) {
  const qty = Number(declaredQty.value[archive.archive_no])
  if (Number.isNaN(qty) || qty < 0) {
    errorMessage.value = '请填写更正后的申报栽植数量'
    return
  }
  void runAction(
    `adjust-${archive.archive_no}`,
    () => writeoffApi.adjustDeclared(archive.archive_no, qty),
    '档案申报更正：',
  )
}

function submitArchive(archive: WoRecord) {
  void runAction(`submit-${archive.archive_no}`, () => writeoffApi.submitArchive(archive.archive_no), '档案提交：')
}

function approveArchive(archive: WoRecord) {
  void runAction(
    `approve-${archive.archive_no}`,
    () => writeoffApi.approveArchive(archive.archive_no, '王主任'),
    '档案审核：',
  )
}

function confirmReplant(archive: WoRecord) {
  void runAction(
    `replant-${archive.archive_no}`,
    () => writeoffApi.confirmReplant(selectedBatch.value, { archive_no: archive.archive_no, operator: '苗圃' }),
    '保护补植确认：',
  )
}

function resetScenario() {
  if (!window.confirm('重置将清空当前核销办理过程并恢复 P6 复点更正前的冲突场景，确认？')) return
  void runAction('reset', async () => {
    const result = await writeoffApi.reset()
    selectedBatch.value = 'P6'
    return result
  }, '场景重置：')
}

onMounted(refresh)
</script>

<style scoped>
.wo-link-btn { text-decoration: none; display: inline-flex; align-items: center; }
.verdict-card {
  background: linear-gradient(180deg, #ffffff, #f4f8f5);
  border: 1px solid var(--border);
  border-left: 4px solid var(--brand);
  border-radius: 10px;
  padding: 14px 18px;
  margin: 12px 0 14px;
}
.verdict-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.verdict-head h3 { margin: 0; font-size: 15px; }
.verdict-badge { font-size: 12px; color: var(--brand); background: #e7f0ec; border-radius: 999px; padding: 3px 10px; }
.verdict-list { margin: 10px 0 0; padding-left: 20px; display: flex; flex-direction: column; gap: 6px; font-size: 13px; line-height: 1.7; }
.verdict-foot { color: var(--muted); list-style: none; margin-left: -20px; }
.notice-text { background: #e8f5e9; color: #1b5e20; border: 1px solid #b7dfbd; border-radius: 6px; padding: 8px 12px; font-size: 13px; }
.muted-text { color: var(--muted); font-size: 13px; }
.block { background: transparent; margin: 18px 0; }
.block-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; gap: 10px; }
.block h3, .block h4 { margin: 14px 0 8px; font-size: 15px; }
.row-selected { background: #eef6f2; }
.row-void { opacity: 0.55; }
.cell-sub { color: var(--muted); font-size: 12px; margin-top: 2px; }
.num-danger { color: #b42318; font-weight: 700; }
.tag { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; white-space: nowrap; }
.tag-ok { background: #e6f4ea; color: #1e6b3a; }
.tag-warn { background: #fff4e0; color: #9a6200; }
.tag-danger { background: #fdecea; color: #b42318; }
.claim-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 12px; }
.claim-card, .archive-card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.claim-head { display: flex; justify-content: space-between; gap: 10px; align-items: flex-start; }
.claim-qual { margin: 0; font-size: 12.5px; color: #334155; }
.claim-nums { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 12.5px; color: var(--muted); }
.claim-nums b { color: #1f2937; font-size: 14px; }
.claim-stage { margin: 0; font-size: 13px; }
.conflict-note { background: #fff7ed; border: 1px solid #fed7aa; color: #9a3412; border-radius: 6px; padding: 6px 10px; font-size: 12.5px; line-height: 1.6; }
.remainder-list { border-top: 1px dashed var(--border); padding-top: 6px; }
.claim-actions, .archive-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: auto; }
.qty-input { width: 130px; padding: 6px 8px; border: 1px solid var(--border); border-radius: 6px; font-size: 13px; }
.inline-qty { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--muted); }
.inline-qty .qty-input { width: 84px; }
.wo-recount-form { align-items: flex-end; }
.wo-recount-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.wo-recount-form input { padding: 7px 10px; border: 1px solid var(--border); border-radius: 6px; min-width: 160px; }
.wo-recount-form .grow { flex: 1; }
.sheet-summary { display: flex; flex-wrap: wrap; gap: 10px; background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px; margin-bottom: 10px; }
.sheet-summary > div { display: flex; flex-direction: column; font-size: 12px; color: var(--muted); min-width: 110px; }
.sheet-summary b { font-size: 18px; color: #1f2937; }
.sheet-summary .sheet-check { flex: 1; justify-content: center; flex-direction: row; align-items: center; border-radius: 6px; padding: 6px 12px; font-size: 12.5px; }
.sheet-check.ok { background: #e6f4ea; color: #1e6b3a; }
.sheet-check.bad { background: #fdecea; color: #b42318; }
.verify-msg { margin: 0; font-size: 12.5px; padding: 6px 10px; border-radius: 6px; background: #f1f5f9; }
.verify-msg.ok { background: #e6f4ea; color: #1e6b3a; }
.verify-msg.bad { background: #fdecea; color: #b42318; }
.next-step { margin: 0; font-size: 12.5px; line-height: 1.7; color: #334155; }
.scope-box { background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 8px 12px; margin-top: 10px; }
.scope-box summary { cursor: pointer; font-size: 13px; font-weight: 600; }
.scope-json { font-size: 12px; background: #0f172a; color: #d1fae5; border-radius: 6px; padding: 10px; overflow-x: auto; max-height: 320px; }
</style>
