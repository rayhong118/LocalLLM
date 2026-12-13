import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/tasks': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
      '/contexts': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
});
