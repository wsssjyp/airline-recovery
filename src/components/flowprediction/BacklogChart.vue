<!-- src/components/flowprediction/BacklogChart.vue -->
<template>
  <div class="chart-container h-96 bg-white p-4 rounded-lg border">
    <h3 class="text-lg font-semibold mb-2">
      单日积压对比（预测积压 vs 实际积压） — {{ activeDate || '无' }}
    </h3>
    <v-chart class="w-full h-full" :option="chartOption" autoresize />
  </div>
</template>

<script setup>
import { computed } from 'vue';
import { use } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import { LineChart } from 'echarts/charts';
import { TitleComponent, TooltipComponent, LegendComponent, GridComponent } from 'echarts/components';
import VChart from 'vue-echarts';

use([CanvasRenderer, LineChart, TitleComponent, TooltipComponent, LegendComponent, GridComponent]);

const props = defineProps({
  activeDate: String,
  backlogData: Object, // Renamed for clarity from parent
  hours: Array
});

const chartOption = computed(() => {
  const data = props.backlogData;
  if (!data?.backlogActual) return { title: { text: '无积压数据可显示' } };

  return {
    tooltip: { trigger: 'axis' },
    legend: { data: ['历史积压', '调度模拟积压'] },
    xAxis: { type: 'category', data: props.hours.map(h => `${h}:00`) },
    yAxis: { type: 'value', name: '待离港 (班)' },
    series: [
      { name: '历史积压', type: 'line', data: data.backlogActual, smooth: true, areaStyle: {}, lineStyle: { color: '#c23531' } },
      { name: '调度模拟积压', type: 'line', data: data.backlogPredict, smooth: true, areaStyle: {}, lineStyle: { color: '#ffc107' } }
    ]
  };
});
</script>