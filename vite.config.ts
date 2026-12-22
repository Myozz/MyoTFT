import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

export default defineConfig({
  define: { __APP_BUILD_ID__: JSON.stringify('auto-data-' + new Date().toISOString().replace(/[-:TZ.]/g, '').slice(0, 14)) },
  plugins: [react()],
  server: { port: 1420, strictPort: true },
  test: { environment: 'jsdom', setupFiles: ['./tests/setup.ts'] },
});
