<template>
  <div
    class="weather-module bg-white rounded-xl p-5 shadow-md border border-gray-200 flex flex-col items-center transition-all duration-300 hover:shadow-lg"
  >
    <h3 class="text-lg font-semibold mb-4 text-gray-800 text-center">风向与风速</h3>

    <div class="wind-container w-full flex flex-col items-center gap-5">
      <!-- 更精致的风向仪表盘 -->
        <div class="wind-direction relative w-[220px] h-[220px]">
        <svg
          class="w-full h-full"
          viewBox="0 0 120 120"
          xmlns="http://www.w3.org/2000/svg"
          aria-label="风向仪表盘"
        >
          <defs>
            <!-- 外环渐变阴影 -->
            <radialGradient id="outerRingGradient" cx="50%" cy="50%" r="60%">
              <stop offset="70%" stop-color="#2563eb" stop-opacity="0.3"/>
              <stop offset="100%" stop-color="#1e40af" stop-opacity="0.7"/>
            </radialGradient>
            <!-- 内环发光 -->
            <radialGradient id="innerGlow" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stop-color="#60a5fa" stop-opacity="0.8" />
              <stop offset="100%" stop-color="#1e40af" stop-opacity="0" />
            </radialGradient>
            <!-- 刻度线渐变 -->
            <linearGradient id="tickLine" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#3b82f6"/>
              <stop offset="100%" stop-color="#60a5fa"/>
            </linearGradient>
            <!-- 指针渐变 -->
            <linearGradient id="needleGradient" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#1e40af"/>
              <stop offset="100%" stop-color="#60a5fa"/>
            </linearGradient>
            <!-- 指针阴影 -->
            <filter id="needleShadow" x="-50%" y="-50%" width="200%" height="200%">
              <feDropShadow dx="0" dy="0" stdDeviation="1.5" flood-color="#2563eb" flood-opacity="0.7" />
            </filter>
          </defs>

          <!-- 背景圆盘 -->
          <circle
            cx="60" cy="60" r="56"
            fill="url(#innerGlow)"
            stroke="url(#outerRingGradient)"
            stroke-width="5"
            filter="url(#glow)"
          />

          <!-- 细刻度线（每5度一条，长短分明） -->
          <g stroke="url(#tickLine)" stroke-width="1">
            <g v-for="i in 72" :key="i" :transform="`rotate(${(i-1)*5} 60 60)`">
              <line 
                x1="60" y1="8"
                :x2="i % 6 === 0 ? 60 : 60"
                :y2="i % 6 === 0 ? 22 : 14"
                stroke-linecap="round"
              />
            </g>
          </g>

          <!-- 方向字母 -->
          <g font-family="Arial, sans-serif" font-weight="700" fill="#1e3a8a" font-size="14" text-anchor="middle" user-select="none">
            <text x="60" y="20">N</text>
            <text x="102" y="63">E</text>
            <text x="60" y="108">S</text>
            <text x="18" y="63">W</text>
          </g>

          <!-- 小字方位 -->
          <g font-family="Arial, sans-serif" font-weight="600" fill="#2563eb" font-size="10" text-anchor="middle" user-select="none">
            <text x="84" y="34">NE</text>
            <text x="84" y="92">SE</text>
            <text x="36" y="92">SW</text>
            <text x="36" y="34">NW</text>
          </g>

          <!-- 指针 -->
          <g :transform="`rotate(${directionDegree} 60 60)`" filter="url(#needleShadow)" class="transition-transform duration-1000 ease-out">
            <path 
              d="M60 15 L65 58 L60 62 L55 58 Z" 
              fill="url(#needleGradient)" 
              stroke="#1e40af" 
              stroke-width="1"
              rx="2" ry="2"
            />
            <circle cx="60" cy="60" r="8" fill="#1e3a8a" stroke="#2563eb" stroke-width="2" />
            <circle cx="60" cy="60" r="4" fill="#60a5fa" />
          </g>
        </svg>

        <!-- 当前风向文本 -->
        <div
          class="absolute -bottom-9 left-1/2 transform -translate-x-1/2 bg-blue-100 px-3 py-1 rounded-md text-sm font-semibold text-blue-900 shadow-sm select-none"
        >
          {{ windDirection }}
        </div>
      </div>

      <!-- 风速部分：柱状条和数值左右垂直居中 -->
      <div
        class="wind-speed w-full max-w-xs flex items-center gap-2 select-none"
        style="user-select:none;"
      >
        <!-- 风速柱状图 -->
        <div class="flex items-end gap-2 ml-10 flex-2 h-28">
          <div
            v-for="(bar, index) in 6"
            :key="index"
            class="wind-bar rounded-t-lg transition-all duration-700 ease-out"
            :style="{
              height: `${barHeight(index)}px`,
              width: '14px',
              backgroundColor: barColor(index),
              boxShadow: '0 3px 6px rgba(37, 99, 235, 0.5)'
            }"
          ></div>
        </div>

        <!-- 风速数值（贴着强度条） -->
        <div class="text-3xl font-bold text-gray-800 whitespace-nowrap -mb-20">
          {{ localWindSpeed.toFixed(1) }}
          <span class="text-lg font-normal text-gray-600 ml-1">m/s</span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, watch } from 'vue';

