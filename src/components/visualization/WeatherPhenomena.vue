<template>
  <div
    class="weather-module bg-white rounded-xl p-5 shadow-md border border-gray-200 flex flex-col items-center transition-all duration-300 hover:shadow-lg"
  >
    <h3 class="text-lg font-semibold mb-4 text-gray-800 text-center">天气现象</h3>

    <div
      class="phenomena-container-absolute"
      :style="{ height: phenomena.length === 1 ? '320px' : '320px', width: '320px', position: 'relative' }"
    >
      <!-- 单个图标时，居中显示且带文字 -->
      <template v-if="phenomena.length > 0">
        <div
          v-if="phenomena.length === 1"
          class="single-phenomenon flex flex-col items-center justify-center absolute inset-0"
          :style="{ width: '200px', margin: 'auto', left: 0, right: 0, top: 0, bottom: '24px' }"
        >
          <div
            class="icon-container rounded-full flex items-center justify-center"
            :style="{ width: iconSize[0] + 'px', height: iconSize[0] + 'px' }"
          >
            <img
              :src="getPhenomenonIcon(phenomena[0])"
              :alt="getPhenomenonName(phenomena[0])"
              :style="{ width: '100%', height: '100%' }"
              class="object-contain animate-float"
              @error="handleImageError"
            />
          </div>
          <span class="text-xs text-gray-700 select-none mt-1 font-semibold whitespace-nowrap">
            {{ getPhenomenonName(phenomena[0]) }}
          </span>
        </div>

        <!-- 多个图标时，随机错落排列，无文字 -->
        <template v-else>
          <div
            v-for="(phenomenon, index) in phenomena"
            :key="phenomenon + index"
            class="phenomenon-item-absolute animate-float flex flex-col items-center"
            :style="getPhenomenonItemStyle(index)"
            :title="getPhenomenonName(phenomenon)"
          >
            <div
              class="icon-container rounded-full flex items-center justify-center"
              :style="{ width: iconSize[index] + 'px', height: iconSize[index] + 'px' }"
            >
              <img
                :src="getPhenomenonIcon(phenomenon)"
                :alt="getPhenomenonName(phenomenon)"
                :style="{ width: '100%', height: '100%' }"
                class="object-contain"
                @error="handleImageError"
              />
            </div>
          </div>
        </template>
      </template>

      <!-- 无天气现象时显示大晴天图标 -->
      <template v-else>
        <div class="sunny-item flex flex-col items-center animate-float" style="position: relative; top: 10px;">
          <div
            class="icon-container rounded-full bg-yellow-50 flex items-center justify-center mb-2"
            style="width: 244px; height: 244px;"
          >
            <img
              src="/src/assets/icons/visualization/sunny.svg"
              alt="晴天"
              style="width: 240px; height: 240px;"
              @error="handleImageError"
            />
          </div>
          <span class="text-sm text-gray-700 font-semibold">晴天</span>
        </div>
      </template>
    </div>

    <!-- 底部文本，全部加粗 -->
    <div class="phenomena-text text-center text-gray-700 font-semibold -mt-2 w-full">
      <p v-if="phenomena.length > 0">
        当前存在: {{ phenomena.map(p => getPhenomenonName(p)).join('、') }}
      </p>
      <p v-else>当前无特殊天气现象</p>
    </div>
  </div>
</template>

<script setup>
import { reactive, watch } from 'vue';

const props = defineProps({
  phenomena: {
    type: Array,
    default: () => []
  }
});

// 天气现象中文映射
const phenomenonNames = {
  'THUNDERSTORM': '雷暴',
  'SHOWERS': '阵雨',
  'SHALLOW': '浅雾',
  'BLOWING': '高吹',
  'DRIFTING': '低吹',
  'FREEZING': '冰冻',
};

// 获取中文名
const getPhenomenonName = (phenomenon) => {
  return phenomenonNames[phenomenon] || phenomenon;
};

// 获取图标路径
const getPhenomenonIcon = (phenomenon) => {
  return `/src/assets/icons/visualization/${phenomenon.toLowerCase()}.svg`;
};

// 图标加载错误时用默认图标
const handleImageError = (e) => {
  e.target.src = '/src/assets/icons/visualization/default-weather.svg';
};

const iconSize = reactive([]);
const iconPosition = reactive([]);

