<template>
  <div class="weather-dashboard container mx-auto p-4">
    <!-- 顶部区域：日期选择 + 航班表 -->
    <div class="top-section flex flex-col lg:flex-row gap-4 mb-6">
      <DatePicker 
        @dateSelected="handleDateSelected"
        :selectedDate="selectedDate"
        :availableDates="availableDates"
      />
      <FlightTable 
        :flights="filteredFlights"
        :currentPage="currentPage"
        :totalPages="totalPages"
        @pageChanged="handlePageChange"
      />
    </div>

    <!-- 时间轴组件 -->
    <Timeline 
      :selectedHour="selectedHour"
      @hourSelected="handleHourSelected"
      :selectedDate="selectedDate"
      @dateSelected="handleDateSelected"
      :availableDates="availableDates"
    />

    <!-- 天气模块区域 -->
    <div class="weather-modules grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 mt-6">
      <TempDewPoint 
        :temperature="currentWeather.temperature"
        :dewPoint="currentWeather.dewPoint"
      />
      
      <WindDirectionSpeed 
        :windSpeed="currentWeather.windSpeed"
        :windDirection="currentWeather.windDirection"
      />
      
      <Visibility 
        :visibility="currentWeather.visibility"
      />
      
      <WeatherPhenomena 
        :phenomena="currentWeather.phenomena"
      />
      
      <Pressure 
        :pressure="currentWeather.pressure"
      />
      
      <CloudCoverage 
        :cloudType="currentWeather.cloudType"
        :hasCb="currentWeather.hasCb"
        :hasTcu="currentWeather.hasTcu"
      />
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue';
import DatePicker from '/src/components/visualization/DatePicker.vue';
import FlightTable from '/src/components/visualization/FlightTable.vue';
import Timeline from '/src/components/visualization/Timeline.vue';
import TempDewPoint from '/src/components/visualization/TempDewPoint.vue';
import WindDirectionSpeed from '/src/components/visualization/WindDirectionSpeed.vue';
import Visibility from '/src/components/visualization/Visibility.vue';
import WeatherPhenomena from '/src/components/visualization/WeatherPhenomena.vue';
import Pressure from '/src/components/visualization/Pressure.vue';
import CloudCoverage from '/src/components/visualization/CloudCoverage.vue';

// 状态
const selectedDate = ref('');
const selectedHour = ref(7);
const currentPage = ref(1);
const pageSize = ref(7);

const availableDates = ref([]);
const flights = ref([]);
const weatherData = ref({}); // { date: { hour: weatherObj } }

// 加载并处理天气 JSON 文件
async function loadWeatherData() {
  try {
    const resp = await fetch('/weather.json');
    if (!resp.ok) throw new Error('加载 weather.json 失败');
    const rawData = await resp.json();

    // 处理日期集合
    const dateSet = new Set();
    const dataByDate = {};

    rawData.forEach(item => {
      if (!item.CSRA_INSERT_DT) return;
      const dateStr = item.CSRA_INSERT_DT.split(' ')[0];
      dateSet.add(dateStr);

      if (!dataByDate[dateStr]) dataByDate[dateStr] = [];
      dataByDate[dateStr].push(item);
    });

    availableDates.value = Array.from(dateSet).sort();

    const structuredData = {};
    for (const date of availableDates.value) {
      structuredData[date] = {};
      const dayData = dataByDate[date].map(d => ({
        ...d,
        _dateObj: new Date(d.CSRA_INSERT_DT.replace(' ', 'T'))
      }));

      for (let hour = 0; hour <= 23; hour++) {
        let closestEntry = null;
        let minDiff = Infinity;

        for (const entry of dayData) {
          const entryHour = entry._dateObj.getHours();
          const diff = Math.abs(entryHour - hour);
          if (diff < minDiff) {
            minDiff = diff;
            closestEntry = entry;
          }
        }
        if (closestEntry) {
          structuredData[date][hour] = mapWeatherData(closestEntry);
        }
      }
    }

    weatherData.value = structuredData;

    // 默认日期为最早日期
    if (availableDates.value.length > 0 && !selectedDate.value) {
      selectedDate.value = availableDates.value[0];
    }
  } catch (err) {
    console.error('读取天气数据错误:', err);
  }
}

