<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import RecoveryBacklog from '../components/RecoveryBacklog.vue'

const root = '/api/recovery'
const names = { dqn: 'DQN', fifo: 'FIFO', edd: '最早轮转期限', max_propagation: '最大传播损失', marginal: '边际传播优先' }
const statusNames = { queued: '等待执行', running: '正在生成', failed: '任务失败', completed: '生成完成' }
const airports = ref([])
const airportCode = ref('')
const dates = ref([])
const cases = ref([])
const current = ref('')
const view = ref(null)
const results = ref({})
const errors = ref({})
const formOpen = ref(false)
const creating = ref(false)
const activeDate = ref('')
const start = ref('08:00')
const end = ref('11:00')
const spacing = ref('')
const pageError = ref('')
const formError = ref('')
const repeating = ref(false)
const repeatError = ref('')
const crewFile = ref(null)
const groundFile = ref(null)
const capacityFile = ref(null)
const submittingDepartments = ref(false)
const departmentError = ref('')
const loading = ref(true)
const filter = ref('')
const expanded = ref(false)
const reviewJob = ref('')
const reviewer = ref('')
const note = ref('')
const outcome = ref('confirmed')
const reviewing = ref(false)
const reviewError = ref('')
const references = ref('')
const summary = ref(null)
const explaining = ref(false)
const explanationError = ref('')
let poll
let disposed = false
let refreshVersion = 0

const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 })
const selectedAirport = computed(() => airports.value.find(airport => airport.code === airportCode.value))
const caseAirport = computed(() => {
  if (!view.value) return selectedAirport.value
  const { airport, timezone } = view.value.replay
  return { code: airport, name: airports.value.find(entry => entry.code === airport)?.name, timezone }
})
const reviewTime = computed(() => new Intl.DateTimeFormat('zh-CN', {
  timeZone: caseAirport.value?.timezone, dateStyle: 'short', timeStyle: 'short',
}))
const format = value => value == null ? '—' : number.format(value)
const clock = value => value?.slice(11, 16) ?? '—'
const fullTime = (value, date) => value && value.slice(0, 10) !== date ? `${value.slice(5, 10)} ${clock(value)}` : clock(value)
const departmentTime = (value, date) => {
  const display = fullTime(value, date)
  const seconds = value.slice(17)
  return /^0{2}(\.0+)?$/.test(seconds) || !seconds ? display : `${display}:${seconds}`
}
const compactId = id => id?.slice(0, 8)
const dateLabel = value => value?.slice(0, 10)
const caseUrl = id => `${root}/cases/${id}`

const plans = computed(() => (view.value?.candidates ?? []).map(plan => {
  const result = results.value[plan.artifactVersion]
  return { ...plan, label: names[plan.method] ?? plan.method, result, error: errors.value[plan.artifactVersion],
    remainingIssues: result?.issues.filter(issue => issue.code !== 'department_windows_conflict') ?? [] }
}))
const completedPlans = computed(() => plans.value.filter(plan => plan.result))
const reviewPlan = computed(() => completedPlans.value.find(plan => plan.jobId === reviewJob.value))
const confirmed = computed(() => view.value?.reviews.some(review => review.outcome === 'confirmed'))
const routes = computed(() => {
  const rows = new Map()
  for (const plan of completedPlans.value) {
    for (const flight of plan.result.flights) {
      if (!rows.has(flight.flightId)) rows.set(flight.flightId, { ...flight })
      rows.get(flight.flightId)[plan.method] = flight
    }
  }
  const query = filter.value.trim().toUpperCase()
  return [...rows.values()].filter(row => [row.flightNumber, row.flightId, row.destination]
    .some(value => value?.toUpperCase().includes(query)))
})

async function request(url, body) {
  const response = await fetch(url, body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })
  const data = await response.json().catch(() => null)
  if (!response.ok || data === null) throw new Error(data?.message || `请求失败（${response.status}）`)
  return data
}

async function refresh(id = current.value) {
  clearTimeout(poll)
  if (!id) return
  const version = ++refreshVersion
  const active = () => current.value === id && !disposed && version === refreshVersion
  try {
    const detail = await request(caseUrl(id))
    if (!active()) return
    view.value = detail
    pageError.value = ''
    await Promise.all(detail.candidates.filter(plan => plan.evidenceUrl && !results.value[plan.artifactVersion]).map(async plan => {
      try {
        const evidence = await request(plan.evidenceUrl)
        if (active()) {
          results.value[plan.artifactVersion] = evidence
          delete errors.value[plan.artifactVersion]
        }
      } catch (failure) {
        if (active()) errors.value[plan.artifactVersion] = failure.message
      }
    }))
    if (!active()) return
    if (!reviewJob.value) {
      reviewJob.value = (completedPlans.value.find(plan => plan.result.valid) ?? completedPlans.value[0])?.jobId ?? ''
      if (reviewPlan.value && !reviewPlan.value.result.valid) outcome.value = 'rejected'
    }
    if (detail.candidates.some(plan => ['queued', 'running'].includes(plan.status))) {
      poll = setTimeout(() => refresh(id), 1500)
    }
  } catch (failure) {
    if (active()) pageError.value = failure.message
  }
}

