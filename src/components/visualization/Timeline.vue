<template>
  <div class="timeline-section relative">
    <div class="timeline-header flex items-center gap-6 py-3">

      <!-- 日期选择按钮 -->
      <div class="relative" ref="dateSelectorRef">
        <button
          @click="toggleDateSelector"
          class="flex items-center justify-center bg-blue-600 text-white px-5 py-2 rounded-full shadow-md hover:bg-blue-700 transition select-none whitespace-nowrap"
        >
          {{ selectedDate ? formatDateFull(selectedDate) : '选择日期' }}
          <svg
            class="w-4 h-4 ml-2"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            viewBox="0 0 24 24"
            xmlns="http://www.w3.org/2000/svg"
            :class="{'rotate-180': showDateSelector, 'rotate-0': !showDateSelector}"
            style="transition: transform 0.3s;"
          >
            <path stroke-linecap="round" stroke-linejoin="round" d="M19 9l-7 7-7-7"></path>
          </svg>
        </button>

        <!-- 日期下拉选择面板 -->
        <div
          v-if="showDateSelector"
          class="absolute top-full mt-2 max-h-60 w-56 bg-white border border-gray-300 rounded-lg shadow-lg overflow-auto z-50"
        >
          <ul>
            <li
              v-for="date in availableDates"
              :key="date"
              @click="selectDate(date)"
              class="px-4 py-2 cursor-pointer hover:bg-blue-100 transition"
              :class="selectedDate === date ? 'bg-blue-200 font-semibold' : ''"
            >
              {{ formatDateFull(date) }}
            </li>
          </ul>
        </div>
      </div>

      <!-- 时间轴（小时节点） -->
      <div class="relative flex items-center ml-2 flex-1 select-none px-6" style="height: 50px; min-width: 300px;">
        <div
          v-for="(hour, index) in hours"
          :key="hour"
          class="absolute top-1/2 flex items-center justify-center cursor-pointer"
          :style="{ left: `calc(${(index / (hours.length - 1)) * 100}% )`, transform: 'translate(-50%, -50%)' }"
          @click="selectHour(hour)"
          :title="hour + ':00'"
        >
          <div
            class="w-11 h-11 rounded-full border-2 flex items-center justify-center transition duration-300"
            :class="selectedHour === hour
              ? 'bg-blue-600 border-blue-600 text-white scale-110 shadow-md'
              : 'bg-white border-gray-400 text-gray-700 hover:bg-gray-200'">
            <span class="text-sm font-bold">{{ hour }}</span>
          </div>
        </div>
      </div>

    </div>
  </div>
</template>

<script setup>
import { ref, watch, onMounted, onBeforeUnmount } from 'vue';

const props = defineProps({
  selectedHour: { type: Number, default: 7 },
  selectedDate: { type: String, default: '' },
  availableDates: { type: Array, default: () => [] },
});
const emit = defineEmits(['hourSelected', 'dateSelected']);

const hours = Array.from({ length: 17 }, (_, i) => 7 + i);
const showDateSelector = ref(false);
const dateSelectorRef = ref(null);

// 内部状态绑定父组件 props
const selectedDate = ref(props.selectedDate || '');
watch(() => props.selectedDate, (val) => selectedDate.value = val);

// 点击选择小时
const selectHour = (hour) => {
  emit('hourSelected', hour);
};

// 点击选择日期
const selectDate = (date) => {
  selectedDate.value = date;
  emit('dateSelected', date);
  showDateSelector.value = false;
};

// 切换日期选择面板
const toggleDateSelector = () => {
  showDateSelector.value = !showDateSelector.value;
};

// 格式化日期显示
const formatDateFull = (dateStr) => {
  const d = new Date(dateStr);
  return `${d.getFullYear()}/${(d.getMonth() + 1).toString().padStart(2,'0')}/${d.getDate().toString().padStart(2,'0')}`;
};

// 点击面板外关闭日期选择
function onClickOutside(event) {
  if (dateSelectorRef.value && !dateSelectorRef.value.contains(event.target)) {
    showDateSelector.value = false;
  }
}

onMounted(() => {
  document.addEventListener('click', onClickOutside);

  // 初始化默认日期为 availableDates 第一个
  if (!selectedDate.value && props.availableDates.length > 0) {
    selectDate(props.availableDates[0]);
  }
});
onBeforeUnmount(() => {
  document.removeEventListener('click', onClickOutside);
});
</script>

<style scoped>
.timeline-section {
  min-height: 80px;
}
button {
  user-select: none;
}
</style>
