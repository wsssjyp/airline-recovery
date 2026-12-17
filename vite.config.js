import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const backend = process.env.AIRLINE_BACKEND_URL || 'http://127.0.0.1:5000'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: Object.fromEntries([
      '/api', '/upload', '/apply_stops_form', '/evaluation/',
      '/flight.json', '/weather.json', '/date_list.json', '/time_span.json',
      '/STGMAGNet/', '/DQN/', '/backlog/',
    ].map(path => [path, { target: backend, changeOrigin: true }]))
  }
})