async function selectCase(id) {
  if (id === current.value) return refresh(id)
  current.value = id
  view.value = null
  reviewJob.value = ''
  outcome.value = 'confirmed'
  note.value = ''
  filter.value = ''
  expanded.value = false
  summary.value = null
  references.value = ''
  reviewError.value = ''
  repeatError.value = ''
  crewFile.value = null
  groundFile.value = null
  capacityFile.value = null
  departmentError.value = ''
  explanationError.value = ''
  reviewing.value = false
  explaining.value = false
  const url = new URL(window.location.href)
  url.searchParams.set('case', id)
  window.history.replaceState(null, '', url)
  await refresh(id)
}

async function initialize() {
  loading.value = true
  pageError.value = ''
  formError.value = ''
  const [available, history, catalog] = await Promise.allSettled([
    request(`${root}/dates`), request(`${root}/cases`), request(`${root}/airports`),
  ])
  if (disposed) return
  if (catalog.status === 'fulfilled') {
    airports.value = catalog.value.airports
    airportCode.value = catalog.value.defaultAirport
  } else formError.value = catalog.reason.message
  if (available.status === 'fulfilled') {
    dates.value = [...available.value].sort().reverse()
    activeDate.value = dates.value.includes('2025-05-24') ? '2025-05-24' : dates.value[0] ?? ''
  } else formError.value = available.reason.message
  if (history.status === 'fulfilled') {
    cases.value = history.value
    const selected = new URLSearchParams(window.location.search).get('case') ?? cases.value[0]?.id
    if (selected) await selectCase(selected)
    else formOpen.value = true
  } else pageError.value = history.reason.message
  loading.value = false
}

async function createCase() {
  creating.value = true
  formError.value = ''
  try {
    const nextDay = new Date(Date.parse(`${activeDate.value}T00:00:00Z`) + 86_400_000).toISOString().slice(0, 10)
    const endDate = end.value === '00:00' ? nextDay : activeDate.value
    const replay = await request(`${root}/cases`, {
      airport: airportCode.value, timezone: selectedAirport.value?.timezone,
      start: `${activeDate.value}T${start.value}:00`, end: `${endDate}T${end.value}:00`,
      minimumDepartureSpacingMinutes: spacing.value === '' ? null : spacing.value,
    })
    cases.value.unshift(replay)
    formOpen.value = false
    await selectCase(replay.id)
  } catch (failure) {
    formError.value = failure.message
  } finally {
    creating.value = false
  }
}

async function repeatCase() {
  repeating.value = true
  repeatError.value = ''
  try {
    const replay = await request(`${caseUrl(current.value)}/replay`, {})
    cases.value.unshift(replay)
    await selectCase(replay.id)
  } catch (failure) {
    repeatError.value = failure.message
  } finally {
    repeating.value = false
  }
}

async function readDepartmentFile(file, department) {
  if (!file) return null
  if (file.size > 1024 * 1024) throw new Error(`${department}文件须小于或等于 1 MB。`)
  try {
    const data = JSON.parse(await file.text())
    if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error()
    return data
  } catch {
    throw new Error(`${department}文件须包含一个 JSON 对象。`)
  }
}

async function replayWithDepartments() {
  const id = current.value
  submittingDepartments.value = true
  departmentError.value = ''
  try {
    const [crew, ground, capacity] = await Promise.all([
      readDepartmentFile(crewFile.value, '机组'), readDepartmentFile(groundFile.value, '地服'),
      readDepartmentFile(capacityFile.value, '机场容量'),
    ])
    const replay = await request(`${caseUrl(id)}/department-replay`, { crew, ground, capacity })
    cases.value.unshift(replay)
    if (current.value === id) await selectCase(replay.id)
  } catch (failure) {
    if (current.value === id) departmentError.value = failure.message
  } finally {
    submittingDepartments.value = false
  }
}

async function saveReview() {
  const id = current.value
  const plan = reviewPlan.value
  if (!plan) return
  reviewing.value = true
  reviewError.value = ''
  try {
    await request(`${caseUrl(id)}/reviews`, { jobId: plan.jobId, artifactVersion: plan.artifactVersion,
      outcome: outcome.value, reviewer: reviewer.value, note: note.value })
    if (current.value === id) {
      note.value = ''
      await refresh(id)
    }
  } catch (failure) {
    if (current.value === id) reviewError.value = failure.message
  } finally {
    if (current.value === id) reviewing.value = false
  }
}

