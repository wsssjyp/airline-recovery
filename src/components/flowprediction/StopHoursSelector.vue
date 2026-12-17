<!-- src/components/flowprediction/StopHoursSelector.vue -->
<template>
  <div class="stop-selector mt-6 p-4 border-t">
    <h3 class="font-semibold mb-2">选择停止起降时段（点击切换）</h3>
    <div class="flex flex-wrap gap-2 mb-4">
      <button
        v-for="h in hours"
        :key="h"
        @click="toggleStopHour(h)"
        class="px-3 py-1 rounded-md border"
        :class="selectedStops.includes(h) ? 'bg-red-500 text-white border-red-500' : 'bg-white hover:bg-gray-100'"
      >
        {{ h }}:00
      </button>
    </div>
    <div class="flex items-center gap-4">
      <button @click="emit('applyStops')" class="px-4 py-2 bg-red-600 text-white rounded-md hover:bg-red-700">
        停止起降并重算
      </button>
      <button @click="emit('resetStops')" class="px-4 py-2 bg-gray-200 text-black rounded-md hover:bg-gray-300">
        清除停止时段
      </button>
    </div>
     <p class="text-xs text-gray-500 mt-2">
      提示：停止时段内流量置零，模拟积压增加。点击“停止起降并重算”将向后端发送请求。
    </p>
  </div>
</template>

<script setup>
const props = defineProps({
  hours: { type: Array, required: true },
  selectedStops: { type: Array, required: true } // for v-model
});

const emit = defineEmits(['applyStops', 'resetStops', 'update:selectedStops']);

const toggleStopHour = (hour) => {
  const newSelection = [...props.selectedStops];
  const index = newSelection.indexOf(hour);
  if (index > -1) {
    newSelection.splice(index, 1); // Remove if exists
  } else {
    newSelection.push(hour); // Add if not
  }
  emit('update:selectedStops', newSelection.sort((a, b) => a - b));
};
</script>