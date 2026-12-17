<!-- src/components/flowprediction/EvaluationChartViewer.vue -->
<template>
  <div class="evaluation-viewer mt-6 p-4 border rounded-lg shadow-sm bg-white">
    <h3 class="text-xl font-semibold mb-4">AI调度效果评估可视化</h3>
    <div class="flex items-center gap-4 mb-4">
      <button 
        @click="generateChart" 
        :disabled="isLoading" 
        class="px-5 py-2 bg-green-600 text-white font-bold rounded-md hover:bg-green-700 disabled:bg-gray-400 disabled:cursor-not-allowed"
      >
        <span v-if="isLoading">正在生成图表...</span>
        <span v-else>为当前活跃日期 ({{ activeDate }}) 生成评估图表</span>
      </button>
    </div>
    
    <!-- 加载与错误提示 -->
    <div v-if="isLoading" class="text-center p-8 text-gray-600">
      图表正在生成中，这个过程可能需要一些时间，请耐心等待...
    </div>
    <div v-if="error" class="p-4 bg-red-100 text-red-700 rounded-md">
      <strong>错误:</strong> {{ error }}
    </div>

    <!-- 图片展示区域 -->
    <div v-if="imageUrl" class="mt-4 border rounded-lg overflow-hidden">
      <img :src="imageUrl" alt="评估分析图表" class="w-full h-auto" />
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue';

const props = defineProps({
  activeDate: {
    type: String,
    required: true,
  },
});

const isLoading = ref(false);
const error = ref(null);
const imageUrl = ref('');

async function generateChart() {
  if (!props.activeDate) {
    alert('请先选择一个有效的日期！');
    return;
  }

  isLoading.value = true;
  error.value = null;
  imageUrl.value = ''; // 清除旧图表

  try {
    const response = await fetch('/api/generate-evaluation-chart', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ date: props.activeDate }),
    });

    const result = await response.json();

    if (!response.ok) {
      throw new Error(result.message || '服务器返回错误');
    }

    // 关键：添加一个时间戳来防止浏览器缓存旧图片
    imageUrl.value = `${result.imageUrl}?t=${new Date().getTime()}`;

  } catch (err) {
    console.error('生成图表失败:', err);
    error.value = err.message || '无法连接到服务器或发生未知错误。';
  } finally {
    isLoading.value = false;
  }
}
</script>