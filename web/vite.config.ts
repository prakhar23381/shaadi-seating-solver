import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // In development the venue editor talks to scripts/dev_api.py (the layout and seating solvers, run locally).
  server: { proxy: { '/api': 'http://127.0.0.1:8797' } },
})
