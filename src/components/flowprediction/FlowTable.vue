<!-- src/components/flowprediction/FlowTable.vue -->
<template>
  <div class="flow-table-container border rounded-lg shadow-sm bg-white">
    <h3 class="text-lg font-semibold p-4 border-b">
      小时流量详情 — {{ activeDate || '请选择日期' }}
    </h3>
    <table class="w-full text-sm text-left">
      <thead class="bg-gray-50">
        <tr>
          <th class="p-3">时间</th>
          <th class="p-3">实际流量</th>
          <th class="p-3">预测流量</th>
          <th class="p-3">偏差</th>
        </tr>
      </thead>
      <tbody>
        <tr v-if="!tableData.length">
          <td colspan="4" class="p-4 text-center text-gray-500">没有可显示的数据</td>
        </tr>
        <tr v-for="(row, index) in tableData" :key="index" class="border-b last:border-b-0">
          <td class="p-3 font-mono">{{ row.hour }}:00</td>
          <td class="p-3 font-mono">{{ row.actual }}</td>
          <td class="p-3 font-mono">{{ row.predict }}</td>
          <td class="p-3 font-mono">{{ row.deviation }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<script setup>
import { computed } from 'vue';

const props = defineProps({
  activeDate: { type: String, required: true },
  perDateData: { type: Object, required: true }
});

// Computed property to transform raw data into a table-friendly format
const tableData = computed(() => {
  const data = props.perDateData[props.activeDate];
  if (!data || !data.plan) {
    return [];
  }

  // Assumes hours are 8-23
  return Array.from({ length: 16 }, (_, i) => {
    const hour = i + 8;
    return {
      hour: hour,
      actual: data.actual[i] ?? 'N/A',
      predict: data.predict[i] ?? 'N/A',
      deviation: data.deviation[i] ?? 'N/A',
    };
  });
});
</script>