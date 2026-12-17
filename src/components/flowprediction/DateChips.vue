<template>
  <div class="flex items-center gap-2 flex-wrap">
    <div class="text-sm text-gray-600 mr-2 whitespace-nowrap">已选择日期：</div>
    <template v-if="selectedDates.length">
      <button
        v-for="d in selectedDates"
        :key="d"
        @click="setActive(d)"
        :class="[
          'px-3 py-1 rounded-full text-sm border cursor-pointer select-none whitespace-nowrap transition-all',
          activeDate === d
            ? 'bg-white shadow-md text-blue-700 border-blue-300 scale-105'
            : 'bg-white/50 hover:bg-white hover:shadow-sm'
        ]"
      >
        {{ d }}
        <span
          class="ml-2 text-xs text-red-600 cursor-pointer hover:text-red-800"
          @click.stop="remove(d)"
          title="移除日期"
        >✕</span>
      </button>
    </template>
    <div v-else class="text-sm text-gray-500 italic">(无已选日期)</div>
  </div>
</template>

<script setup>
import { defineProps, defineEmits } from 'vue'

const props = defineProps({
  selectedDates: {
    type: Array,
    required: true
  },
  activeDate: {
    type: String,
    default: ''
  }
})

const emits = defineEmits(['update:activeDate', 'removeDate'])

function setActive(date) {
  emits('update:activeDate', date)
}

function remove(date) {
  emits('removeDate', date)
}
</script>

<style scoped>
/* 可根据需要添加额外样式 */
</style>
