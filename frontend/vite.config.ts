import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The browser talks only to Vite; Vite forwards /ask to FastAPI, so no CORS setup.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/ask': 'http://127.0.0.1:8001' } },
})
