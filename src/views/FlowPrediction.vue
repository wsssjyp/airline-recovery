<!-- FlowPrediction.vue (Final Integrated Version) -->
<template>
  <div class="relative z-10 bg-white min-h-[calc(100vh-12rem)] p-6 rounded-xl shadow-lg font-sans">
    
    <!-- User-facing error message display -->
    <div v-if="errorState" class="p-4 mb-4 bg-red-100 text-red-700 rounded-lg">
      <strong>错误:</strong> {{ errorState }}
    </div>

    <!-- 顶部工具栏 -->
    <Toolbar
      v-if="availableDates.length"
      v-model:dateInput="dateInput"
      :availableDates="availableDates"
      :selectedDates="selectedDates"
      :activeDate="activeDate"
      @add-date="addDate"
      @set-active="setActiveDate"
      @remove-date="removeDate"
    />

    <!-- 主布局 -->
    <div class="grid grid-cols-1 lg:grid-cols-3 gap-6 mt-4">
      <FlowTable
        class="col-span-1 max-h-[60vh] overflow-y-auto"
        :active-date="activeDate"
        :per-date-data="perDateData"
      />

      <div class="col-span-2 space-y-6">
        <SingleFlowChart
          :active-date="activeDate"
          :per-date-data="perDateData"
          :hours="hours"
        />
      </div>
    </div>

    <StopHoursSelector
      :hours="hours"
      v-model:selectedStops="selectedStops"
      :active-date="activeDate"
      :per-date-data="perDateData"
      @apply-stops="applyStops"
      @reset-stops="resetStops"
    />

    <BacklogChart
      class="mt-6"
      :active-date="activeDate"
      :backlog-data="activeDate ? perDateData[activeDate] : null"
      :hours="hours"
    />
    
    <!-- 2. 将新的评估图表查看器组件添加到模板中 -->
    <!-- 它被放置在底部，并接收 activeDate 作为 prop -->
    <EvaluationChartViewer 
      class="mt-8"
      :active-date="activeDate" 
    />

  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import Toolbar from '/src/components/flowprediction/ToolBar.vue'
import FlowTable from '/src/components/flowprediction/FlowTable.vue'
import SingleFlowChart from '/src/components/flowprediction/SingleFlowChart.vue'
import StopHoursSelector from '/src/components/flowprediction/StopHoursSelector.vue'
import BacklogChart from '/src/components/flowprediction/BacklogChart.vue'
// 1. 导入新的评估图表查看器组件
import EvaluationChartViewer from '/src/components/flowprediction/EvaluationChartViewer.vue'

// ---- 状态 ----
const hours = Array.from({ length: 16 }, (_, i) => i + 8) // 8-23
const dateInput = ref('')
const selectedDates = ref([])
const activeDate = ref('')
const perDateData = reactive({})
const selectedStops = ref([])
const availableDates = ref([])
const isRecalculating = ref(false)
const errorState = ref(null) // 用于面向用户的错误提示

// ---------------- 初始化与数据获取 ----------------
onMounted(async () => {
  await initializeAvailableDates();
});

async function initializeAvailableDates() {
  errorState.value = null;
  try {
    const res = await fetch('/date_list.json');
    if (!res.ok) throw new Error('无法获取可选日期列表');
    const data = await res.json();

    if (!data.date_list || data.date_list.length === 0) {
      throw new Error('日期列表为空');
    }

    availableDates.value = data.date_list;

    // 设置默认选项
    const initialDate = availableDates.value[1] || availableDates.value[0] || '';
    if (initialDate) {
      dateInput.value = initialDate;
      addDate(initialDate); // 添加日期将自动触发数据加载
    }
  } catch (err) {
    console.error('初始化日期列表失败:', err);
    errorState.value = `错误: ${err.message}`;
  }
}

// ---- 数据加载核心逻辑 ----

// 为给定的日期列表加载所有相关数据
async function loadDataForDates(datesToLoad) {
  errorState.value = null;
  try {
    // 并发获取所有数据源
    const [allJsonData, forecast, ...backlogResults] = await Promise.all([
      fetchAllJson(),
      fetch('/STGMAGNet/backlog.json').then(res => res.ok ? res.json() : null).catch(() => null),
      ...datesToLoad.map(date => fetchBacklogJson(date))
    ]);

    // 处理并合并数据
    processAllJson(allJsonData, datesToLoad, forecast?.days);
    processBacklogJson(backlogResults);

  } catch (err) {
    console.error('数据加载期间失败:', err);
    errorState.value = `加载预测数据失败: ${err.message}`;
  }
}

