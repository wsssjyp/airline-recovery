<template>
  <RecoveryWorkbench v-if="showRecovery" />
  <div v-else class="min-h-screen flex flex-col relative">
    <!-- 背景图层 -->
    <div
      class="fixed inset-0 -z-10 bg-cover bg-center"
      :style="pageBgStyle"
    ></div>

    <!-- 毛玻璃层，只包裹背景层 -->
    <div class="fixed inset-0 -z-5 pointer-events-none">
      <div class="w-full h-full bg-white/30 backdrop-blur-md"></div>
    </div>

    <!-- 页眉 -->
    <header
      class="relative min-h-20 py-3 flex flex-wrap items-center gap-2 px-6 text-white shadow-xl translate-y-[-4px] z-20"
      :style="headerBgStyle"
    >
      <div class="flex items-center gap-3 cursor-default" aria-label="系统 Logo">
        <div
          class="w-10 h-10 rounded-full bg-white text-blue-700 flex items-center justify-center drop-shadow-md"
        >
          <!-- 自然风SVG图标替换，尺寸保持10x10 -->
          <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" class="w-6 h-6 fill-current">
            <path d="M32 2C20 10 14 28 14 38a18 18 0 0036 0c0-10-6-28-18-36zM32 58a14 14 0 01-14-14c0-7 5-18 14-28 9 10 14 21 14 28a14 14 0 01-14 14z" />
          </svg>
        </div>
        <h1 class="text-3xl font-extrabold tracking-wide select-text drop-shadow-md">
          航班延误预测系统
        </h1>
      </div>

      <nav class="flex flex-wrap gap-2 md:gap-4 ml-auto">
        <button
          v-for="tab in tabs"
          :key="tab.id"
          @click="activeTab = tab.id"
          :class="[
            'relative px-5 py-3 text-xl font-semibold rounded-lg transition-colors duration-300 select-none drop-shadow-md flex items-center',
            activeTab === tab.id
              ? 'bg-white text-blue-900 shadow-lg'
              : 'text-white bg-white/10 hover:bg-white/30 hover:text-blue-900'
          ]"
        >
          <!-- SVG图标与文字垂直居中 -->
          <span class="mr-2 flex items-center" v-html="tab.svgIcon"></span>
          {{ tab.name }}
          <span
            v-if="activeTab === tab.id"
            class="absolute bottom-0 left-0 w-full h-1 bg-blue-700 rounded-b-md"
          ></span>
        </button>
        <a href="?view=recovery" class="px-5 py-3 text-xl font-semibold rounded-lg bg-white/10 hover:bg-white/30">
          恢复工作台
        </a>
      </nav>
    </header>

    <!-- 主体内容，z-10，脱离模糊影响 -->
    <main class="flex-1 overflow-auto p-6 max-w-7xl mx-auto relative z-10">
      <component :is="activeTabComponent" />
    </main>

    <!-- 页脚 -->
    <footer
      class="h-16 text-white flex items-center justify-center relative shadow-xl translate-y-[-4px] z-20"
      :style="footerBgStyle"
    >
      © 2025 航班延误预测系统
    </footer>
  </div>
</template>

<script>
import headerBg from '/src/assets/header-bg.jpg'
import footerBg from '/src/assets/footer-bg.jpg'
import pageBg from '/src/assets/page-bg.jpg'
import { defineAsyncComponent } from 'vue'

import UploadData from './views/UploadData.vue'
import Visualization from './views/Visualization.vue'
import FlowPrediction from './views/FlowPrediction.vue'

export default {
  name: 'App',
  components: {
    UploadData,
    Visualization,
    FlowPrediction,
    RecoveryWorkbench: defineAsyncComponent(() => import('./views/RecoveryWorkbench.vue')),
  },
  data() {
    return {
      activeTab: 'upload',
      showRecovery: new URLSearchParams(window.location.search).get('view') === 'recovery',
      tabs: [
        { 
          id: 'upload', 
          name: '上传数据', 
          svgIcon: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" class="w-6 h-6 fill-current">
                      <path d="M12 2v14m0 0l-4-4m4 4l4-4M4 20h16" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
                    </svg>`
        },
        { 
          id: 'visualization', 
          name: '可视化', 
          svgIcon: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" class="w-6 h-6 fill-current">
                      <rect x="3" y="12" width="4" height="8" rx="1" />
                      <rect x="10" y="8" width="4" height="12" rx="1" />
                      <rect x="17" y="4" width="4" height="16" rx="1" />
                    </svg>`
        },
        { 
          id: 'flow', 
          name: '流量积压预测', 
          svgIcon: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" class="w-6 h-6 fill-current" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                      <polyline points="3 17 9 11 13 15 21 7" />
                      <polyline points="14 7 21 7 21 14" />
                    </svg>`
        },
      ],
    }
  },
  computed: {
    activeTabComponent() {
      switch (this.activeTab) {
        case 'upload':
          return 'UploadData'
        case 'visualization':
          return 'Visualization'
        case 'flow':
          return 'FlowPrediction'
        default:
          return 'UploadData'
      }
    },
    headerBgStyle() {
      return {
        backgroundImage: `url(${headerBg})`,
        backgroundSize: 'cover',
        backgroundRepeat: 'no-repeat',
        backgroundPosition: 'center center',
      }
    },
    footerBgStyle() {
      return {
        backgroundImage: `url(${footerBg})`,
        backgroundSize: 'cover',
        backgroundRepeat: 'no-repeat',
        backgroundPosition: 'center center',
        width: '100%',
      }
    },
    pageBgStyle() {
      return {
        backgroundImage: `url(${pageBg})`,
        backgroundSize: 'cover',
        backgroundRepeat: 'no-repeat',
        backgroundPosition: 'center center',
      }
    },
  },
}
</script>

<style>
/* header/footer 背景玻璃模糊层 */
header::before,
footer::before {
  content: "";
  position: absolute;
  inset: 0;
  background: rgba(255 255 255 / 0.15);
  z-index: 0;
}

header > *,
footer > * {
  position: relative;
  z-index: 1;
}
</style>
