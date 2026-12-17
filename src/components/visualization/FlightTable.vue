<template>
  <div class="flight-table bg-white rounded-xl p-4 shadow-md border border-gray-200 overflow-auto flex flex-col flex-1">
    <h3 class="text-xl font-semibold mb-4 text-gray-800 select-none">航班信息</h3>

    <table class="w-full table-auto border-collapse text-gray-700 text-sm">
      <thead class="bg-blue-100 sticky top-0 z-10">
        <tr>
          <th class="border border-blue-200 px-3 py-2 text-left whitespace-nowrap">航班号</th>
          <th class="border border-blue-200 px-3 py-2 text-left whitespace-nowrap">起飞机场</th>
          <th class="border border-blue-200 px-3 py-2 text-left whitespace-nowrap">到达机场</th>
          <th class="border border-blue-200 px-3 py-2 text-left whitespace-nowrap">计划起飞</th>
          <th class="border border-blue-200 px-3 py-2 text-left whitespace-nowrap">计划到达</th>
          <th class="border border-blue-200 px-3 py-2 text-left whitespace-nowrap">状态</th>
        </tr>
      </thead>
      <tbody>
        <template v-if="paginatedFlights.length > 0">
          <tr
            v-for="flight in paginatedFlights"
            :key="flight.id"
            class="hover:bg-blue-50 cursor-default transition-colors"
          >
            <td class="border border-blue-200 px-3 py-2 whitespace-nowrap">{{ flight.number }}</td>
            <td class="border border-blue-200 px-3 py-2 whitespace-nowrap">{{ flight.departureAirport }}</td>
            <td class="border border-blue-200 px-3 py-2 whitespace-nowrap">{{ flight.arrivalAirport }}</td>
            <td class="border border-blue-200 px-3 py-2 whitespace-nowrap">{{ flight.departure }}</td>
            <td class="border border-blue-200 px-3 py-2 whitespace-nowrap">{{ flight.arrival }}</td>
            <td
              class="border border-blue-200 px-3 py-2 whitespace-nowrap font-semibold"
              :class="{
                'text-green-600': flight.status === '准点',
                'text-orange-600': flight.status === '延误',
                'text-red-700': flight.status === '严重延误',
                'text-yellow-700': flight.status === '调时',
                'text-gray-600': flight.status === '取消',
              }"
            >
              {{ flight.status }}
            </td>
          </tr>
        </template>
        <template v-else>
          <tr>
            <td colspan="6" class="border border-blue-200 px-3 py-4 text-center text-gray-500">
              没有找到匹配的航班数据
            </td>
          </tr>
        </template>
      </tbody>
    </table>

    <!-- 翻页 -->
    <div
      class="mt-4 flex justify-between items-center select-none"
      aria-label="航班表分页"
      v-if="flights.length > 0"
    >
      <button
        :disabled="currentPage === 1"
        @click="handlePageChange(currentPage - 1)"
        class="px-3 py-1 bg-blue-600 text-white rounded-md shadow disabled:opacity-50 disabled:cursor-not-allowed transition"
        type="button"
      >
        上一页
      </button>
      <span>第 {{ currentPage }} 页 / 共 {{ totalPages }} 页</span>
      <button
        :disabled="currentPage === totalPages"
        @click="handlePageChange(currentPage + 1)"
        class="px-3 py-1 bg-blue-600 text-white rounded-md shadow disabled:opacity-50 disabled:cursor-not-allowed transition"
        type="button"
      >
        下一页
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue';

const props = defineProps({
  flights: {
    type: Array,
    default: () => []
  },
  currentPage: {
    type: Number,
    default: 1
  },
  totalPages: {
    type: Number,
    default: 1
  }
});

const emit = defineEmits(['pageChanged']);

// 分页处理
const paginatedFlights = computed(() => {
  const pageSize = 7;
  const startIndex = (props.currentPage - 1) * pageSize;
  return props.flights.slice(startIndex, startIndex + pageSize);
});

// 处理页码变化
const handlePageChange = (page) => {
  emit('pageChanged', page);
};
</script>

<style scoped>
table {
  min-width: 600px;
}

tr {
  transition: background-color 0.2s ease;
}
</style>
