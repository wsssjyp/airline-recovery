<template>
  <div>
    <!-- 顶部提示条 -->
    <transition name="fade">
      <div
        v-if="showAlert"
        :class="[
          'fixed top-4 left-1/2 transform -translate-x-1/2 px-6 py-3 rounded-lg text-white font-semibold shadow-lg z-50 pointer-events-none',
          alertType === 'success' ? 'bg-green-500' : 'bg-red-500'
        ]"
      >
        {{ alertMessage }}
      </div>
    </transition>

    <div
      class="flex justify-center items-center gap-12"
      style="background: transparent; min-height: calc(100vh - 200px); max-height: calc(100vh - 200px); padding: 12px 32px 24px 32px; margin-top: -16px;"
    >
      <!-- 航班数据上传 -->
      <div
        class="w-[30vw] aspect-[4/3] flex flex-col items-center justify-center rounded-2xl cursor-pointer transition-transform transform hover:scale-105 shadow-window relative"
        :style="flightBgStyle"
        @click="triggerFlightInput"
        @dragover.prevent="dragOver = true"
        @dragleave.prevent="dragOver = false"
        @drop.prevent="handleFlightDrop"
      >
        <!-- 缩放包裹层 -->
        <div :class="planePressed ? 'scale-90' : 'scale-100'">
          <img
            :src="PlaneIcon"
            alt="航空客机图标"
            class="w-40 h-40 mb-4 drop-shadow-2xl icon-shadow animate-plane"
            @mousedown.prevent="planePressed = true"
            @mouseup="planePressed = false"
            @mouseleave="planePressed = false"
            draggable="false"
          />
        </div>

        <p class="text-white font-semibold text-base text-center px-4 text-shadow min-h-[2rem]">
          {{ flightStatusText }}
          <span v-if="flightProcessing" class="inline-block ml-2 spinner"></span>
        </p>

        <input
          ref="flightInput"
          type="file"
          accept=".csv,.xls,.xlsx"
          class="hidden"
          @change="handleFlightFile"
          multiple
        />
      </div>

      <!-- 天气数据上传 -->
      <div
        class="w-[30vw] aspect-[4/3] flex flex-col items-center justify-center rounded-2xl cursor-pointer transition-transform transform hover:scale-105 shadow-window relative"
        :style="weatherBgStyle"
        @click="triggerWeatherInput"
        @dragover.prevent="dragOverWeather = true"
        @dragleave.prevent="dragOverWeather = false"
        @drop.prevent="handleWeatherDrop"
      >
        <!-- 缩放包裹层 -->
        <div :class="cloudPressed ? 'scale-90' : 'scale-100'">
          <img
            :src="CloudIcon"
            alt="云朵图标"
            class="w-40 h-40 mb-4 drop-shadow-2xl icon-shadow animate-cloud"
            @mousedown.prevent="cloudPressed = true"
            @mouseup="cloudPressed = false"
            @mouseleave="cloudPressed = false"
            draggable="false"
          />
        </div>

        <p class="text-white font-semibold text-base text-center px-4 text-shadow min-h-[2rem]">
          {{ weatherStatusText }}
          <span v-if="weatherProcessing" class="inline-block ml-2 spinner"></span>
        </p>

        <input
          ref="weatherInput"
          type="file"
          accept=".csv,.xls,.xlsx"
          class="hidden"
          @change="handleWeatherFile"
          multiple
        />
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import PlaneIcon from '/src/assets/plane.svg'
import CloudIcon from '/src/assets/cloud.svg'

const flightInput = ref(null)
const weatherInput = ref(null)

const flightFileName = ref('')
const weatherFileName = ref('')

const dragOver = ref(false)
const dragOverWeather = ref(false)

const planePressed = ref(false)
const cloudPressed = ref(false)

// 上传处理状态及提示信息
const flightProcessing = ref(false)
const weatherProcessing = ref(false)

onMounted(() => {
  // 页面加载时恢复localStorage状态
  flightFileName.value = localStorage.getItem('flightFileName') || ''
  flightProcessing.value = localStorage.getItem('flightProcessing') === 'true'

  weatherFileName.value = localStorage.getItem('weatherFileName') || ''
  weatherProcessing.value = localStorage.getItem('weatherProcessing') === 'true'
})

const flightStatusText = computed(() => {
  if (flightProcessing.value) return '文件正在处理...'
  else if (flightFileName.value) return `${flightFileName.value} 已处理完毕`
  else return '点击或拖拽上传航班数据（csv, xls, xlsx）'
})

const weatherStatusText = computed(() => {
  if (weatherProcessing.value) return '文件正在处理...'
  else if (weatherFileName.value) return `${weatherFileName.value} 已处理完毕`
  else return '点击或拖拽上传天气数据（csv, xls, xlsx）'
})

// 提示条状态
const showAlert = ref(false)
const alertMessage = ref('')
const alertType = ref('success') // 'success' or 'error'

let alertTimeoutId = null

function showAlertMsg(message, type = 'success') {
  alertMessage.value = message
  alertType.value = type
  showAlert.value = true

  if (alertTimeoutId) clearTimeout(alertTimeoutId)
  alertTimeoutId = setTimeout(() => {
    showAlert.value = false
    alertTimeoutId = null
  }, 3000)
}

function triggerFlightInput() {
  flightInput.value?.click()
}
function triggerWeatherInput() {
  weatherInput.value?.click()
}

