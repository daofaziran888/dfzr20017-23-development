<template>
  <section class="page funding-control-page" data-testid="funding-control-page">
    <header class="page-head">
      <div>
        <h2>代办拨款凭证与本轮核拨</h2>
        <p class="page-desc">
          负责人选定拨款项目、被授权人和可核拨用途；系统按保护地区、用途、单笔金额与额度校验。
          同一轮只出一笔有效凭证，财务核拨关联代办凭证或本单评审结论，到账后才可开立采购。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="seed-scenario" type="button" :disabled="busy" @click="seedScenario">
          载入 A/B 同轮情景
        </button>
        <button class="btn" data-testid="refresh-control" type="button" :disabled="loading" @click="reload">
          刷新工作台
        </button>
      </div>
    </header>

    <div class="rule-banner" data-testid="rule-banner">
      <strong>不可突破的边界：</strong>
      甲区凭证不能用于乙区；撤销凭证不得重放为新核拨；重试不重复消耗本轮权限；
      专家评审归属只随本笔资金；未中选原单保留额度与审批去向，可结转下一轮。
    </div>

    <div class="stat-row">
      <article class="stat-card"><span class="stat-label">有效代办凭证</span><strong class="stat-value">{{ summary.valid_voucher_count ?? 0 }}</strong></article>
      <article class="stat-card"><span class="stat-label">待财务答复</span><strong class="stat-value">{{ summary.pending_request_count ?? 0 }}</strong></article>
      <article class="stat-card"><span class="stat-label">本轮剩余笔数</span><strong class="stat-value">{{ summary.remaining_round_slots ?? 0 }}</strong></article>
      <article class="stat-card"><span class="stat-label">已到账</span><strong class="stat-value">{{ summary.arrived_count ?? 0 }}</strong></article>
      <article class="stat-card"><span class="stat-label">等待下一轮</span><strong class="stat-value">{{ summary.waiting_next_count ?? 0 }}</strong></article>
      <article class="stat-card"><span class="stat-label">采购单</span><strong class="stat-value">{{ summary.procurement_count ?? 0 }}</strong></article>
    </div>

    <p v-if="errorMessage" class="error-text control-message" role="alert" data-testid="control-error">{{ errorMessage }}</p>
    <p v-if="successMessage" class="success-text control-message" role="status" data-testid="control-success">{{ successMessage }}</p>

    <section class="control-panel">
      <div class="panel-head">
        <h3>拨付轮次</h3>
        <span class="panel-hint">本轮保护单位只允出一笔时，将“本轮笔数”设为 1。</span>
      </div>
      <form class="inline-form" data-testid="round-form" @submit.prevent="submitRound">
        <label><span>轮次编号（可空）</span><input v-model="roundForm.code" data-testid="round-code" placeholder="ROUND-..."></label>
        <label><span>本轮笔数</span><input v-model.number="roundForm.capacity" data-testid="round-capacity" type="number" min="1" step="1"></label>
        <label><span>保护单位</span><input v-model="roundForm.unit" data-testid="round-unit"></label>
        <label class="grow"><span>可用经费</span><input v-model="roundForm.fund" data-testid="round-fund"></label>
        <button class="btn primary" data-testid="create-round" type="submit" :disabled="busy">建立轮次</button>
      </form>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>轮次编号</th><th>轮次名称</th><th>保护单位</th><th>可用经费</th><th>允许笔数</th><th>已出凭证</th><th>状态</th><th>胜出申请</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="row in rounds" :key="String(row.id)" :data-testid="`round-row-${row.id}`">
              <td>{{ row.轮次编号 }}</td><td>{{ row.轮次名称 }}</td><td>{{ row.保护单位 || '—' }}</td>
              <td>{{ row.可用经费 || '—' }}</td><td>{{ row.允许笔数 ?? row.本轮只允笔数 }}</td>
              <td>{{ row.已出凭证数 ?? 0 }}</td><td><span class="status-badge" :data-status="row.状态">{{ row.状态 }}</span></td>
              <td>{{ row.胜出申请编号 || '—' }}</td>
              <td class="row-actions">
                <button v-if="row.状态 === '已完成'" class="link" type="button" :data-testid="`rollover-${row.id}`" @click="rollover(row)">结转下一轮</button>
              </td>
            </tr>
            <tr v-if="!rounds.length"><td colspan="9" class="empty-state">尚未建立轮次，可先载入 A/B 情景或手动建轮次。</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="control-panel">
      <div class="panel-head">
        <h3>代办拨款凭证</h3>
        <button class="btn" data-testid="toggle-voucher-form" type="button" @click="toggleVoucherForm">
          {{ showVoucherForm ? '收起表单' : '新增代办凭证' }}
        </button>
      </div>
      <form v-if="showVoucherForm" class="form-grid" data-testid="voucher-form" @submit.prevent="submitVoucher">
        <label><span>凭证编号（可空）</span><input v-model="voucherForm.code" data-testid="voucher-code"></label>
        <label><span>拨款项目 *</span><input v-model="voucherForm.project" data-testid="voucher-project" required></label>
        <label><span>保护地区 *</span><input v-model="voucherForm.region" data-testid="voucher-region" required></label>
        <label><span>被授权人 *</span><input v-model="voucherForm.agent" data-testid="voucher-agent" required></label>
        <label><span>可核拨用途 *</span><input v-model="voucherForm.purpose" data-testid="voucher-purpose" required></label>
        <label><span>单笔金额上限 *</span><input v-model="voucherForm.cap" data-testid="voucher-cap" type="number" min="1" step="0.01" required></label>
        <label><span>授权额度</span><input v-model="voucherForm.quota" data-testid="voucher-quota" type="number" min="1" step="0.01" placeholder="默认等于单笔上限"></label>
        <label><span>签发负责人 *</span><input v-model="voucherForm.leader" data-testid="voucher-leader" required></label>
        <label><span>有效期至</span><input v-model="voucherForm.expires" data-testid="voucher-expires" type="date"></label>
        <div class="form-actions"><button class="btn primary" data-testid="submit-voucher" type="submit" :disabled="busy">签发凭证</button></div>
      </form>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>凭证编号</th><th>拨款项目</th><th>保护地区</th><th>被授权人</th><th>可核拨用途</th><th>单笔上限</th><th>授权额度/已用</th><th>负责人</th><th>状态</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="row in vouchers" :key="String(row.id)" :data-testid="`voucher-row-${row.id}`" :data-status="row.状态">
              <td>{{ row.凭证编号 }}</td><td>{{ row.拨款项目 }}</td><td>{{ row.保护地区 }}</td><td>{{ row.被授权人 }}</td>
              <td>{{ row.可核拨用途 }}</td><td>{{ money(row.单笔金额上限) }}</td>
              <td>{{ money(row.授权额度) }} / {{ money(row.已核拨金额) }}</td><td>{{ row.负责人 }}</td>
              <td><span class="status-badge" :data-status="row.状态">{{ row.状态 }}</span></td>
              <td class="row-actions">
                <button class="link" type="button" :data-testid="`reconcile-voucher-${row.id}`" @click="reconcileVoucher(row)">核对</button>
                <button v-if="row.状态 === '有效'" class="link danger-link" type="button" :data-testid="`revoke-voucher-${row.id}`" @click="revoke(row)">撤销</button>
              </td>
            </tr>
            <tr v-if="!vouchers.length"><td colspan="10" class="empty-state">暂无代办拨款凭证。</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="control-panel">
      <div class="panel-head">
        <h3>核拨待办与财务答复</h3>
        <span class="panel-hint">有代办凭证的走授权校验；原超范围但有本单评审同意的走评审关联。</span>
      </div>
      <form class="form-grid" data-testid="request-form" @submit.prevent="submitRequest">
        <label><span>轮次 *</span>
          <select v-model="requestForm.round_id" data-testid="request-round" required>
            <option value="" disabled>选择轮次</option>
            <option v-for="round in rounds" :key="String(round.id)" :value="String(round.id)">{{ round.轮次编号 }}（{{ round.状态 }}）</option>
          </select>
        </label>
        <label><span>拨款项目 *</span><input v-model="requestForm.project" data-testid="request-project" required></label>
        <label><span>保护地区 *</span><input v-model="requestForm.region" data-testid="request-region" required></label>
        <label><span>用途 *</span><input v-model="requestForm.purpose" data-testid="request-purpose" required></label>
        <label><span>申请金额 *</span><input v-model="requestForm.amount" data-testid="request-amount" type="number" min="1" step="0.01" required></label>
        <label><span>申请人</span><input v-model="requestForm.applicant" data-testid="request-applicant"></label>
        <label><span>代办/被授权人</span><input v-model="requestForm.agent" data-testid="request-agent"></label>
        <label><span>地区办理负责人</span><input v-model="requestForm.owner" data-testid="request-owner"></label>
        <label><span>代办凭证 ID</span><input v-model="requestForm.voucher_id" data-testid="request-voucher-id" placeholder="可选"></label>
        <label><span>评审记录 ID</span><input v-model="requestForm.audit_id" data-testid="request-audit-id" placeholder="可选"></label>
        <div class="form-actions"><button class="btn primary" data-testid="submit-request" type="submit" :disabled="busy">提交待办</button></div>
      </form>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>申请编号</th><th>轮次</th><th>项目/地区</th><th>用途</th><th>金额</th><th>依据</th><th>状态/结果</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="row in requests" :key="String(row.id)" :data-testid="`request-row-${row.id}`" :data-status="row.状态">
              <td>{{ row.申请编号 }}</td><td>{{ row.轮次编号 }}</td>
              <td>{{ row.拨款项目 }}<br><span class="muted">{{ row.保护地区 }}</span></td>
              <td>{{ row.用途 }}</td><td>{{ money(row.申请金额) }}</td>
              <td>
                <div v-if="row.授权凭证编号">凭证：{{ row.授权凭证编号 }}</div>
                <div v-if="row.评审记录编号">评审：{{ row.评审记录编号 }}</div>
                <div v-if="row.单独评审编号">单独同意：{{ row.单独评审编号 }}</div>
                <div v-if="!row.授权凭证编号 && !row.评审记录编号 && !row.单独评审编号">{{ row.合规依据类型 || '待核验' }}</div>
              </td>
              <td><span class="status-badge" :data-status="row.状态">{{ row.状态 }}</span><br><span class="muted">{{ row.本轮结果 || '等待财务答复' }}</span></td>
              <td class="row-actions">
                <template v-if="row.状态 === '待财务答复'">
                  <button v-if="row.授权凭证ID" class="link" type="button" :data-testid="`allocate-voucher-${row.id}`" @click="allocate(row, 'voucher')">凭证核拨</button>
                  <button v-if="row.评审记录ID || row.单独评审ID" class="link" type="button" :data-testid="`allocate-review-${row.id}`" @click="allocate(row, 'review')">关联评审核拨</button>
                  <button v-if="!row.授权凭证ID && !row.评审记录ID && !row.单独评审ID" class="link" type="button" :data-testid="`allocate-generic-${row.id}`" @click="allocate(row, 'generic')">财务核拨</button>
                </template>
                <template v-else-if="row.状态 === '已到账'">
                  <button v-if="!row.采购记录ID" class="link primary-link" type="button" :data-testid="`open-procurement-${row.id}`" @click="openProcurement(row)">开立采购</button>
                  <span v-else class="muted">采购已开立 #{{ row.采购记录ID }}</span>
                </template>
                <template v-else-if="row.状态 === '等待下一轮'">
                  <button class="link" type="button" :data-testid="`carry-${row.id}`" @click="rolloverById(row.轮次ID)">持原单结转下一轮</button>
                </template>
              </td>
            </tr>
            <tr v-if="!requests.length"><td colspan="8" class="empty-state">暂无核拨待办。点击“载入 A/B 同轮情景”可立即体验完整冲突。</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="control-panel">
      <div class="panel-head"><h3>有效核拨凭证与真实到账</h3></div>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>核拨凭证编号</th><th>轮次</th><th>申请</th><th>地区/用途</th><th>金额</th><th>关联依据</th><th>到账</th><th>资金记录</th><th>采购</th></tr></thead>
          <tbody>
            <tr v-for="row in receipts" :key="String(row.id)" :data-testid="`receipt-row-${row.id}`">
              <td>{{ row.核拨凭证编号 }}</td><td>{{ row.轮次编号 }}</td><td>{{ row.申请编号 }}</td>
              <td>{{ row.保护地区 }}<br><span class="muted">{{ row.用途 }}</span></td>
              <td>{{ money(row.核拨金额) }}</td>
              <td>
                <div>{{ row.依据类型 }}</div>
                <div v-if="row.代办凭证编号" class="muted">{{ row.代办凭证编号 }}</div>
                <div v-if="row.评审记录编号" class="muted">{{ row.评审记录编号 }}</div>
              </td>
              <td><span class="status-badge" data-status="已到账">{{ row.到账状态 }}</span></td>
              <td>#{{ row.资金记录ID }}</td><td>{{ row.采购记录ID ? `#${row.采购记录ID}` : '未开立' }}</td>
            </tr>
            <tr v-if="!receipts.length"><td colspan="9" class="empty-state">本轮尚未产生有效核拨凭证。</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="control-panel">
      <div class="panel-head"><h3>经费工作台采购</h3></div>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>采购编号</th><th>采购名称</th><th>内容</th><th>供应商</th><th>金额</th><th>关联核拨凭证</th><th>地区</th><th>状态</th></tr></thead>
          <tbody>
            <tr v-for="row in procurements" :key="String(row.id)" :data-testid="`procurement-row-${row.id}`">
              <td>{{ row.采购编号 }}</td><td>{{ row.采购名称 }}</td><td>{{ row.采购内容 }}</td>
              <td>{{ row.供应商 }}</td><td>{{ money(row.采购金额) }}</td><td>{{ row.核拨凭证编号 }}</td>
              <td>{{ row.保护地区 }}</td><td><span class="status-badge" :data-status="row.状态">{{ row.状态 }}</span></td>
            </tr>
            <tr v-if="!procurements.length"><td colspan="8" class="empty-state">到账核拨后，可在对应待办上点击“开立采购”。</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <div v-if="procurementTarget" class="modal-backdrop" data-testid="procurement-modal" @click.self="closeProcurement">
      <form class="modal" @submit.prevent="submitProcurement">
        <h3>开立采购</h3>
        <p class="muted">申请 {{ procurementTarget.申请编号 }}；已到账金额 {{ money(procurementTarget.申请金额) }}</p>
        <label class="create-field"><span>采购名称</span><input v-model="procurementForm.name" data-testid="procurement-name" required></label>
        <label class="create-field"><span>采购内容</span><input v-model="procurementForm.content" data-testid="procurement-content" required></label>
        <label class="create-field"><span>供应商</span><input v-model="procurementForm.supplier" data-testid="procurement-supplier"></label>
        <label class="create-field"><span>采购金额</span><input v-model="procurementForm.amount" data-testid="procurement-amount" type="number" min="1" step="0.01" required></label>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeProcurement">取消</button>
          <button class="btn primary" data-testid="submit-procurement" type="submit" :disabled="busy">确认开立</button>
        </div>
      </form>
    </div>

    <div v-if="reconciliation" class="modal-backdrop" data-testid="reconciliation-modal" @click.self="reconciliation = null">
      <div class="modal modal-wide">
        <h3>凭证核对：{{ reconciliation.voucher?.凭证编号 }}</h3>
        <p>{{ reconciliation.message }}；累计真实到账 <strong>{{ money(reconciliation.total_arrived) }}</strong> 元。</p>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>核拨凭证</th><th>金额</th><th>状态</th><th>资金记录</th><th>采购</th></tr></thead>
            <tbody>
              <tr v-for="item in reconciliation.receipts ?? []" :key="String(item.id)">
                <td>{{ item.核拨凭证编号 }}</td><td>{{ money(item.核拨金额) }}</td>
                <td>{{ item.状态 }} / {{ item.到账状态 }}</td><td>#{{ item.资金记录ID }}</td>
                <td>{{ item.采购记录ID ? `#${item.采购记录ID}` : '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="page-actions"><button class="btn primary" type="button" @click="reconciliation = null">关闭</button></div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  allocateFunding,
  createProcurement as createProcurementApi,
  createRequest as createRequestApi,
  createRound as createRoundApi,
  createVoucher as createVoucherApi,
  loadControlState,
  reconcileVoucher as reconcileVoucherApi,
  revokeVoucher as revokeVoucherApi,
  rolloverRound as rolloverRoundApi,
  seedScenario as seedScenarioApi,
  type ControlAction,
  type ControlRow,
  type ControlState,
} from '@/api/funding-control'

const state = ref<ControlState | null>(null)
const loading = ref(false)
const busy = ref(false)
const errorMessage = ref('')
const successMessage = ref('')
const showVoucherForm = ref(false)
const reconciliation = ref<ControlAction | null>(null)
const procurementTarget = ref<ControlRow | null>(null)

const roundForm = ref({ code: '', capacity: '1', unit: '市非遗保护中心', fund: '同一笔专项保护经费' })
const voucherForm = ref({ code: '', project: '', region: '', agent: '', purpose: '', cap: '', quota: '', leader: '', expires: '' })
const requestForm = ref({
  round_id: '',
  project: '',
  region: '',
  purpose: '',
  amount: '',
  applicant: '',
  agent: '',
  owner: '',
  voucher_id: '',
  audit_id: '',
})
const procurementForm = ref({ name: '', content: '', supplier: '', amount: '' })

const rounds = computed<ControlRow[]>(() => state.value?.rounds ?? [])
const vouchers = computed<ControlRow[]>(() => state.value?.vouchers ?? [])
const requests = computed<ControlRow[]>(() => state.value?.requests ?? [])
const receipts = computed<ControlRow[]>(() => state.value?.receipts ?? [])
const procurements = computed<ControlRow[]>(() => state.value?.procurements ?? [])
const summary = computed<Record<string, number>>(() => state.value?.summary ?? {})

function money(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  const number = Number(value)
  if (!Number.isFinite(number)) return String(value)
  return `¥${number.toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: 2 })}`
}

async function reload(): Promise<void> {
  loading.value = true
  errorMessage.value = ''
  try {
    state.value = await loadControlState()
    if (!requestForm.value.round_id && state.value.summary.active_round_id) {
      requestForm.value.round_id = String(state.value.summary.active_round_id)
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '工作台读取失败'
  } finally {
    loading.value = false
  }
}

async function runAction(action: () => Promise<ControlAction>): Promise<ControlAction | null> {
  busy.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const result = await action()
    if (!result.ok) throw new Error(result.message)
    successMessage.value = result.message
    await reload()
    return result
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
    return null
  } finally {
    busy.value = false
  }
}

async function seedScenario(): Promise<void> {
  const result = await runAction(seedScenarioApi)
  if (result?.scenario?.round_id) {
    requestForm.value.round_id = String(result.scenario.round_id)
  }
}

async function submitRound(): Promise<void> {
  await runAction(() => createRoundApi({
    轮次编号: roundForm.value.code || undefined,
    本轮笔数: Number(roundForm.value.capacity) || 1,
    保护单位: roundForm.value.unit,
    可用经费: roundForm.value.fund,
  }))
  roundForm.value.code = ''
}

function toggleVoucherForm(): void {
  showVoucherForm.value = !showVoucherForm.value
  if (showVoucherForm.value) {
    voucherForm.value = { code: '', project: '', region: '', agent: '', purpose: '', cap: '', quota: '', leader: '', expires: '' }
  }
}

async function submitVoucher(): Promise<void> {
  const form = voucherForm.value
  const result = await runAction(() => createVoucherApi({
    凭证编号: form.code || undefined,
    拨款项目: form.project,
    保护地区: form.region,
    被授权人: form.agent,
    可核拨用途: form.purpose,
    单笔金额上限: Number(form.cap),
    授权额度: form.quota ? Number(form.quota) : undefined,
    负责人: form.leader,
    有效期至: form.expires || undefined,
  }))
  if (result) showVoucherForm.value = false
}

async function revoke(row: ControlRow): Promise<void> {
  if (!window.confirm(`确认撤销代办凭证 ${row.凭证编号}？撤销后不得用于新核拨，历史到账仍可核对。`)) return
  await runAction(() => revokeVoucherApi(row.id, '工作台人工撤销'))
}

async function submitRequest(): Promise<void> {
  const form = requestForm.value
  await runAction(() => createRequestApi({
    round_id: form.round_id,
    拨款项目: form.project,
    保护地区: form.region,
    用途: form.purpose,
    申请金额: Number(form.amount),
    申请人: form.applicant || undefined,
    被授权人: form.agent || undefined,
    办理负责人: form.owner || undefined,
    voucher_id: form.voucher_id || undefined,
    audit_id: form.audit_id || undefined,
  }))
  requestForm.value.project = ''
  requestForm.value.region = ''
  requestForm.value.purpose = ''
  requestForm.value.amount = ''
  requestForm.value.applicant = ''
  requestForm.value.agent = ''
  requestForm.value.owner = ''
  requestForm.value.voucher_id = ''
  requestForm.value.audit_id = ''
}

async function allocate(row: ControlRow, basis: 'voucher' | 'review' | 'generic'): Promise<void> {
  const payload: Record<string, unknown> = { request_id: row.id }
  if (basis === 'voucher') {
    payload.voucher_id = row.授权凭证ID ?? row.授权凭证编号
  } else if (basis === 'review') {
    payload.audit_id = row.评审记录ID ?? row.评审记录编号
    payload.approval_id = row.单独评审ID ?? row.单独评审编号
  }
  await runAction(() => allocateFunding(payload))
}

function openProcurement(row: ControlRow): void {
  procurementTarget.value = row
  procurementForm.value = {
    name: `${row.用途 ?? '专项'}采购`,
    content: String(row.用途 ?? ''),
    supplier: '',
    amount: String(row.申请金额 ?? ''),
  }
}

function closeProcurement(): void {
  procurementTarget.value = null
}

async function submitProcurement(): Promise<void> {
  const target = procurementTarget.value
  if (!target) return
  const form = procurementForm.value
  const result = await runAction(() => createProcurementApi({
    request_id: target.id,
    采购名称: form.name,
    采购内容: form.content,
    供应商: form.supplier || '待选定供应商',
    采购金额: Number(form.amount),
  }))
  if (result) closeProcurement()
}

async function rollover(row: ControlRow): Promise<void> {
  await rolloverById(row.id)
}

async function rolloverById(roundId: unknown): Promise<void> {
  await runAction(() => rolloverRoundApi(Number(roundId)))
}

async function reconcileVoucher(row: ControlRow): Promise<void> {
  try {
    reconciliation.value = await reconcileVoucherApi(row.id)
    if (!reconciliation.value.ok) errorMessage.value = reconciliation.value.message
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '凭证核对失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.funding-control-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.rule-banner {
  background: #fff7e8;
  border: 1px solid #e4b86b;
  color: #6b430d;
  border-radius: 10px;
  padding: 12px 14px;
  font-size: 13px;
  line-height: 1.7;
}
.control-message {
  margin: 0;
  padding: 10px 12px;
  border-radius: 8px;
  font-size: 13px;
}
.success-text {
  background: #e8f5ec;
  border: 1px solid #9dceaa;
  color: #17633a;
}
.control-panel {
  background: transparent;
}
.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}
.panel-head h3 {
  margin: 0;
  font-size: 18px;
  color: #173c32;
}
.panel-hint {
  color: var(--muted);
  font-size: 12px;
}
.inline-form,
.form-grid {
  display: grid;
  gap: 10px;
  margin-bottom: 12px;
  padding: 14px;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
}
.inline-form {
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  align-items: end;
}
.form-grid {
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
}
.inline-form label,
.form-grid label {
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 12px;
  color: var(--muted);
}
.inline-form input,
.form-grid input,
.form-grid select {
  min-height: 38px;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 7px 9px;
  font: inherit;
  color: #192e27;
  background: #fff;
}
.grow {
  grid-column: span 2;
}
.form-actions {
  display: flex;
  align-items: end;
}
.status-badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  background: #e6ede7;
  color: #344e40;
  font-size: 12px;
  white-space: nowrap;
}
.status-badge[data-status='有效'],
.status-badge[data-status='已到账'],
.status-badge[data-status='已确认'],
.status-badge[data-status='已开立'] {
  background: #dcf3e4;
  color: #17633a;
}
.status-badge[data-status='已撤销'],
.status-badge[data-status='异常'] {
  background: #fde7e7;
  color: #b42318;
}
.status-badge[data-status='等待下一轮'],
.status-badge[data-status='进行中'],
.status-badge[data-status='待财务答复'] {
  background: #fff1d6;
  color: #8a5a00;
}
.muted {
  color: var(--muted);
  font-size: 12px;
}
.danger-link {
  color: #b42318;
}
.primary-link {
  color: #17633a;
  font-weight: 700;
}
.modal-wide {
  width: min(980px, 100%);
}
@media (max-width: 720px) {
  .grow {
    grid-column: span 1;
  }
  .panel-head {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
