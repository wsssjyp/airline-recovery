<!-- src/components/DqngnnResultChart.vue -->
<template>
  <div class="chart-container p-4 bg-gray-50 rounded-lg shadow-md">
    <div v-if="isLoading" class="loading-message">正在加载图表数据...</div>
    <div v-else-if="error" class="error-message">{{ error }}</div>
    <!-- ECharts 图表容器 -->
    <v-chart v-else class="chart" :option="chartOption" autoresize />
  </div>
</template>

<script setup>
import { ref, onMounted, computed } from 'vue';
import { use } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import { LineChart } from 'echarts/charts';
import {
  TitleComponent,
  TooltipComponent,
  LegendComponent,
  GridComponent,
  DataZoomComponent,
  MarkAreaComponent,
} from 'echarts/components';
import VChart from 'vue-echarts';

// 按需引入ECharts组件
use([
  CanvasRenderer,
  LineChart,
  TitleComponent,
  TooltipComponent,
  LegendComponent,
  GridComponent,
  DataZoomComponent,
  MarkAreaComponent,
]);

// --- 状态定义 ---
const isLoading = ref(true);
const error = ref(null);
const chartData = ref([]); // 存储从JSON加载的原始数据

// --- ECharts 配置 ---
const chartOption = computed(() => {
  if (chartData.value.length === 0) {
    return {};
  }

  // 1. 从原始数据中提取各个系列的数据
  const timeSlots = chartData.value.map(item => item.time_slot);
  const plannedTakeoff = chartData.value.map(item => item.planned_takeoff);
  const actualTakeoff = chartData.value.map(item => item.actual_takeoff);
  const aiTakeoff = chartData.value.map(item => item.ai_scheduled_takeoff);
  const actualDelay = chartData.value.map(item => item.actual_cumulative_delay);
  const aiDelay = chartData.value.map(item => item.ai_cumulative_delay);

  // 2. 动态计算延误改善/恶化区域 (核心逻辑)
  const markAreaData = [];
  for (let i = 0; i < timeSlots.length - 1; i++) {
    const isImprovement = aiDelay[i] < actualDelay[i] && aiDelay[i+1] < actualDelay[i+1];
    const isWorsening = aiDelay[i] > actualDelay[i] && aiDelay[i+1] > actualDelay[i+1];

    if (isImprovement) {
      markAreaData.push([
        { xAxis: timeSlots[i], itemStyle: { color: 'rgba(144, 238, 144, 0.3)' } }, // LightGreen
        { xAxis: timeSlots[i+1] }
      ]);
    } else if (isWorsening) {
       markAreaData.push([
        { xAxis: timeSlots[i], itemStyle: { color: 'rgba(255, 182, 193, 0.3)' } }, // LightPink
        { xAxis: timeSlots[i+1] }
      ]);
    }
  }

  // 3. 返回完整的 ECharts Option
  return {
    title: {
      text: 'ZGGG 机场出港流量与累积延误对比',
      left: 'center'
    },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' }
    },
    legend: {
      top: 30,
      data: ['计划起飞', '真实起飞', 'AI调度后起飞', '真实累积延误', 'AI调度后累积延误']
    },
    grid: [
      { top: '15%', left: '10%', right: '8%', height: '35%' }, // 上图表
      { top: '58%', left: '10%', right: '8%', height: '35%' }  // 下图表
    ],
    xAxis: [
      { type: 'category', gridIndex: 0, data: timeSlots, axisLabel: { show: false } },
      { type: 'category', gridIndex: 1, data: timeSlots, axisLabel: { rotate: 45 } }
    ],
    yAxis: [
      { type: 'value', gridIndex: 0, name: '出港流量 (架次/30分钟)', nameLocation: 'middle', nameGap: 50 },
      { type: 'value', gridIndex: 1, name: '时段末累积延误 (架次)', nameLocation: 'middle', nameGap: 50, min: 0 }
    ],
    series: [
      // --- 上图表：出港流量 ---
      {
        name: '计划起飞',
        type: 'line',
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: plannedTakeoff,
        lineStyle: { type: 'dashed', color: 'grey' }
      },
      {
        name: '真实起飞',
        type: 'line',
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: actualTakeoff,
        lineStyle: { color: '#000080' } // Navy
      },
      {
        name: 'AI调度后起飞',
        type: 'line',
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: aiTakeoff,
        smooth: true,
        lineStyle: { width: 3, color: 'green' }
      },
      // --- 下图表：累积延误 ---
      {
        name: '真实累积延误',
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: actualDelay,
        symbol: 'circle',
        lineStyle: { color: '#A52A2A' }, // Brown
        itemStyle: { color: '#A52A2A' },
        // 在这里添加延误改善/恶化区域
        markArea: {
          silent: true,
          data: markAreaData
        }
      },
      {
        name: 'AI调度后累积延误',
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: aiDelay,
        symbol: 'circle',
        lineStyle: { color: 'orange' },
        itemStyle: { color: 'orange' }
      }
    ],
    dataZoom: [
        {
            type: 'slider',
            xAxisIndex: [0, 1], // 控制两个X轴
            start: 0,
            end: 100,
            bottom: 10
        }
    ]
  };
});

// --- 数据获取 ---
onMounted(async () => {
  try {
    // 确保文件在 public 目录下
    const response = await fetch('/advanced_comparison.json');
    if (!response.ok) {
      throw new Error(`HTTP error! status: ${response.status}`);
    }
    const data = await response.json();
    chartData.value = data;
  } catch (e) {
    console.error("无法加载图表数据:", e);
    error.value = "无法加载图表数据，请确保文件存在且格式正确。";
  } finally {
    isLoading.value = false;
  }
});
</script>

<style scoped>
.chart-container {
  width: 100%;
  height: 800px; /* 您可以根据需要调整高度 */
  display: flex;
  justify-content: center;
  align-items: center;
}
.chart {
  width: 100%;
  height: 100%;
}
.loading-message, .error-message {
  font-size: 1.2rem;
  color: #555;
}
.error-message {
  color: red;
}
</style>