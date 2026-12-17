<template>
  <div class="weather-module bg-white rounded-xl p-5 shadow-md border border-gray-200 flex flex-col items-center transition-all duration-300 hover:shadow-lg">
    <h3 class="text-lg font-semibold mb-4 text-gray-800 text-center">气压</h3>

    <!-- 气压仪表盘放在上方 -->
    <div class="pressure-container relative w-full max-w-xs aspect-square flex items-center justify-center -mt-20">
      <svg class="w-[90%] h-[90%]" viewBox="0 0 220 120" preserveAspectRatio="xMidYMid meet">
        <defs>
          <linearGradient id="arcGradient" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stop-color="#a78bfa" />
            <stop offset="100%" stop-color="#7c3aed" />
          </linearGradient>
          <filter id="shadow" x="-20%" y="-20%" width="140%" height="140%" color-interpolation-filters="sRGB">
            <feDropShadow dx="0" dy="4" stdDeviation="3" flood-color="#7c3aed" flood-opacity="0.3" />
          </filter>
        </defs>

        <!-- 背景弧线 -->
        <path 
          d="M40,105 A45,45 0 0,1 180,105" 
          fill="none" 
          stroke="#ddd" 
          stroke-width="16" 
          filter="url(#shadow)"
          stroke-linecap="round"
        />

        <!-- 气压进度弧线 -->
        <path 
          d="M40,105 A45,45 0 0,1 180,105" 
          fill="none" 
          stroke="url(#arcGradient)" 
          stroke-width="16"
          stroke-linecap="round"
          :stroke-dasharray="pressureDasharray"
          :stroke-dashoffset="251.2 - (pressurePercent * 251.2)"
          class="transition-all duration-1500 ease-out"
        />

        <!-- 刻度线 -->
        <g class="pressure-ticks" stroke="#aaa" stroke-width="2">
          <template v-for="i in 21" :key="i">
            <line
              v-if="i % 2 === 1"
              :x1="getTickCoord(i-1).x1"
              :y1="getTickCoord(i-1).y1"
              :x2="getTickCoord(i-1).x2"
              :y2="getTickCoord(i-1).y2"
              stroke-width="3"
            />
            <line
              v-else
              :x1="getTickCoord(i-1).x1"
              :y1="getTickCoord(i-1).y1"
              :x2="getTickCoord(i-1).x2"
              :y2="getTickCoord(i-1).y2"
              stroke-width="1.5"
            />
          </template>
        </g>

        <!-- 中心装饰圈 -->
        <circle cx="110" cy="105" r="12" fill="#7c3aed" filter="url(#shadow)" />
        <circle cx="110" cy="105" r="6" fill="#d8b4fe" />
      </svg>

      <!-- 指针 -->
      <div
        class="pointer-container absolute bottom-[10%] left-1/2"
        :style="{ 
          transform: `translateX(-50%) rotate(${pointerAngle}deg)`,
          transition: 'transform 1.5s cubic-bezier(0.34, 1.56, 0.64, 1)'
        }"
      >
        <div class="pointer w-2 h-36 bg-purple-700 rounded-t-full relative shadow-lg">
          <div class="pointer-cap absolute -bottom-3 left-1/2 transform -translate-x-1/2 w-6 h-6 bg-purple-900 rounded-full shadow-md"></div>
        </div>
      </div>
    </div>

    <!-- 气压数值显示放在下方 -->
    <div class="pressure-value text-center bg-purple-50 px-6 py-3 rounded-xl shadow-md w-full max-w-xs">
      <div class="text-3xl font-extrabold text-purple-900 tracking-tight">{{ localPressure.toFixed(1) }}</div>
      <div class="text-sm font-semibold text-purple-700">百帕 (hPa)</div>
    </div>
  </div>
</template>

<script setup>
import { ref, watch, computed } from 'vue';

const props = defineProps({
  pressure: {
    type: Number,
    default: 1013
  }
});

// 本地变量用于平滑动画
const localPressure = ref(props.pressure);

const minPressure = 990;
const maxPressure = 1040;

const pressurePercent = computed(() => {
  return Math.min(Math.max((localPressure.value - minPressure) / (maxPressure - minPressure), 0), 1);
});

const pressureDasharray = ref(251.2);

const pointerAngle = computed(() => {
  return -90 + (pressurePercent.value * 180);
});

// 计算刻度线坐标（同之前代码）
function getTickCoord(i) {
  const rOuter = 90;
  const rInner = i % 2 === 0 ? 78 : 84;
  const angle = (-180 + (i * 9)) * (Math.PI / 180);
  return {
    x1: 110 + rOuter * Math.cos(angle),
    y1: 105 + rOuter * Math.sin(angle),
    x2: 110 + rInner * Math.cos(angle),
    y2: 105 + rInner * Math.sin(angle),
  };
}

// 监听pressure prop，平滑更新localPressure实现动画
watch(() => props.pressure, (newVal) => {
  const duration = 1000;
  const frameDuration = 1000 / 60;
  const totalFrames = Math.round(duration / frameDuration);
  let frame = 0;
  const startVal = localPressure.value;
  const diff = newVal - startVal;

  const animate = () => {
    frame++;
    const progress = frame / totalFrames;
    const easeProgress = 1 - (1 - progress) * (1 - progress);
    localPressure.value = startVal + diff * easeProgress;

    if (frame < totalFrames) {
      requestAnimationFrame(animate);
    } else {
      localPressure.value = newVal;
    }
  };

  requestAnimationFrame(animate);
});
</script>

<style scoped>
.pressure-container {
  position: relative;
}

.pointer-container {
  transform-origin: 50% 100%;
}

.pointer {
  box-shadow: 0 4px 8px rgba(124, 58, 237, 0.6);
}

.pointer-cap {
  box-shadow: 0 2px 6px rgba(92, 37, 158, 0.7);
}
</style>
