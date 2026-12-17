<template>
  <div class="date-picker bg-white rounded-xl p-5 shadow-inner border border-blue-100 w-full lg:w-72 select-none">
    <h3 class="text-lg font-semibold text-blue-700 mb-4 select-none">选择日期</h3>

    <!-- 月份切换头部 -->
    <div class="flex items-center justify-between mb-4">
      <button @click="prevMonth" class="text-blue-600 hover:text-blue-800 px-3 py-1 rounded focus:outline-none select-none" aria-label="上个月">
        ‹
      </button>
      <div class="font-medium text-gray-700 select-none">
        {{ year }} 年 {{ month + 1 }} 月
      </div>
      <button @click="nextMonth" class="text-blue-600 hover:text-blue-800 px-3 py-1 rounded focus:outline-none select-none" aria-label="下个月">
        ›
      </button>
    </div>

    <!-- 星期标题 -->
    <div class="grid grid-cols-7 text-center text-sm font-semibold text-gray-500 select-none mb-1">
      <div>日</div><div>一</div><div>二</div><div>三</div><div>四</div><div>五</div><div>六</div>
    </div>

    <!-- 日期格子 -->
    <div class="grid grid-cols-7 gap-1">
      <!-- 空白占位 -->
      <div v-for="n in startDayOfWeek" :key="'empty-' + n"></div>

      <!-- 日期按钮 -->
      <button
        v-for="day in daysInMonth"
        :key="day"
        @click="selectDate(day)"
        :disabled="!isDateAvailable(year, month, day)"
        :class="[
          'py-2 rounded-lg cursor-pointer focus:outline-none relative overflow-hidden select-none transition',
          isSelected(year, month, day) ? 'bg-blue-600 text-white shadow-lg' : '',
          !isDateAvailable(year, month, day) ? 'text-gray-300 cursor-not-allowed bg-transparent' : 'hover:bg-blue-100'
        ]"
        type="button"
      >
        {{ day }}

        <!-- 波纹容器（点击动画） -->
        <span class="ripple" />
      </button>
    </div>

    <!-- 确认按钮 -->
    <button
      @click="confirmDate"
      class="mt-5 w-full bg-blue-600 text-white font-semibold py-2 rounded shadow-md select-none transition-transform duration-150 ease-in-out
             hover:brightness-110 hover:scale-105
             active:scale-95 active:brightness-90
             disabled:bg-gray-300 disabled:cursor-not-allowed"
      :disabled="!localSelectedDate"
      type="button"
    >
      确认选择
    </button>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue';

const props = defineProps({
  selectedDate: String,
  availableDates: {
    type: Array,
    default: () => []
  }
});
const emit = defineEmits(['dateSelected']);

const localSelectedDate = ref('');

watch(() => props.selectedDate, val => {
  localSelectedDate.value = val || '';
}, { immediate: true });

const initialDate = computed(() => {
  if (localSelectedDate.value) return new Date(localSelectedDate.value);
  if (props.availableDates.length > 0) return new Date(props.availableDates[0]);
  return new Date();
});

const year = ref(initialDate.value.getFullYear());
const month = ref(initialDate.value.getMonth());

// 监听localSelectedDate变化，更新年月显示
watch(localSelectedDate, (newDate) => {
  if (!newDate) return;
  const d = new Date(newDate);
  year.value = d.getFullYear();
  month.value = d.getMonth();
});

const daysInMonth = computed(() => {
  return new Date(year.value, month.value + 1, 0).getDate();
});

const startDayOfWeek = computed(() => {
  return new Date(year.value, month.value, 1).getDay();
});

function isDateAvailable(y, m, d) {
  const dateStr = `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
  return props.availableDates.includes(dateStr);
}

function isSelected(y, m, d) {
  const dateStr = `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
  return localSelectedDate.value === dateStr;
}

function selectDate(day) {
  if (!isDateAvailable(year.value, month.value, day)) return;
  localSelectedDate.value = `${year.value}-${String(month.value + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

function prevMonth() {
  if (month.value === 0) {
    year.value -= 1;
    month.value = 11;
  } else {
    month.value -= 1;
  }
}

function nextMonth() {
  if (month.value === 11) {
    year.value += 1;
    month.value = 0;
  } else {
    month.value += 1;
  }
}

function confirmDate() {
  if (localSelectedDate.value && props.availableDates.includes(localSelectedDate.value)) {
    emit('dateSelected', localSelectedDate.value);
  } else {
    alert('请选择有效日期');
  }
}
</script>

<style scoped>
/* 禁用按钮无焦点框 */
button:disabled {
  outline: none;
}

/* 日期按钮波纹容器，确保不会遮挡文字 */
button > .ripple {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
  overflow: visible;
  border-radius: inherit;
  z-index: 0;
  mix-blend-mode: multiply;
}

/* 日期按钮样式 */
button:not(:disabled) {
  transition: background-color 0.3s, color 0.3s;
}

/* 选中态 */
.bg-blue-600 {
  background-color: #2563eb !important;
  color: #fff !important;
  box-shadow: 0 4px 8px rgb(37 99 235 / 0.4);
}

/* 禁用日期 */
button:disabled {
  cursor: not-allowed;
  background-color: transparent !important;
  color: #cbd5e1 !important; /* Tailwind gray-300 */
}

/* hover背景 */
button:not(:disabled):hover {
  background-color: #dbeafe; /* Tailwind blue-100 */
}
</style>