async function fetchAllJson() {
  const res = await fetch('/STGMAGNet/all.json');
  if (res.status === 404) return [];
  if (!res.ok) throw new Error('无法加载 all.json');
  return res.json();
}

async function fetchBacklogJson(date) {
  try {
    const res = await fetch(`/backlog/${date}_merged_df.json`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    return { date, data };
  } catch (err) {
    console.warn(`加载 ${date} 的积压数据失败`);
    return { date, error: true }; // 即使失败也返回，以便处理
  }
}

function processAllJson(jsonData, dateList, days) {
  dateList.forEach((dateKey) => {
    // 找到当前日期在原始date_list.json中的索引
    const originalDateList = [...availableDates.value]; // 创建副本
    const dayIndex = originalDateList.indexOf(dateKey);
    if (dayIndex <= 0) return; // 首日用作预测历史窗口

    const dataIndex = (dayIndex - 1) * 3;
    const actualObj = jsonData[dataIndex];
    const predictObj = jsonData[dataIndex + 1];
    const deviationObj = jsonData[dataIndex + 2];
    if (!actualObj || !predictObj || !deviationObj) return;

    const plan = [], actual = [], predict = [], deviation = [];
    for (let h = 8; h <= 23; h++) {
      const key = `Day${dayIndex}_Hour${h.toString().padStart(2, '0')}`;
      plan.push(days?.[dateKey]?.planned_departures?.[key.split('_')[1]] ?? null);
      actual.push(actualObj[key] ?? 0);
      predict.push(Math.round(predictObj[key] ?? 0));
      deviation.push(`${((deviationObj[key] ?? 0) * 100).toFixed(2)}%`);
    }
    // 使用扩展运算符合并数据，而不是覆盖
    perDateData[dateKey] = { ...perDateData[dateKey], plan, actual, predict, deviation };
  });
}

function processBacklogJson(backlogResults) {
  backlogResults.forEach(result => {
    const { date: dateKey, data: rawData, error } = result;
    if (error) {
      perDateData[dateKey] = { ...perDateData[dateKey], backlogActual: null, backlogPredict: null };
      return;
    }

    const backlogActual = [], backlogPredict = [];
    for (let h = 8; h <= 23; h++) {
      // A backlog is a stock at a point in time. Adding adjacent samples double-counts flights.
      const stamp = `${dateKey} ${h.toString().padStart(2, '0')}:00:00`;
      backlogActual.push(rawData.real_dep_delay[stamp] ?? null);
      backlogPredict.push(rawData.AI_dep_delay[stamp] ?? null);
    }
    // 合并积压数据
    perDateData[dateKey] = { ...perDateData[dateKey], backlogActual, backlogPredict };
  });
}


// ---------------- 日期与停机事件处理器 ----------------

async function addDate(date) {
  if (!date || !availableDates.value.includes(date)) {
    alert('请选择一个有效日期');
    return;
  }
  if (!selectedDates.value.includes(date)) {
    selectedDates.value.push(date);
    await loadDataForDates([date]); // 仅加载新添加日期的数据
  }
  activeDate.value = date;
}

function setActiveDate(date) {
  activeDate.value = date;
}

function removeDate(date) {
  selectedDates.value = selectedDates.value.filter(d => d !== date);
  if (activeDate.value === date) {
    activeDate.value = selectedDates.value[0] || '';
  }
}

async function applyStops() {
  if (isRecalculating.value) return;
  if (!activeDate.value || selectedStops.value.length === 0) {
    alert('请选择一个激活日期并至少选择一个停机时段');
    return;
  }

  const startHour = Math.min(...selectedStops.value);
  const endHour = Math.max(...selectedStops.value) + 1;
  const one = `${activeDate.value} ${String(startHour).padStart(2, '0')}:00:00`;
  const two = `${activeDate.value} ${String(endHour).padStart(2, '0')}:00:00`;

  console.log(`正在为 ${activeDate.value} 应用停机时段...`);
  isRecalculating.value = true; // <-- 1. 开始时，显示加载状态
  errorState.value = null;

  try {
    const response = await fetch('/api/apply-stops', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ one, two }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.message || '无法提交停航任务');
    alert(`${result.message}。计算完成后可点击【生成评估图表】查看结果。`);
    
  } catch (err) {
    console.error('应用停机失败:', err);
    errorState.value = `应用停机时出错: ${err.message}`;
    alert(`错误: ${err.message}`);
  } finally {
    isRecalculating.value = false;
  }
}

function resetStops() {
  selectedStops.value = [];
  console.log("停机时段已重置。");
}
</script>