async function explain() {
  const id = current.value
  explaining.value = true
  explanationError.value = ''
  summary.value = null
  try {
    const result = await request(`${caseUrl(id)}/explanation`, {
      flightReferences: references.value.split(/[\s,，、]+/).filter(Boolean),
    })
    if (current.value === id) summary.value = result
  } catch (failure) {
    if (current.value === id) explanationError.value = failure.message
  } finally {
    if (current.value === id) explaining.value = false
  }
}

onMounted(initialize)
onUnmounted(() => { disposed = true; clearTimeout(poll) })
</script>

<template>
  <div class="workbench">
    <aside class="workbench-nav" aria-label="回放案例">
      <a href="/" class="system-link">← 航班延误预测系统</a>
      <div class="case-nav-head"><span>历史回放</span><button type="button" class="text-button" @click="formOpen = true">新建</button></div>
      <ul v-if="cases.length" class="case-list">
        <li v-for="replay in cases" :key="replay.id">
          <button type="button" :aria-current="current === replay.id ? 'true' : undefined" @click="selectCase(replay.id)">
            <strong>{{ dateLabel(replay.start) }} · {{ replay.airport }}</strong>
            <span>{{ clock(replay.start) }}–{{ fullTime(replay.end, dateLabel(replay.start)) }} · {{ replay.departmentSha256 ? '部门演练 ' : '' }}{{ compactId(replay.id) }}</span>
          </button>
        </li>
      </ul>
      <p v-else-if="!loading" class="muted">暂无回放案例</p>
    </aside>

    <main class="workbench-main">
      <div class="title-row">
        <div><h1>航班恢复工作台</h1>
          <p v-if="caseAirport" class="muted">{{ [caseAirport.name, caseAirport.code, caseAirport.timezone].filter(Boolean).join(' · ') }}</p>
        </div>
        <button type="button" class="primary" :aria-expanded="formOpen" @click="formOpen = !formOpen">{{ formOpen ? '收起表单' : '新建回放' }}</button>
      </div>

      <div v-if="pageError" class="notice" role="alert">{{ pageError }} <button type="button" class="text-button" @click="current ? refresh() : initialize()">重试</button></div>
      <p v-if="loading" class="muted" role="status">正在读取历史回放…</p>

      <section v-if="formOpen" class="panel" aria-labelledby="new-replay">
        <h2 id="new-replay">新建停航回放</h2>
        <form class="fields" @submit.prevent="createCase">
          <label>离港机场<select v-model="airportCode" required><option v-for="airport in airports" :key="airport.code" :value="airport.code">{{ airport.name }} · {{ airport.code }}</option></select></label>
          <label>历史数据日期<select v-model="activeDate" required><option v-if="!dates.length" value="">无可用日期</option><option v-for="date in dates" :key="date">{{ date }}</option></select></label>
          <label>停航开始<input v-model="start" type="time" required /></label>
          <label>恢复离港<input v-model="end" type="time" required aria-describedby="end-hint" /></label>
          <label>最小离港间隔（分钟）<input v-model.number="spacing" type="number" min="1" max="60" placeholder="选填" aria-describedby="spacing-hint" /></label>
          <button class="primary" :disabled="creating || !activeDate || !selectedAirport">{{ creating ? '正在固定输入批次…' : '生成五套方案' }}</button>
        </form>
        <p id="end-hint" class="muted hint"><template v-if="selectedAirport">采用 {{ selectedAirport.timezone }} 当地时间。 </template>结束时间 00:00 表示次日零点。</p>
        <p id="spacing-hint" class="muted hint">留空时最小离港间隔为 1 分钟。新案例的五种策略均受每半小时估算的恢复离港配额限制，配额仅供演练。</p>
        <p v-if="formError" class="error" role="alert">{{ formError }}</p>
      </section>

      <template v-if="view">
        <section class="case-strip" aria-label="案例概况">
          <div><strong>{{ dateLabel(view.replay.start) }}</strong><span>回放日期</span></div>
          <div><strong>{{ clock(view.replay.start) }}–{{ fullTime(view.replay.end, dateLabel(view.replay.start)) }}</strong><span>离港停航窗口</span></div>
          <div><strong>{{ view.affected }} 班</strong><span v-if="view.pendingAtStart != null">停航前积压 {{ view.pendingAtStart }} 班 · 窗口新增 {{ view.affected - view.pendingAtStart }} 班</span><span v-else>受影响离港航班（旧版窗口口径）</span></div>
          <div><strong>{{ confirmed ? '已确认' : '待确认' }}</strong><span><a :href="view.inputUrl" target="_blank" rel="noopener">查看输入证据</a></span></div>
        </section>

        <div class="comparison-grid">
          <section class="panel" aria-labelledby="backlog-title">
            <h2 id="backlog-title">受影响航班积压 <span class="heading-unit">班</span></h2>
            <RecoveryBacklog :key="view.replay.id" :replay="view.replay" :plans="plans" />
          </section>
          <section class="panel" aria-labelledby="compare-title">
            <div class="section-head"><h2 id="compare-title">候选方案对比</h2><button type="button" class="text-button" @click="refresh()">刷新</button></div>
            <p v-if="plans.length > 2" class="muted hint">FIFO 按计划顺序放行可行航班。三种启发式策略分别优先照顾轮转期限最早、当前传播损失最大、再等 30 分钟新增传播损失最大的航班。</p>
            <div class="table-scroll" tabindex="0" role="region" aria-label="各策略指标"><table class="compare-table">
              <thead><tr><th scope="col">指标</th><th v-for="plan in plans" :key="plan.jobId" scope="col">{{ plan.label }}</th></tr></thead>
              <tbody>
                <tr><th scope="row">校验 / 任务</th><td v-for="plan in plans" :key="plan.jobId"><span :class="{ error: plan.error || plan.status === 'failed' || plan.result?.valid === false }">{{ plan.error ? '证据读取失败' : plan.result ? (plan.result.valid ? '通过' : '拦截') : statusNames[plan.status] }}</span></td></tr>
                <tr><th scope="row">调整航班（班）</th><td v-for="plan in plans" :key="plan.jobId">{{ format(plan.result?.metrics.adjusted) }}</td></tr>
                <tr><th scope="row">总调时（分钟）</th><td v-for="plan in plans" :key="plan.jobId">{{ format(plan.result?.metrics.totalShiftMinutes) }}</td></tr>
                <tr v-if="plans.some(p => p.result?.metrics.p95DelayMinutes != null)"><th scope="row">本班延误 P95（分钟）</th><td v-for="plan in plans" :key="plan.jobId">{{ format(plan.result?.metrics.p95DelayMinutes) }}</td></tr>
                <tr v-if="plans.some(p => p.result?.metrics.maximumDelayMinutes != null)"><th scope="row">本班最大延误（分钟）</th><td v-for="plan in plans" :key="plan.jobId">{{ format(plan.result?.metrics.maximumDelayMinutes) }}</td></tr>
                <tr><th scope="row">峰值积压（班）</th><td v-for="plan in plans" :key="plan.jobId">{{ format(plan.result?.metrics.peakBacklog) }}</td></tr>
                <tr v-if="plans.some(p => p.result?.metrics.propagatedMinutes != null)"><th scope="row">预计后续航段延误（分钟）</th><td v-for="plan in plans" :key="plan.jobId">{{ format(plan.result?.metrics.propagatedMinutes) }}</td></tr>
                <tr v-if="plans.some(p => p.result?.metrics.networkDelayMinutes != null)"><th scope="row">本班与后续航段合计（分钟）</th><td v-for="plan in plans" :key="plan.jobId">{{ format(plan.result?.metrics.networkDelayMinutes) }}</td></tr>
                <tr><th scope="row">缺少安排（班）</th><td v-for="plan in plans" :key="plan.jobId">{{ format(plan.result?.metrics.unresolved) }}</td></tr>
                <tr v-if="view.replay.departmentSha256"><th scope="row">部门窗口冲突（班）</th><td v-for="plan in plans" :key="plan.jobId">{{ format(plan.result?.departmentAssessment?.conflicts.length) }}</td></tr>
                <tr><th scope="row">生成耗时（秒）</th><td v-for="plan in plans" :key="plan.jobId">{{ format(plan.result ? plan.result.generationMillis / 1000 : null) }}</td></tr>
              </tbody>
            </table></div>
          </section>
        </div>

        <section class="panel" aria-labelledby="flight-title">
          <div class="section-head"><h2 id="flight-title">逐航班对账 <span class="heading-unit">{{ routes.length }} 班</span></h2>
            <input v-model="filter" type="search" placeholder="航班号、记录编号或目的地" aria-label="筛选受影响航班" />
          </div>
          <p v-if="!completedPlans.length" class="muted">方案生成后显示航班明细。</p>
          <p v-else-if="!routes.length" class="muted">没有符合筛选条件的航班。</p>
          <div v-else class="table-scroll" tabindex="0" role="region" aria-label="逐航班对账表"><table class="flights-table">
            <thead><tr><th scope="col">航班 / 记录编号</th><th scope="col">目的地</th><th scope="col">计划离港</th><th v-for="plan in plans" :key="plan.method" scope="col">{{ plan.label }} 离港 / 调时</th></tr></thead>
            <tbody><tr v-for="flight in (expanded ? routes : routes.slice(0, 8))" :key="flight.flightId">
              <th scope="row"><strong>{{ flight.flightNumber ?? '航班号缺失' }}</strong> <span class="muted flight-id">{{ flight.flightId }}</span></th>
              <td>{{ flight.destination ?? '—' }}</td><td>{{ clock(flight.planned) }}</td>
              <td v-for="{ method } in plans" :key="method">{{ fullTime(flight[method]?.proposed, dateLabel(view.replay.start)) }} <span class="muted" v-if="flight[method]?.shiftMinutes != null">/ {{ format(flight[method].shiftMinutes) }} 分</span></td>
            </tr></tbody>
          </table></div>
          <button v-if="routes.length > 8" type="button" class="text-button table-action" @click="expanded = !expanded">{{ expanded ? '收起明细' : `查看全部 ${routes.length} 班` }}</button>
        </section>

        <div class="comparison-grid lower-grid">
          <section class="panel checks-panel" aria-labelledby="check-title">
            <h2 id="check-title">校验依据与方案版本</h2>
            <p class="muted">天气观测 {{ view.weatherReports }} 份 · 覆盖 {{ view.weatherSlots }} 个时段</p>
            <p v-if="!view.weatherReports" class="error">此日期缺少 {{ view.replay.airport }} 天气观测。</p>
            <p v-if="view.replay.minimumDepartureSpacingMinutes != null" class="muted">最小恢复离港间隔 {{ view.replay.minimumDepartureSpacingMinutes }} 分钟</p>
            <details v-for="plan in plans" :key="plan.jobId" class="plan-details">
              <summary>{{ names[plan.method] }} <span v-if="plan.result" :class="{error: !plan.result.valid}">{{ plan.result.valid ? '通过已评估校验' : `${plan.result.issues.length} 条校验问题` }}</span></summary>
              <p><a :href="`/api/analytics/jobs/${plan.jobId}`" target="_blank" rel="noopener">任务 {{ compactId(plan.jobId) }}</a></p>
              <template v-if="plan.result">
                <p>{{ plan.version }} · {{ plan.result.validatorVersion }}</p>
                <p><a :href="plan.evidenceUrl" target="_blank" rel="noopener">方案证据 {{ compactId(plan.artifactVersion) }}</a> · 未匹配调度 {{ plan.result.metrics.unmatchedScheduleRows }} 条</p>
                <template v-if="plan.result.departmentAssessment">
                  <p class="department-heading">部门离港窗口</p>
                  <ul class="department-list">
                    <li v-for="entry in plan.result.departmentAssessment.coverage" :key="entry.department">
                      <strong>{{ entry.department === 'crew' ? '机组' : '地服' }}</strong>
                      <template v-if="entry.source"> · {{ entry.source }}（{{ entry.version }}{{ entry.provenance === 'synthetic' ? '，合成样例' : '' }}）</template>
                      · 已核对 {{ entry.assessed }} 班，缺输入 {{ entry.missingInput }} 班<span v-if="entry.missingDeparture">，缺离港安排 {{ entry.missingDeparture }} 班</span>
                    </li>
                    <li v-for="conflict in plan.result.departmentAssessment.conflicts" :key="conflict.flightId" class="error">
                      <strong>{{ conflict.flightNumber || conflict.flightId }}</strong>（{{ conflict.flightId }}）的部门窗口无交集。
                      机组 {{ departmentTime(conflict.crew.from, dateLabel(view.replay.start)) }}–{{ departmentTime(conflict.crew.until, dateLabel(view.replay.start)) }}，
                      地服 {{ departmentTime(conflict.ground.from, dateLabel(view.replay.start)) }}–{{ departmentTime(conflict.ground.until, dateLabel(view.replay.start)) }}。
                    </li>
                  </ul>
                </template>
                <template v-if="plan.result.departmentAssessment?.capacity">
                  <p class="department-heading">恢复离港配额</p>
                  <p class="muted">
                    {{ plan.result.departmentAssessment.capacity.source }}（{{ plan.result.departmentAssessment.capacity.version }}{{ plan.result.departmentAssessment.capacity.provenance === 'synthetic' ? '，合成样例' : '' }}）
                    · 已核对 {{ plan.result.departmentAssessment.capacity.assessedDepartures }} 班
                    · 窗口外 {{ plan.result.departmentAssessment.capacity.outsideWindows }} 班
                    · 缺离港安排 {{ plan.result.departmentAssessment.capacity.missingDeparture }} 班
                  </p>
                  <ul class="department-list">
                    <li v-for="window in plan.result.departmentAssessment.capacity.windows" :key="window.from" :class="{ error: window.excess > 0 }">
                      {{ departmentTime(window.from, dateLabel(view.replay.start)) }}–{{ departmentTime(window.until, dateLabel(view.replay.start)) }}
                      · 安排 {{ window.scheduled }} 班 / 配额 {{ window.maxDepartures }} 班<span v-if="window.excess">，超出 {{ window.excess }} 班</span>
                    </li>
                  </ul>
                </template>
                <ul v-if="plan.remainingIssues.length" class="issue-list"><li v-for="(issue, index) in plan.remainingIssues" :key="index">{{ issue.flightNumber || issue.flightId || '调度条目' }}<span v-if="issue.scheduleRow">（第 {{ issue.scheduleRow }} 条）</span> · {{ issue.message }}</li></ul>
                <p class="muted">未评估 · {{ plan.result.unassessedConstraints.join('、') }}</p>
              </template>
              <p v-else class="muted">{{ plan.error ?? plan.statusMessage }}</p>
            </details>
            <details class="plan-details">
              <summary>输入批次与文件指纹</summary>
              <dl class="fingerprints">
                <dt>批次</dt><dd>{{ view.replay.batchId }}</dd>
                <dt>航班</dt><dd>{{ view.replay.flightSha256 }}</dd>
                <dt>天气</dt><dd>{{ view.replay.weatherSha256 }}</dd>
                <dt>机场</dt><dd>{{ view.replay.airportSha256 }}</dd>
                <dt>DQN 模型</dt><dd>{{ view.replay.modelSha256 }}</dd>
                <template v-if="view.replay.departmentSha256">
                  <dt>部门输入</dt><dd>{{ view.replay.departmentSha256 }}</dd>
                </template>
                <template v-if="view.replay.sourceCaseId">
                  <dt>来源案例</dt><dd><a :href="`?view=recovery&case=${view.replay.sourceCaseId}`" @click.prevent="selectCase(view.replay.sourceCaseId)">{{ view.replay.sourceCaseId }}</a></dd>
                </template>
              </dl>
              <button type="button" class="text-button table-action" :disabled="repeating" @click="repeatCase">{{ repeating ? '正在提交回放…' : '按原输入重跑' }}</button>
              <p v-if="repeatError" class="error" role="alert">{{ repeatError }}</p>
            </details>
            <details class="plan-details">
              <summary>机组、地服与机场容量</summary>
              <p v-if="view.replay.departmentSha256"><a :href="`${caseUrl(view.replay.id)}/department-inputs`" target="_blank" rel="noopener">查看本案例的部门输入快照</a></p>
              <p v-else class="muted">本案例未提供部门约束。</p>
              <p class="muted">至少选一份 JSON 文件，以本案例的航班和天气生成新演练。</p>
              <form class="department-form" @submit.prevent="replayWithDepartments">
                <label>机组窗口文件<input type="file" accept=".json,application/json" @change="crewFile = $event.target.files[0] ?? null" /></label>
                <label>地服窗口文件<input type="file" accept=".json,application/json" @change="groundFile = $event.target.files[0] ?? null" /></label>
                <label>机场容量文件<input type="file" accept=".json,application/json" @change="capacityFile = $event.target.files[0] ?? null" /></label>
                <button class="primary" :disabled="submittingDepartments || (!crewFile && !groundFile && !capacityFile)">{{ submittingDepartments ? '正在提交…' : '新建部门演练' }}</button>
              </form>
              <p v-if="departmentError" class="error" role="alert">{{ departmentError }}</p>
            </details>
          </section>

          <section class="panel review-panel" aria-labelledby="review-title">
            <h2 id="review-title">人工审核</h2>
            <p class="muted">确认用于历史回放归档。</p>
            <form v-if="!confirmed && completedPlans.length" class="review-form" @submit.prevent="saveReview">
              <label>候选方案<select v-model="reviewJob" @change="outcome = reviewPlan?.result.valid ? 'confirmed' : 'rejected'"><option v-for="plan in completedPlans" :key="plan.jobId" :value="plan.jobId">{{ names[plan.method] }}</option></select></label>
              <label>审核结论<select v-model="outcome"><option value="confirmed" :disabled="!reviewPlan?.result.valid">确认归档</option><option value="rejected">驳回</option></select></label>
              <label class="wide">审核人<input v-model.trim="reviewer" maxlength="100" required /></label>
              <label class="wide">审核意见<textarea v-model.trim="note" rows="2" required maxlength="2000"></textarea></label>
              <button class="primary wide" :disabled="reviewing || !reviewPlan || !note || !reviewer">{{ reviewing ? '正在保存…' : '保存审核' }}</button>
            </form>
            <p v-else-if="!confirmed" class="muted hint">有方案生成后即可审核。</p>
            <p v-if="reviewError" class="error" role="alert">{{ reviewError }}</p>
            <ol v-if="view.reviews.length" class="reviews"><li v-for="record in view.reviews" :key="record.id">
              <strong>{{ plans.find(plan => plan.jobId === record.jobId)?.label }} · {{ record.outcome === 'confirmed' ? '已确认' : '已驳回' }}</strong> · {{ record.reviewer }} · {{ reviewTime.format(new Date(record.reviewedAt)) }} · <a :href="`${caseUrl(view.replay.id)}/plans/${record.jobId}/${record.artifactVersion}`" target="_blank" rel="noopener">方案 {{ compactId(record.artifactVersion) }}</a>
              <p>{{ record.note }}</p>
            </li></ol>
          </section>
          <section class="panel summary-panel" aria-labelledby="summary-title">
            <h2 id="summary-title">证据摘要</h2>
            <form class="fields summary-fields" @submit.prevent="explain">
              <label>核对航班（可选）<input v-model="references" placeholder="航班号或记录编号，用逗号分隔" maxlength="1000" /></label>
              <button class="primary" :disabled="explaining">{{ explaining ? '正在核对证据…' : '生成比较摘要' }}</button>
            </form>
            <p v-if="explanationError" class="error" role="alert">{{ explanationError }}</p>
            <template v-if="summary">
              <p v-if="summary.status !== 'complete'" class="muted hint" role="status">{{ summary.status === 'tool_error' ? '部分证据读取失败' : '部分证据缺失' }}</p>
              <ul class="findings"><li v-for="(finding, index) in summary.findings" :key="index">{{ finding.text }} <a v-if="finding.evidenceUrl" :href="finding.evidenceUrl" target="_blank" rel="noopener">查看证据</a></li></ul>
            </template>
          </section>
        </div>
      </template>
      <p v-else-if="!loading && current && !pageError" class="muted" role="status">正在读取案例…</p>
    </main>
  </div>
