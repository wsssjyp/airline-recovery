<template>
  <div
    class="weather-module bg-white rounded-xl p-6 shadow-md border border-gray-200 flex flex-col items-center transition-all duration-300 hover:shadow-lg max-w-sm mx-auto"
  >
    <h3 class="text-lg font-semibold mb-4 text-gray-800 text-center">
      温度与露点温度
    </h3>

    <div class="relative w-full aspect-square">
      <svg viewBox="0 0 200 200" class="w-full h-full" >
        <defs>
          <!-- 外圈温度渐变 (起点浅红，终点深红) -->
          <linearGradient
            id="tempGradient"
            gradientUnits="userSpaceOnUse"
            :x1="100 + Math.cos(endAngleRad) * outerR"
            :y1="100 - Math.sin(endAngleRad) * outerR"
            :x2="100 + Math.cos(startAngleRad) * outerR"
            :y2="100 - Math.sin(startAngleRad) * outerR"
          >
            <stop offset="0%" stop-color="#b30000" />
            <stop offset="100%" stop-color="#ffb3b3" />
          </linearGradient>

          <!-- 内圈露点渐变 (起点浅蓝，终点深蓝) -->
          <linearGradient
            id="dewGradient"
            gradientUnits="userSpaceOnUse"
            :x1="100 + Math.cos(endAngleRad) * innerR"
            :y1="100 - Math.sin(endAngleRad) * innerR"
            :x2="100 + Math.cos(startAngleRad) * innerR"
            :y2="100 - Math.sin(startAngleRad) * innerR"
          >
            <stop offset="0%" stop-color="#003366" />
            <stop offset="100%" stop-color="#b3e0ff" />
          </linearGradient>
        </defs>

        <!-- 刻度（细长圆矩形，竖直且垂直于进度条弧线） -->
        <g>
          <template v-for="i in ticksCount" :key="'tick-' + i">
            <rect
              :x="tickX(i)"
              :y="tickY(i)"
              :width="tickWidth"
              :height="tickHeight"
              :rx="tickRadius"
              :ry="tickRadius"
              fill="#666"
              opacity="0.7"
              :transform="tickRotate(i)"
            />
          </template>
        </g>

        <!-- 外圈温度进度条（覆盖刻度，逆时针） -->
        <path
          :d="arcPath(outerR)"
          fill="none"
          stroke="url(#tempGradient)"
          stroke-width="28"
          stroke-linecap="round"
          :stroke-dasharray="arcLengthOuter"
          :stroke-dashoffset="arcLengthOuter - (localTemperature / 50) * arcLengthOuter"
          style="transition: stroke-dashoffset 0.7s ease-out;"
        />

        <!-- 内圈露点进度条（覆盖刻度，逆时针） -->
        <path
          :d="arcPath(innerR)"
          fill="none"
          stroke="url(#dewGradient)"
          stroke-width="24"
          stroke-linecap="round"
          :stroke-dasharray="arcLengthInner"
          :stroke-dashoffset="arcLengthInner - (localDewPoint / 50) * arcLengthInner"
          style="transition: stroke-dashoffset 0.7s ease-out;"
        />
      </svg>
    </div>

    <!-- 底部左右数值显示 -->
    <div
      class="w-full text-center flex justify-between px-6 select-none text-gray-700 font-semibold text-lg -mt-4"
    >
      <div>
        <div class="text-3xl text-red-700">{{ localTemperature.toFixed(1) }}°C</div>
        <div class="text-sm text-gray-500">温度</div>
      </div>
      <div>
        <div class="text-3xl text-blue-700">{{ localDewPoint.toFixed(1) }}°C</div>
        <div class="text-sm text-gray-500">露点温度</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, watch } from "vue";

const props = defineProps({
  temperature: { type: Number, default: 25 },
  dewPoint: { type: Number, default: 20 },
});

const localTemperature = ref(props.temperature);
const localDewPoint = ref(props.dewPoint);

const startAngle = -135; // 左下角
const endAngle = 135; // 右下角
const deg2rad = Math.PI / 180;

const outerR = 72;
const innerR = 36;

const startAngleRad = startAngle * deg2rad;
const endAngleRad = endAngle * deg2rad;

function polarToCartesian(cx, cy, r, angleDeg) {
  const angleRad = (angleDeg - 90) * deg2rad;
  return {
    x: cx + r * Math.cos(angleRad),
    y: cy + r * Math.sin(angleRad),
  };
}

// 逆时针画弧 (sweep-flag=0) 从 endAngle -> startAngle 方向
function arcPath(r) {
  const start = polarToCartesian(100, 100, r, startAngle);
  const end = polarToCartesian(100, 100, r, endAngle);
  const largeArcFlag = Math.abs(endAngle - startAngle) > 180 ? 1 : 0;
  return `M ${start.x} ${start.y} A ${r} ${r} 0 ${largeArcFlag} 1 ${end.x} ${end.y}`;
}
const arcLengthOuter = (3 / 4) * 2 * Math.PI * outerR;
const arcLengthInner = (3 / 4) * 2 * Math.PI * innerR;

const ticksCount = 11;

// 刻度参数
const tickWidth = 3;
const tickHeight = 22;
const tickRadius = 1.5;

function tickX(i) {
  const step = (endAngle - startAngle) / (ticksCount - 1);
  const angle = startAngle + (i - 1) * step;
  const center = polarToCartesian(100, 100, outerR, angle);
  return center.x - tickWidth / 2;
}
function tickY(i) {
  const step = (endAngle - startAngle) / (ticksCount - 1);
  const angle = startAngle + (i - 1) * step;
  const center = polarToCartesian(100, 100, outerR, angle);
  return center.y - tickHeight / 2;
}

// 旋转刻度，矩形默认竖直，旋转到垂直于进度条弧线的切线方向
function tickRotate(i) {
  const step = (endAngle - startAngle) / (ticksCount - 1);
  const angle = startAngle + (i - 1) * step;
  const center = polarToCartesian(100, 100, outerR, angle);
  const rotateDeg = angle - 180; // 让矩形竖直且垂直切线
  return `rotate(${rotateDeg} ${center.x} ${center.y})`;
}

function animateValue(sourceRef, targetVal, setter) {
  const duration = 1000;
  const frameDuration = 1000 / 60;
  const totalFrames = Math.round(duration / frameDuration);
  let frame = 0;
  const startVal = sourceRef.value;
  const diff = targetVal - startVal;

  function step() {
    frame++;
    const progress = frame / totalFrames;
    setter(startVal + diff * progress);
    if (frame < totalFrames) {
      requestAnimationFrame(step);
    }
  }
  requestAnimationFrame(step);
}

watch(
  () => props.temperature,
  (newVal) => {
    animateValue(localTemperature, newVal, (v) => (localTemperature.value = v));
  }
);
watch(
  () => props.dewPoint,
  (newVal) => {
    animateValue(localDewPoint, newVal, (v) => (localDewPoint.value = v));
  }
);
</script>

<style scoped>
.weather-module {
  max-width: 400px;
  width: 100%;
}

select,
input,
button,
svg,
div {
  user-select: none;
}
</style>