function handleFlightDrop(e) {
  dragOver.value = false
  const file = e.dataTransfer?.files?.[0]
  if (file) {
    startFlightUpload(file)
  }
}
function handleWeatherDrop(e) {
  dragOverWeather.value = false
  const file = e.dataTransfer?.files?.[0]
  if (file) {
    startWeatherUpload(file)
  }
}

function handleFlightFile(e) {
  const files = e.target.files
  if (files.length) {
    startFlightUpload(files[0])
  }
  dragOver.value = false
}

function handleWeatherFile(e) {
  const files = e.target.files
  if (files.length) {
    startWeatherUpload(files[0])
  }
  dragOverWeather.value = false
}

async function startFlightUpload(file) {
  flightFileName.value = file.name
  flightProcessing.value = true

  localStorage.setItem('flightFileName', file.name)
  localStorage.setItem('flightProcessing', 'true')

  try {
    const formData = new FormData()
    formData.append('files', file)

    const res = await fetch('/upload/flight', {
      method: 'POST',
      body: formData
    })

    if (!res.ok) throw new Error(`上传失败，状态码: ${res.status}`)

    // 等待服务器处理完成，模拟轮询（实际根据接口改）
    await waitProcessingSimulation()

    flightProcessing.value = false
    localStorage.setItem('flightProcessing', 'false')

    showAlertMsg('航班文件上传并处理成功！', 'success')
  } catch (err) {
    flightProcessing.value = false
    flightFileName.value = ''
    localStorage.removeItem('flightFileName')
    localStorage.setItem('flightProcessing', 'false')

    showAlertMsg('航班文件处理失败，请重新上传', 'error')
    console.error(err)
  }
}

async function startWeatherUpload(file) {
  weatherFileName.value = file.name
  weatherProcessing.value = true

  localStorage.setItem('weatherFileName', file.name)
  localStorage.setItem('weatherProcessing', 'true')

  try {
    const formData = new FormData()
    formData.append('files', file)

    const res = await fetch('/upload/weather', {
      method: 'POST',
      body: formData
    })

    if (!res.ok) throw new Error(`上传失败，状态码: ${res.status}`)

    // 等待服务器处理完成，模拟轮询（实际根据接口改）
    await waitProcessingSimulation()

    weatherProcessing.value = false
    localStorage.setItem('weatherProcessing', 'false')

    showAlertMsg('天气文件上传并处理成功！', 'success')
  } catch (err) {
    weatherProcessing.value = false
    weatherFileName.value = ''
    localStorage.removeItem('weatherFileName')
    localStorage.setItem('weatherProcessing', 'false')

    showAlertMsg('天气文件处理失败，请重新上传', 'error')
    console.error(err)
  }
}

// 模拟后台处理等待，真实场景可改为轮询状态接口
function waitProcessingSimulation() {
  return new Promise((resolve) => setTimeout(resolve, 2000))
}

const flightBgStyle = computed(() => ({
  background: dragOver.value
    ? 'linear-gradient(135deg, #6fb8b8 0%, #4a90a0 100%)'
    : 'linear-gradient(135deg, #abd4d4 0%, #7ea8c0 100%)'
}))

const weatherBgStyle = computed(() => ({
  background: dragOverWeather.value
    ? 'linear-gradient(135deg, #8a88d4 0%, #6074b0 100%)'
    : 'linear-gradient(135deg, #acabd4 0%, #88a0c6 100%)'
}))
</script>

<style scoped>
/* 顶部提示淡入淡出动画 */
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.3s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
.fade-enter-to,
.fade-leave-from {
  opacity: 1;
}

/* 旋转加载动画 */
.spinner {
  width: 1.2rem;
  height: 1.2rem;
  border: 3px solid rgba(255, 255, 255, 0.4);
  border-top-color: white;
  border-radius: 50%;
  animation: spin 1s linear infinite;
  vertical-align: middle;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@keyframes planeMove {
  0% {
    transform: translateX(0);
  }
  50% {
    transform: translateX(10px) translateY(-5px);
  }
  100% {
    transform: translateX(0);
  }
}
@keyframes cloudMove {
  0% {
    transform: translateX(0);
  }
  50% {
    transform: translateX(-10px);
  }
  100% {
    transform: translateX(0);
  }
}

.animate-plane {
  animation: planeMove 1.5s ease-in-out infinite;
}
.animate-cloud {
  animation: cloudMove 2s ease-in-out infinite;
}

.icon-shadow {
  filter: drop-shadow(0 4px 6px rgba(0, 0, 0, 0.35));
}

.text-shadow {
  text-shadow: 1px 1px 3px rgba(0, 0, 0, 0.5);
}

.shadow-window {
  box-shadow:
    0 10px 20px rgba(0, 0, 0, 0.3),
    0 6px 6px rgba(0, 0, 0, 0.22);
}

/* 缩小图标尺寸 */
.w-40 {
  width: 10rem !important;
}
.h-40 {
  height: 10rem !important;
}

/* 响应式调整 */
@media (max-width: 900px) {
  .w-\[30vw\] {
    width: 80vw !important;
  }
  .aspect-\[4\/3\] {
    aspect-ratio: 4 / 3;
  }
  .w-40 {
    width: 40vw !important;
  }
  .h-40 {
    height: 40vw !important;
  }
}
.scale-90 {
  transform: scale(0.9) !important;
  transition: transform 0.15s ease;
}
.scale-100 {
  transform: scale(1) !important;
  transition: transform 0.15s ease;
}
</style>
