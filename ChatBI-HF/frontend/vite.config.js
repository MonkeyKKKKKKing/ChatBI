import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, host: '0.0.0.0' },
  build: {
    rollupOptions: {
      output: {
        manualChunks: { echarts: ['echarts'] },  // V5: echarts 独立分包，业务代码更新时用户无需重新下载图表库
      },
    },
  },
})
