import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { fileURLToPath, URL } from 'node:url';

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  build: {
    outDir: 'dist',
    sourcemap: true,
    // The console is served by nginx from the image; no CDN, no external hosts.
    rollupOptions: {
      output: {
        manualChunks: { vendor: ['react', 'react-dom', 'react-router-dom'] },
      },
    },
  },
  server: {
    port: 5173,
    // `npm run dev` outside Docker still talks to the real gateway, so the console
    // behaves identically in development and in the image.
    proxy: { '/api': { target: 'http://localhost:8080', changeOrigin: true } },
  },
});