</template>

<style scoped>
.workbench { min-height: 100vh; display: grid; grid-template-columns: 230px minmax(0, 1fr); color: #172636; background: #f5f7fa; font-size: 14px; }
.workbench-nav { border-right: 1px solid #e2e8ef; padding: 30px 16px; }
.system-link { display: block; color: #243b58; font-weight: 600; text-decoration: none; margin-bottom: 25px; }
.case-nav-head, .title-row, .section-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.case-nav-head { padding: 0 6px; color: #435165; }
.case-list { display: grid; gap: 4px; max-height: 66vh; overflow: auto; margin: 6px 0 0; padding: 0; list-style: none; }
.case-list button { display: grid; gap: 3px; width: 100%; padding: 8px; border: 0; border-radius: 6px; text-align: left; color: inherit; }
.case-list button:hover, .case-list button[aria-current] { background: #e5effb; }
.case-list span { color: #435165; font-size: 12px; font-variant-numeric: tabular-nums; }
.workbench-main { display: grid; align-content: start; gap: 14px; max-width: 1500px; width: 100%; padding: 26px 30px 45px; }
h1, h2 { margin: 0; color: inherit; font-weight: 650; }
h1 { font-size: 28px; letter-spacing: -.02em; }
h2 { font-size: 16px; line-height: 1.5; }
p, dl { margin: 0; }
.muted, .heading-unit { color: #435165; }
.heading-unit { font-size: 12px; font-weight: 400; margin-left: 5px; }
.workbench a:not(.system-link), .text-button { color: #22588c; text-decoration: underline; text-underline-offset: 3px; }
.text-button { padding: 4px 0; background: none; border: 0; }
.primary, input, select, textarea { border-radius: 6px; border: 1px solid #c8d3e0; min-height: 36px; padding: 6px 10px; font: inherit; }
input, select, textarea { min-width: 0; background: white; color: inherit; width: 100%; }
.primary { background: #1b2e43; border-color: #1b2e43; color: #fff; white-space: nowrap; font-weight: 600; justify-self: start; }
.primary:hover:not(:disabled) { background: #2d4864; }
.primary:disabled { opacity: .55; cursor: default; }
.workbench :focus-visible { outline: 2px solid #2362a2; outline-offset: 2px; }
.panel, .case-strip { background: #fff; border: 1px solid #e2e8ef; border-radius: 8px; min-width: 0; }
.panel { padding: 13px 15px; }
.panel h2 { margin-bottom: 5px; }
.section-head h2 { margin-bottom: 0; }
.fields { display: flex; flex-wrap: wrap; align-items: end; gap: 10px 14px; margin-top: 8px; }
label { display: grid; align-content: start; gap: 4px; font-size: 13px; color: #435165; }
.summary-fields label { flex: 1 1 200px; }
.hint { margin-top: 7px; font-size: 13px; }
.case-strip { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); }
.case-strip div { padding: 10px 15px; display: grid; gap: 2px; }
.case-strip div + div { border-left: 1px solid #e7ecf2; }
.case-strip strong { font-size: 18px; font-variant-numeric: tabular-nums; }
.case-strip span { color: #435165; font-size: 13px; }
/* Both columns use the same 14px gutter and their combined widths fill the canvas. */
.comparison-grid { display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(310px, 1fr); gap: 14px; }
.comparison-grid:has(.compare-table thead th:nth-child(5)) { grid-template-columns: minmax(0, 1fr); }
.compare-table th:first-child { position: sticky; left: 0; background: white; }
.compare-table { margin-top: 8px; }
.comparison-grid.lower-grid {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  grid-template-areas: 'checks review' 'summary review';
}
.checks-panel { grid-area: checks; }
.summary-panel { grid-area: summary; }
.review-panel { grid-area: review; }
.lower-grid:has(.plan-details[open] .department-list) .review-panel { align-self: start; }
.table-scroll { overflow: auto; }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { white-space: nowrap; padding: 5px 7px; text-align: left; border-bottom: 1px solid #edf0f4; font-size: 13px; }
thead th { font-size: 12px; font-weight: 500; color: #435165; }
tbody th { font-weight: 400; }
tbody tr:last-child > * { border-bottom: 0; }
.compare-table th:not(:first-child), .compare-table td, .flights-table td:nth-child(n+3), .flights-table thead th:nth-child(n+3) { text-align: right; }
.flights-table { min-width: 580px; margin-top: 6px; }
.flights-table th:first-child { position: sticky; left: 0; background: #fff; }
.section-head input { width: min(260px, 52%); }
.flight-id { font-size: 12px; }
.table-action { margin-top: 6px; }
.error { color: #9b2930; }
.notice { padding: 10px 14px; border: 1px solid #e4bdbe; background: #fff; color: #9b2930; }
.plan-details { padding: 7px 0; border-top: 1px solid #e7ecf2; }
.plan-details:first-of-type { margin-top: 8px; }
.plan-details summary { cursor: pointer; font-weight: 600; }
.plan-details summary span { margin-left: 7px; font-weight: 400; font-size: 12px; }
.plan-details p { margin-top: 5px; overflow-wrap: anywhere; }
.department-heading { font-weight: 600; }
.department-list { display: grid; gap: 5px; margin: 6px 0; padding-left: 20px; overflow-wrap: anywhere; }
.department-form { display: grid; gap: 8px; margin-top: 8px; }
.fingerprints { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 4px 10px; margin-top: 8px; font-size: 12px; }
.fingerprints dd { margin: 0; overflow-wrap: anywhere; }
.review-form { display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr); gap: 8px; margin-top: 9px; }
.wide { grid-column: 1 / -1; }
.issue-list, .reviews, .findings { margin: 6px 0; padding-left: 22px; }
.issue-list { max-height: 200px; overflow: auto; }
.reviews li, .findings li { margin-top: 5px; overflow-wrap: anywhere; }
.reviews p { white-space: pre-wrap; }
@media (max-width: 1050px) {
  .workbench { display: block; }
  .workbench-nav { border: 0; border-bottom: 1px solid #e2e8ef; padding: 10px 20px; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 14px; }
  .system-link { margin: 0; }
  .case-nav-head { margin-left: auto; gap: 12px; }
  .case-list { display: flex; flex: 1 0 100%; margin: 0; }
  .case-list button { white-space: nowrap; }
  .workbench-main { padding: 19px 20px 28px; }
}
@media (max-width: 720px) {
  .comparison-grid, .comparison-grid.lower-grid { grid-template-columns: minmax(0, 1fr); }
  .comparison-grid.lower-grid { grid-template-areas: 'checks' 'review' 'summary'; }
  .workbench-main { padding-inline: 16px; }
  .workbench-nav { padding-inline: 16px; }
  h1 { font-size: 22px; }
  .case-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .case-strip div:nth-child(3) { border-left: 0; }
  .case-strip div:nth-child(n+3) { border-top: 1px solid #e7ecf2; }
  .primary, input, select, .workbench-nav button, .text-button { min-height: 44px; }
}
</style>