const containerWidth = 320;
const containerHeight = 160;
const minSize = 72;
const maxSize = 160;

// 根据图标数量计算大小（线性缩放）
function computeSize(count) {
  if (count <= 1) return maxSize;
  if (count >= 6) return minSize;
  return Math.round(maxSize - (count - 1) * (maxSize - minSize) / 5);
}

// 判断两个圆形图标是否重叠过多，minDistRatio控制最小允许距离比例
function isOverlap(x1, y1, r1, x2, y2, r2, minDistRatio=0.8) {
  const dx = x1 - x2;
  const dy = y1 - y2;
  const dist = Math.sqrt(dx*dx + dy*dy);
  return dist < (r1 + r2) * minDistRatio;
}

// 生成图标大小和随机位置，保证图标纵向有分层落差且少量遮挡
function generatePositions() {
  iconSize.length = 0;
  iconPosition.length = 0;

  const count = props.phenomena.length;
  if (count === 0) return;

  const size = computeSize(count);
  const placed = [];

  const verticalRange = containerHeight - size + 180; // 纵向活动空间
  const minVerticalGap = 20; // 纵向抖动范围，避免排成一条线

  for (let i = 0; i < count; i++) {
    iconSize.push(size);
    const radius = size / 2;

    let attempt = 0;
    const maxAttempt = 100;
    let posX, posY;
    let good = false;

    while (attempt < maxAttempt) {
      // 横向随机
      posX = Math.random() * (containerWidth - size) + radius;

      // 纵向按索引分区，并加上小抖动
      const baseY = (verticalRange / count) * i + radius;
      const jitter = (Math.random() * 2 - 1) * minVerticalGap;
      posY = Math.min(Math.max(baseY + jitter, radius), verticalRange + radius);

      // 检查和已放置图标重叠情况
      let overlapTooMuch = false;
      for (const p of placed) {
        if (isOverlap(posX, posY, radius, p.x, p.y, p.radius, 0.9)) {
          overlapTooMuch = true;
          break;
        }
      }
      if (!overlapTooMuch) {
        good = true;
        break;
      }
      attempt++;
    }

    // 尝试失败则放置不检测重叠
    if (!good) {
      posX = Math.random() * (containerWidth - size) + radius;
      posY = Math.min(Math.max((verticalRange / count) * i + radius, radius), verticalRange + radius);
    }

    placed.push({ x: posX, y: posY, radius });
    iconPosition.push({ x: posX - radius, y: posY - radius }); // 转为左上角定位
  }
}

// 监听天气现象变化，重新生成图标位置
watch(() => props.phenomena, () => {
  generatePositions();
}, { immediate: true });

// 根据索引获取图标定位样式，单个图标时样式空（用flex居中）
const getPhenomenonItemStyle = (index) => {
  if (props.phenomena.length === 1) {
    // 单个图标用 flex 居中样式，返回空由模板控制
    return {};
  } else {
    return {
      position: 'absolute',
      left: iconPosition[index]?.x + 'px',
      top: iconPosition[index]?.y + 'px',
      width: iconSize[index] + 'px',
      cursor: 'default',
      userSelect: 'none',
      animationDelay: (index * 0.3) + 's',
      flexDirection: 'column',
      alignItems: 'center',
    };
  }
};
</script>

<style scoped>
.phenomena-container-absolute {
  position: relative;
  margin: 0 auto;
  background: transparent;
  border-radius: 8px;
  user-select: none;
}

.icon-container {
  transition: all 0.3s ease;
}

.icon-container:hover {
  transform: scale(1.1);
  box-shadow: 0 4px 8px rgba(0,0,0,0.1);
}

@keyframes floatUpDown {
  0%, 100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-6px);
  }
}

.animate-float {
  animation-name: floatUpDown;
  animation-duration: 3s;
  animation-iteration-count: infinite;
  animation-timing-function: ease-in-out;
}

.phenomena-text {
  font-weight: 600;
}

/* 多个图标时不显示文字 */
.phenomenon-item-absolute span {
  display: none;
}

/* 单个图标底部文字样式 */
.single-phenomenon span {
  font-weight: 600;
  margin-top: 4px;
  white-space: nowrap;
  color: #4a5568; /* text-gray-700 */
  user-select: none;
}
</style>
