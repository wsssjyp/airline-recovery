<template>
  <div class="date-picker-wrapper">
    <el-date-picker
      v-model="selectedDates"
      type="dates"
      placeholder="选择日期"
      :clearable="true"
      format="YYYY-MM-DD"
      value-format="YYYY-MM-DD"
      @change="onDateChange"
    />
  </div>
</template>

<script>
export default {
  name: "DatePicker",
  props: {
    modelValue: {
      type: Array,
      default: () => [],
    },
  },
  data() {
    return {
      selectedDates: this.modelValue || [],
    };
  },
  watch: {
    modelValue(newVal) {
      this.selectedDates = newVal;
    },
  },
  methods: {
    onDateChange(val) {
      this.$emit("update:modelValue", val);
      this.$emit("change", val);
    },
  },
};
</script>

<style scoped>
.date-picker-wrapper {
  display: flex;
  align-items: center;
  gap: 8px;
}
:deep(.el-input) {
  max-width: 240px;
}
</style>
