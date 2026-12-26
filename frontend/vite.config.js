import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // Mirrors the ALB path routing used in AWS. List the most specific paths first.
  server: {
    proxy: {
      '/v1/product/search': 'http://127.0.0.1:8002',
      '/v1/product': 'http://127.0.0.1:8001',
      '/v1/user': 'http://127.0.0.1:8003',
      '/v1/cart': 'http://127.0.0.1:8004',
      '/v1/inventory': 'http://127.0.0.1:8008',
      '/v1/orders': 'http://127.0.0.1:8007',
      '/v1/checkout': 'http://127.0.0.1:8005',
    },
  },
})
