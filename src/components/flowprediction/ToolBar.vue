<!-- src/components/flowprediction/Toolbar.vue -->
<template>
  <div class="toolbar flex flex-col sm:flex-row items-center gap-4 p-4 bg-gray-50 rounded-lg">
    <!-- Date Adder -->
    <div class="flex items-center gap-2">
      <select v-model="localDateInput" class="p-2 border rounded-md">
        <option disabled value="">Select a date</option>
        <option v-for="date in availableDates" :key="date" :value="date">
          {{ date }}
        </option>
      </select>
      <button @click="handleAddDate" class="px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600">
        添加日期
      </button>
    </div>

    <!-- Selected Date Chips -->
    <div class="flex-grow flex items-center gap-2 flex-wrap">
      <span v-if="selectedDates.length === 0" class="text-gray-500">(无已选日期)</span>
      <div
        v-for="date in selectedDates"
        :key="date"
        @click="emit('setActive', date)"
        class="chip cursor-pointer px-3 py-1 rounded-full text-sm font-medium flex items-center gap-2"
        :class="date === activeDate ? 'bg-indigo-600 text-white' : 'bg-gray-200 text-gray-700'"
      >
        {{ date }}
        <button @click.stop="emit('removeDate', date)" class="text-lg leading-none hover:text-red-500">
          &times; <!-- The 'x' character -->
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, watch } from 'vue';

// Props: Data passed down from the parent
const props = defineProps({
  availableDates: { type: Array, required: true },
  selectedDates: { type: Array, required: true },
  activeDate: { type: String, required: true },
  dateInput: { type: String, required: true } // For v-model
});

// Emits: Events sent up to the parent
const emit = defineEmits(['addDate', 'removeDate', 'setActive', 'update:dateInput']);

const localDateInput = ref(props.dateInput);

// Keep local state in sync with parent's v-model
watch(() => props.dateInput, (newValue) => {
  localDateInput.value = newValue;
});

const handleAddDate = () => {
  emit('addDate', localDateInput.value);
};
</script>

<style scoped>
.chip {
  transition: all 0.2s ease-in-out;
}
</style>