// 单条数据映射到天气模块需要的格式
function mapWeatherData(item) {
  const windDirection = Object.keys(item)
    .filter(k => k.startsWith('风向_') && item[k] === true)
    .map(k => k.replace('风向_', ''))[0] || item['风向'] || 'VRB';

  const phenomena = Object.keys(item)
    .filter(k => k.startsWith('Descriptive.') && item[k] === true)
    .map(k => k.replace('Descriptive.', ''));

  let cloudType = 'NSC'; 
  if (item.CB === 1 || item.CB === 1.0) cloudType = 'CB';
  else if (item.TCU === 1 || item.TCU === 1.0) cloudType = 'TCU';
  else if (item.FEW === true) cloudType = 'FEW';
  else if (item.SCT === true) cloudType = 'SCT';
  else if (item.NSC === true) cloudType = 'NSC';
  else if (item.BKN === true) cloudType = 'BKN';
  else if (item.OVC === true) cloudType = 'OVC';

  return {
    temperature: item['温度'] ?? 25,
    dewPoint: item['露点温度'] ?? 20,
    windSpeed: item['风速'] ?? 0,
    windDirection,
    visibility: item['能见度_m'] ?? 8000,
    pressure: item['气压'] ?? 1013,
    phenomena,
    cloudType,
    hasCb: item.CB === 1 || item.CB === 1.0,
    hasTcu: item.TCU === 1 || item.TCU === 1.0,
  };
}

// 加载航班数据
async function loadFlightData() {
  try {
    const response = await fetch('/flight.json');
    if (!response.ok) throw new Error('加载 flight.json 失败');
    const jsonData = await response.json();

    const loadedFlights = [];
    const dateSet = new Set();

    jsonData.forEach((row, index) => {
      const depTimeRaw = row['计划离港时间']?.trim();
      if (!depTimeRaw) return;

      const datePart = depTimeRaw.split(' ')[0];
      const parts = datePart.split(/[\/-]/);
      if (parts.length !== 3) return;
      const normDate = `${parts[0]}-${parts[1].padStart(2, '0')}-${parts[2].padStart(2, '0')}`;

      const plannedTime = row['计划离港时间']?.trim();
      const actualTime = row['实际离港时间']?.trim();
      const rescheduleFlag = row['调时标识']?.trim();
      const cancelTime = row['取消时间']?.trim();

      let status = '';
      if (cancelTime && cancelTime !== '-') status = '取消';
      else if (rescheduleFlag === 'Y') status = '调时';
      else if (plannedTime && actualTime) {
        const plannedDate = new Date(plannedTime.replace(' ', 'T'));
        const actualDate = new Date(actualTime.replace(' ', 'T'));
        const diffMinutes = (actualDate - plannedDate) / 1000 / 60;
        if (diffMinutes < 15) status = '准点';
        else if (diffMinutes < 120) status = '延误';
        else status = '严重延误';
      } else status = '未知';

      dateSet.add(normDate);
      loadedFlights.push({
        id: index + 1,
        number: row['航班号']?.trim() || '',
        departureAirport: row['计划起飞站四字码']?.trim() || '',
        arrivalAirport: row['计划到达站四字码']?.trim() || '',
        departure: plannedTime,
        arrival: row['计划到港时间']?.trim() || '',
        status,
        departureDate: normDate,
      });
    });

    flights.value = loadedFlights;
    const allDates = new Set([...availableDates.value, ...Array.from(dateSet)]);
    availableDates.value = Array.from(allDates).sort();

    if (!selectedDate.value && availableDates.value.length > 0) {
      selectedDate.value = availableDates.value[0];
    }
  } catch (err) {
    console.error('读取 flight.json 出错:', err);
  }
}

// 计算过滤航班
const filteredFlights = computed(() =>
  selectedDate.value
    ? flights.value.filter(f => f.departureDate === selectedDate.value)
    : []
);

const totalPages = computed(() =>
  Math.max(1, Math.ceil(filteredFlights.value.length / pageSize.value))
);

// 当前天气
const currentWeather = computed(() => {
  if (!weatherData.value[selectedDate.value]) {
    return getDefaultWeatherData();
  }
  return weatherData.value[selectedDate.value][selectedHour.value] || getDefaultWeatherData();
});

function getDefaultWeatherData() {
  return {
    temperature: 25,
    dewPoint: 20,
    windSpeed: 3,
    windDirection: 'E',
    visibility: 8000,
    pressure: 1013,
    phenomena: [],
    cloudType: 'SCT',
    hasCb: false,
    hasTcu: false
  };
}

// 事件处理
const handleDateSelected = (date) => {
  if (!availableDates.value.includes(date)) return;
  selectedDate.value = date;
  currentPage.value = 1;
};

const handleHourSelected = (hour) => {
  selectedHour.value = hour;
};

const handlePageChange = (page) => {
  currentPage.value = page;
};

// 初始化
onMounted(() => {
  loadWeatherData();
  loadFlightData();
});
</script>

<style scoped>
.weather-dashboard {
  max-width: 1800px;
  margin: 0 auto;
  padding: 20px clamp(1rem, 5vw, 3rem);
  width: 100%;
  box-sizing: border-box;
}

@media (min-width: 1920px) {
  .weather-dashboard {
    max-width: 90vw;
  }
}

.weather-modules {
  width: 100%;
}
</style>