const props = defineProps({
  windSpeed: {
    type: Number,
    default: 3,
  },
  windDirection: {
    type: String,
    default: 'E',
  },
});

const directionDegreeMap = {
  N: 0,
  NNE: 22.5,
  NE: 45,
  ENE: 67.5,
  E: 90,
  ESE: 112.5,
  SE: 135,
  SSE: 157.5,
  S: 180,
  SSW: 202.5,
  SW: 225,
  WSW: 247.5,
  W: 270,
  WNW: 292.5,
  NW: 315,
  NNW: 337.5,
  VRB: 0,
};

const directionDegree = ref(directionDegreeMap[props.windDirection]);
const localWindSpeed = ref(props.windSpeed);  // 动画数值

const barHeight = (index) => {
  const maxHeight = 100;
  const maxSpeed = 10;
  const speedRatio = Math.min(localWindSpeed.value / maxSpeed, 1);
  const heightRatio = 0.2 + (index / 5) * 0.8;
  return speedRatio >= heightRatio ? heightRatio * maxHeight : 0;
};

const barColor = (index) => {
  const colors = [
    '#bfdbfe',
    '#93c5fd',
    '#60a5fa',
    '#3b82f6',
    '#2563eb',
    '#1d4ed8',
  ];
  return colors[index];
};

watch(
  () => props.windDirection,
  (newVal) => {
    directionDegree.value = directionDegreeMap[newVal] ?? 0;
    if (newVal === 'VRB') {
      startVrbAnimation();
    }
  }
);

watch(
  () => props.windSpeed,
  (newVal) => {
    const duration = 800;
    const frameDuration = 1000 / 60;
    const totalFrames = Math.round(duration / frameDuration);
    let frame = 0;
    const startVal = localWindSpeed.value;
    const diff = newVal - startVal;
    const animate = () => {
      frame++;
      const progress = frame / totalFrames;
      localWindSpeed.value = startVal + diff * progress;
      if (frame < totalFrames) {
        requestAnimationFrame(animate);
      } else {
        localWindSpeed.value = newVal; // 确保动画结束时精确赋值
      }
    };
    requestAnimationFrame(animate);
  }
);

const startVrbAnimation = () => {
  if (props.windDirection !== 'VRB') return;
  const animateVrb = () => {
    if (props.windDirection === 'VRB') {
      directionDegree.value = Math.random() * 360;
      requestAnimationFrame(() => setTimeout(animateVrb, 1000));
    }
  };
  animateVrb();
};
</script>

<style scoped>
.wind-bar {
  box-shadow: 0 2px 6px rgba(37, 99, 235, 0.3);
  border-radius: 9999px 9999px 0 0;
}
</style>
