<template>
  <div
    class="weather-module bg-white rounded-xl p-5 shadow-md border border-gray-200 flex flex-col items-center transition-all duration-300 hover:shadow-lg"
  >
    <h3 class="text-lg font-semibold mb-4 text-gray-800 text-center">云量</h3>

    <div
      class="clouds-container w-full flex justify-center items-center min-h-[260px] relative mb-4"
      ref="containerRef"
    >
      <!-- 背景天空 -->
      <div
        class="sky-bg absolute inset-0 rounded-lg bg-gradient-to-b from-blue-50 to-blue-100 opacity-50"
      ></div>

      <!-- 晴天图标 (NSC) -->
      <div
        v-if="cloudType === 'NSC'"
        class="sunny-icon animate-float"
        :style="{ width: singleIconSize + 'px', height: singleIconSize + 'px' }"
      >
        <img
          src="/src/assets/icons/visualization/sunny.svg"
          alt="无重要云"
          class="w-full h-full object-contain"
          @error="handleImageError"
        />
      </div>

      <!-- 多片云图 -->
      <template v-else>
        <div
          v-for="(pos, idx) in cloudPositions"
          :key="idx"
          class="cloud-item animate-float absolute"
          :style="{
            left: pos.x + 'px',
            top: pos.y + 'px',
            width: pos.size + 'px',
            height: pos.size + 'px',
            animationDelay: `${idx * 0.7}s`,
            transform: `translateX(${pos.offsetX}px) scale(${pos.scale})`
          }"
        >
          <img
            :src="cloudImageSrc"
            :alt="cloudTypeNames[cloudType] || '云'"
            class="w-full h-full object-contain"
            @error="handleImageError"
          />
        </div>
      </template>
    </div>

    <!-- 云量信息，文字放底部加粗 -->
    <div class="cloud-info text-center font-semibold text-gray-800 w-full">
      <div class="text-lg">{{ getCloudTypeName(cloudType) }}</div>
      <div class="text-sm text-gray-600 mt-1">
        云覆盖率: {{ getCloudCoveragePercent(cloudType) }}
      </div>
      <div v-if="hasCb || hasTcu" class="text-xs text-red-600 mt-2">
        <span v-if="hasCb">存在积雨云(CB) </span>
        <span v-if="hasTcu && hasCb">和 </span>
        <span v-if="hasTcu">存在浓积云(TCU)</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from "vue";

const props = defineProps({
  cloudType: {
    type: String,
    default: "SCT",
    validator: (value) => ["FEW", "SCT", "NSC", "BKN", "OVC"].includes(value),
  },
  hasCb: {
    type: Boolean,
    default: false,
  },
  hasTcu: {
    type: Boolean,
    default: false,
  },
});

// 云类型中文名称映射
const cloudTypeNames = {
  FEW: "少云",
  SCT: "疏云",
  NSC: "无重要云",
  BKN: "多云",
  OVC: "满天云",
};
// 云覆盖率映射
const cloudCoveragePercent = {
  FEW: "20%",
  SCT: "40%",
  NSC: "0%",
  BKN: "60%",
  OVC: "80%",
};

const getCloudTypeName = (type) => {
  return cloudTypeNames[type] || type;
};
const getCloudCoveragePercent = (type) => {
  return cloudCoveragePercent[type] || "未知";
};

// 云图标路径（根据是否有CB/TCU选择不同图标）
const cloudImageSrc = computed(() => {
  if (props.hasCb || props.hasTcu) {
    return "/src/assets/icons/visualization/rainy-cloud.svg";
  }
  return "/src/assets/icons/visualization/cloud.svg";
});

const handleImageError = (e) => {
  e.target.src = "/src/assets/icons/visualization/default-cloud.svg";
};

const containerRef = ref(null);
const cloudPositions = ref([]);

// 计算图标大小范围
const minSize = 140;
const maxSize = 180;

// 纵向固定高度差数组（避免一条线平铺）
const heightOffsets = [0, 80, 220, 40, 120];

// 生成均匀且纵向有错落的随机位置数组，确保图标不超出容器
function generatePositions(count, containerWidth, containerHeight) {
  const positions = [];
  // 留出padding避免贴边（左右、上下）
  const paddingHorizontal = 16;
  const paddingVertical = 12;

  const availableWidth = containerWidth - 2 * paddingHorizontal;
  const slotWidth = availableWidth / count;

  for (let i = 0; i < count; i++) {
    // 动态计算尺寸，云越多尺寸越小，控制在[minSize, maxSize]
    const size =
      maxSize - ((count - 1) * (maxSize - minSize)) / 4 <= minSize
        ? minSize
        : maxSize - ((count - 1) * (maxSize - minSize)) / 4;

    // 水平方向在分段slot内随机，且确保图标不会超出右边界
    const maxX = paddingHorizontal + slotWidth * i + slotWidth - size;
    const minX = paddingHorizontal + slotWidth * i;

    let x = minX + Math.random() * (maxX - minX);

    // 纵向高度使用预设高度差 + 小随机扰动，确保不超出上下边界
    const baseHeight = heightOffsets[i % heightOffsets.length];
    const maxY = containerHeight - size - paddingVertical;
    let y = baseHeight + Math.random() * 6;
    if (y > maxY) y = maxY;

    // 为了自然感，大小也随机上下浮动±10%
    const scale = 0.9 + Math.random() * 0.2;

    // 水平偏移轻微微调，用于动画内的transform，不影响布局定位
    const offsetX = (Math.random() - 0.5) * 10;

    positions.push({ x, y, size, scale, offsetX });
  }
  return positions;
}

// 只对云量非NSC且cloud数量 > 0时生成位置
function updatePositions() {
  if (props.cloudType === "NSC") {
    cloudPositions.value = [];
    return;
  }
  const countMap = {
    FEW: 1,
    SCT: 2,
    BKN: 3,
    OVC: 4,
  };
  const count = countMap[props.cloudType] || 2;

  // 获取容器宽高（fallback 320x160）
  const width =
    (containerRef.value && containerRef.value.clientWidth) || 320;
  const height =
    (containerRef.value && containerRef.value.clientHeight) || 160;

  cloudPositions.value = generatePositions(count, width, height);
}

watch(
  () => props.cloudType,
  () => {
    updatePositions();
  },
  { immediate: true }
);

onMounted(() => {
  updatePositions();
});
</script>

<style scoped>
.clouds-container {
  position: relative;
  overflow: hidden; /* 隐藏溢出，防止云图标超出背景框 */
}

/* 云图标绝对定位，防止影响布局 */
.cloud-item {
  position: absolute;
  transition: all 0.3s ease;
  user-select: none;
}

/* 云浮动动画 */
@keyframes float {
  0% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-10px);
  }
  100% {
    transform: translateY(0);
  }
}

.animate-float {
  animation: float 6s ease-in-out infinite;
}

.sunny-icon {
  animation: float 8s ease-in-out infinite;
  user-select: none;
}
</style>
