import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // In development the venue editor talks to scripts/dev_api.py (the layout and seating solvers, run locally).
  // DEV_API_URL points a second dev server at another dev_api (for testing beside a running one).
  server: { proxy: { '/api': process.env.DEV_API_URL ?? 'http://127.0.0.1:8797' } },
})
