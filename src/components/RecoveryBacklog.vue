<script setup>
import { computed, ref } from 'vue'

const props = defineProps({ replay: Object, plans: Array })
const focus = ref('')
const width = 700
const left = 32
const right = 18
const top = 15
const bottom = 128
const time = value => Date.parse(`${value}Z`)

const chart = computed(() => {
  const first = time(props.replay.start)
  const reopen = time(props.replay.end)
  const available = props.plans.filter(plan => plan.result)
  const last = Math.max(reopen + 30 * 60_000, ...available.map(plan => time(plan.result.backlog.at(-1).at)))
  const peak = Math.max(1, ...available.map(plan => plan.result.metrics.peakBacklog))
  const gridMax = Math.ceil(peak / 3) * 3
  const x = stamp => left + (stamp - first) / (last - first) * (width - left - right)
  const y = value => bottom - value / gridMax * (bottom - top)
  const ticks = [{ stamp: first, anchor: 'start' }, { stamp: reopen, anchor: 'middle' }, { stamp: last, anchor: 'end' }]
    .filter(({ stamp }) => stamp !== reopen || (x(reopen) - left > 68 && x(last) - x(reopen) > 68))
    .map(({ stamp, anchor }) => ({ x: x(stamp), anchor, label: new Date(stamp).toISOString().slice(11, 16) }))
  const series = available.map(plan => {
    let path = `M ${left} ${bottom}`
    for (const point of plan.result.backlog) {
      const next = x(time(point.at))
      path += ` H ${next} V ${y(point.pending)}`
    }
    path += ` H ${x(last)}`
    return { method: plan.method, valid: plan.result.valid, path }
  })
  return { grid: [0, gridMax / 3, 2 * gridMax / 3, gridMax].map(value => ({ value, y: y(value) })),
    reopen: x(reopen), ticks, series }
})
</script>

<template>
  <div class="queue-chart">
    <div class="queue-legend">
      <span><i class="closure-mark"></i>停航窗口</span>
      <button v-for="plan in plans" :key="plan.method" type="button" :disabled="!plan.result"
        :aria-pressed="focus === plan.method" @click="focus = focus === plan.method ? '' : plan.method">
        <i class="line-mark" :class="plan.method"></i>{{ plan.label }}
      </button>
    </div>
    <svg :viewBox="`0 0 ${width} 156`" role="img" aria-label="受影响航班待放行量随时间变化，横轴为北京时间，纵轴为航班数">
      <rect :x="left" :y="top" :width="chart.reopen - left" :height="bottom - top" class="closure-mark" />
      <g v-for="tick in chart.grid" :key="tick.value">
        <line :x1="left" :x2="width - right" :y1="tick.y" :y2="tick.y" class="grid-line" />
        <text :x="left - 8" :y="tick.y + 4" text-anchor="end">{{ tick.value }}</text>
      </g>
      <path v-for="line in chart.series" v-show="!focus || focus === line.method" :key="line.method" :d="line.path" :class="[line.method, { blocked: !line.valid }]" />
      <text v-for="tick in chart.ticks" :key="tick.x" :x="tick.x" y="150" :text-anchor="tick.anchor">{{ tick.label }}</text>
    </svg>
    <p v-if="chart.series.length > 1" class="queue-note">相同放行时刻的曲线会重叠。点击图例单独查看，再次点击显示全部。</p>
    <p v-if="chart.series.some(line => !line.valid)" class="queue-note">虚线表示校验拦截的方案。缺少离港安排的航班持续计入积压。</p>
    <p v-else-if="!chart.series.length" class="queue-note">方案生成后显示待放行量。</p>
  </div>
</template>

<style scoped>
.queue-chart { min-width: 0; }
.queue-legend { display: flex; gap: 16px; flex-wrap: wrap; color: #435165; font-size: 13px; }
.queue-legend button { border: 0; background: none; color: inherit; padding: 4px; font: inherit; cursor: pointer; }
.queue-legend button[aria-pressed=true] { background: #e5effb; border-radius: 4px; }
.queue-legend button:disabled { opacity: .55; }
.queue-legend button, .queue-legend span { display: inline-flex; align-items: center; gap: 6px; }
.queue-legend i { display: inline-block; width: 15px; }
.closure-mark { fill: #e5effb; background: #e5effb; }
i.closure-mark { height: 9px; }
.line-mark { border-top: 2px solid; }
.dqn { stroke: #2362a2; color: #2362a2; }
.edd { stroke: #ab6508; color: #ab6508; }
.max_propagation { stroke: #7850ab; color: #7850ab; }
.marginal { stroke: #087b68; color: #087b68; }
.fifo { stroke: #536378; color: #536378; }
svg { width: 100%; display: block; margin-top: 8px; }
text { fill: #47566a; font-size: 13px; font-variant-numeric: tabular-nums; }
.grid-line { stroke: #dae0e9; stroke-width: 1px; }
path { fill: none; stroke-width: 2px; vector-effect: non-scaling-stroke; }
path.blocked { stroke-dasharray: 4 3; }
.queue-note { margin-top: 5px; color: #435165; font-size: 13px; }
@media (max-width: 1150px) {
  text { font-size: 23px; }
  .queue-legend { gap: 10px; }
}
</style>
