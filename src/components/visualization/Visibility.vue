<template>
  <div
    class="weather-module bg-white rounded-xl p-5 shadow-md border border-gray-200 flex flex-col items-center transition-all duration-300 hover:shadow-lg relative"
  >
    <h3 class="text-lg font-semibold mb-4 text-gray-800 text-center">
      能见度
    </h3>

    <div class="relative w-[360px] h-[380px] flex flex-col items-center justify-center">
      <!-- 蓝色圆和白色遮挡圆 -->
      <svg
        class="w-full h-[240px]"
        viewBox="0 0 200 200"
        xmlns="http://www.w3.org/2000/svg"
        style="position: relative; z-index: 1;"
      >
        <!-- 中间浅蓝色实心圆 -->
        <circle
          cx="100"
          cy="100"
          r="80"
          fill="#639dc6"
        />
        <!-- 白色遮挡圆，沿45度角移动，遮挡蓝色 -->
        <circle
          :cx="clipCircleCx"
          :cy="clipCircleCy"
          r="70"
          fill="white"
        />
      </svg>

      <!-- 最外层边框放在最顶层 -->
      <svg
        class="w-full h-[240px] absolute top-0 left-0 top-6 pointer-events-none"
        viewBox="0 0 200 200"
        xmlns="http://www.w3.org/2000/svg"
        style="z-index: 10;"
      >
        <!-- 外层圆形边框 -->
        <circle
          cx="100"
          cy="100"
          r="90"
          fill="none"
          stroke="#accbe0"
          stroke-width="3"
          stroke-linecap="round"
        />
      </svg>

      <!-- 状态标签，顶部 -->
      <div
        class="absolute -top-1 px-3 py-1 rounded-full text-xs font-medium shadow-sm select-none z-20"
        :class="visibilityClass"
      >
        {{ visibilityStatus }}
      </div>

      <!-- 数值底部显示 -->
      <div class="mt-4 text-center select-none z-20">
        <div class="text-3xl font-bold text-gray-800">
          {{ (localVisibility / 1000).toFixed(1) }}
        </div>
        <div class="text-sm text-gray-600">公里</div>
        <div class="mt-1 text-xs text-gray-500">
          ({{ localVisibility }} 米)
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, watch, computed } from "vue";

const props = defineProps({
  visibility: {
    type: Number,
    default: 8000,
  },
});

const localVisibility = ref(props.visibility);

const maxOffset = 150;

const visibilityPercent = computed(() =>
  Math.min(Math.max(localVisibility.value / 10000, 0), 1)
);

const clipCircleCx = computed(
  () => 100 + maxOffset * ( visibilityPercent.value) * Math.cos(Math.PI / 4)
);
const clipCircleCy = computed(
  () => 100 - maxOffset * ( visibilityPercent.value) * Math.sin(Math.PI / 4)
);

// 能见度状态文本
const visibilityStatus = computed(() => {
  const vis = localVisibility.value;
  if (vis >= 9000) return "极好";
  if (vis >= 7000) return "良好";
  if (vis >= 5000) return "一般";
  if (vis >= 3000) return "较差";
  if (vis >= 1000) return "差";
  return "极差";
});

// 状态样式
const visibilityClass = computed(() => {
  const vis = localVisibility.value;
  if (vis >= 9000) return "bg-green-100 text-green-800";
  if (vis >= 7000) return "bg-green-50 text-green-700";
  if (vis >= 5000) return "bg-yellow-50 text-yellow-700";
  if (vis >= 3000) return "bg-orange-50 text-orange-700";
  if (vis >= 1000) return "bg-red-50 text-red-700";
  return "bg-red-100 text-red-800";
});

// 数值动画
watch(
  () => props.visibility,
  (newVal) => {
    const duration = 800;
    const frameDuration = 1000 / 60;
    const totalFrames = Math.round(duration / frameDuration);
    let frame = 0;
    const startVal = localVisibility.value;
    const diff = newVal - startVal;

    const animate = () => {
      frame++;
      const progress = frame / totalFrames;
      localVisibility.value = startVal + diff * progress;
      if (frame < totalFrames) {
        requestAnimationFrame(animate);
      } else {
        localVisibility.value = newVal;
      }
    };

    requestAnimationFrame(animate);
  }
);
</script>

<style scoped>
/* 禁止选中文字 */
.select-none {
  user-select: none;
}
</style>
