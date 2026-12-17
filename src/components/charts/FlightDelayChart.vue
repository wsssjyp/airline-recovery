<template>
  <div class="card">
    <div class="flex items-center justify-between mb-4">
      <div class="large-title">07:00 - 23:00 流量对比</div>
      <div class="text-sm text-slate-500">交互：鼠标悬浮 / 缩放</div>
    </div>
    <canvas ref="canvas" style="height:340px"></canvas>
  </div>
</template>

<script setup>
import { ref, onMounted, watch } from 'vue'
import Chart from 'chart.js/auto'
import zoomPlugin from 'chartjs-plugin-zoom'
Chart.register(zoomPlugin)

const props = defineProps({
  labels: { type: Array, default: ()=>[] },
  planned: { type: Array, default: ()=>[] },
  actual: { type: Array, default: ()=>[] },
  predicted: { type: Array, default: ()=>[] }
})

const canvas = ref(null)
let inst = null

onMounted(()=>{
  renderChart()
})

watch(()=>[props.labels, props.planned, props.actual, props.predicted], ()=> {
  renderChart()
})

function renderChart(){
  if (!canvas.value) return
  if (inst) inst.destroy()
  const ctx = canvas.value.getContext('2d')
  inst = new Chart(ctx, {
    type:'bar',
    data:{
      labels: props.labels,
      datasets:[
        { label:'计划', data: props.planned, backgroundColor: gradient(ctx, '#00b4ff', '#0066ff') },
        { label:'实际', data: props.actual, backgroundColor: gradient(ctx, '#34d399', '#059669') },
        { label:'预测', data: props.predicted, type:'line', borderColor:'#ff8a00', tension:0.2, pointRadius:4 }
      ]
    },
    options:{
      responsive:true, maintainAspectRatio:false,
      interaction:{ mode:'index', intersect:false },
      plugins:{
        zoom:{
          pan:{ enabled:true, mode:'x' },
          zoom:{ wheel:{ enabled:true }, pinch:{ enabled:true }, mode:'x' }
        }
      },
      scales:{
        x:{ stacked:true },
        y:{ beginAtZero:true }
      }
    }
  })
}

function gradient(ctx, c1, c2){
  const g = ctx.createLinearGradient(0,0,0,300)
  g.addColorStop(0, c1)
  g.addColorStop(1, c2)
  return g
}
</script>

<style scoped>
.large-title { font-weight:700; }
</style>
