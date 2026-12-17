<template>
  <div class="card">
    <div class="flex items-center justify-between mb-4">
      <div class="large-title">积压时段（小时级）</div>
      <div class="text-sm text-slate-500">场景：可指定停降时段重算</div>
    </div>
    <canvas ref="c" style="height:340px"></canvas>
  </div>
</template>

<script setup>
import { ref, watch, onMounted } from 'vue'
import Chart from 'chart.js/auto'
const props = defineProps({
  labels: Array,
  pred: Array,
  actual: Array,
  scenario: Array
})
let inst = null
const c = ref(null)

onMounted(()=> render())

watch(()=>[props.labels, props.pred, props.actual, props.scenario], ()=> render())

function render(){
  if (!c.value) return
  if (inst) inst.destroy()
  const ctx = c.value.getContext('2d')
  inst = new Chart(ctx, {
    type:'line',
    data:{
      labels: props.labels,
      datasets:[
        { label:'预测积压', data: props.pred, borderColor:'#0066ff', tension:0.2, fill:false },
        { label:'实际积压', data: props.actual, borderColor:'#ff2d55', tension:0.2, fill:false },
        { label:'场景积压', data: props.scenario, borderColor:'#8b5cf6', tension:0.2, fill:false }
      ]
    },
    options: { responsive:true, maintainAspectRatio:false, interaction:{mode:'index', intersect:false} }
  })
}
</script>
