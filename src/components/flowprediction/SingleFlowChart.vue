<!-- src/components/flowprediction/SingleFlowChart.vue -->
<template>
  <div class="chart-container h-96 bg-white p-4 rounded-lg border">
     <h3 class="text-lg font-semibold mb-2">
      单日流量对比 — {{ activeDate || '无' }}
    </h3>
    <v-chart class="w-full h-full" :option="chartOption" autoresize />
  </div>
</template>

<script setup>
import { computed } from 'vue';
import { use } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import { LineChart, BarChart } from 'echarts/charts';
import { TitleComponent, TooltipComponent, LegendComponent, GridComponent } from 'echarts/components';
import VChart from 'vue-echarts';

use([CanvasRenderer, LineChart, BarChart, TitleComponent, TooltipComponent, LegendComponent, GridComponent]);

const props = defineProps({
  activeDate: String,
  perDateData: Object,
  hours: Array
});

const chartOption = computed(() => {
  const data = props.perDateData[props.activeDate];
  if (!data) return { title: { text: '请选择日期以查看图表' } };

  return {
    tooltip: { trigger: 'axis' },
    legend: { data: ['计划流量', '实际流量', '预测流量'] },
    xAxis: { type: 'category', data: props.hours.map(h => `${h}:00`) },
    yAxis: { type: 'value', name: '流量 (架次)' },
    series: [
      { name: '计划流量', type: 'bar', data: data.plan, itemStyle: { color: '#d3d3d3' } },
      { name: '实际流量', type: 'line', data: data.actual, smooth: true, lineStyle: { color: '#5470C6', width: 3 } },
      { name: '预测流量', type: 'line', data: data.predict, smooth: true, lineStyle: { color: '#91CC75', width: 3 } }
    ]
  };
});
</script>