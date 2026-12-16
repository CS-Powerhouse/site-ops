import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { serverPorts } from './config/serverPorts.js'
import { bareImportGuard } from './config/bareImportGuard.js'

const HOST = '127.0.0.1'

// The dev server only: a build, a preview and a Vitest run need no port, so
// they never run manage.py (config/serverPorts.js).
function devServer() {
  const { backend, devServer: port } = serverPorts()
  return {
    host: HOST,
    port,
    strictPort: true,
    proxy: {
      '/api': {
        target: `http://${HOST}:${backend}`,
        changeOrigin: true,
      },
    },
  }
}

// https://vite.dev/config/
export default defineConfig(({ command, isPreview }) => ({
  plugins: [react(), bareImportGuard()],
  build: {
    outDir: '../static',
    emptyOutDir: true,
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.js'],
    // Half the cores, not all of them. With a deploy or another project's
    // suite running, a worker per core failed to start inside Vitest's
    // timeout and the run reported every file as an unhandled error with no
    // tests run -- three pre-merge gates on 10/04/2026.
    maxWorkers: '50%',
  },
  server: command === 'serve' && !isPreview && !process.env.VITEST ? devServer() : undefined,
}))
