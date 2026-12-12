import { resolve } from 'path'
import { defineConfig, externalizeDepsPlugin } from 'electron-vite'
import react from '@vitejs/plugin-react'
import { searchForWorkspaceRoot } from 'vite'

// The stretch catalog lives with the chat agent (chatctx/), which names
// routine steps from it; the renderer imports the same file to draw them.
const STRETCH_CATALOG = resolve('../chatctx/stretches.json')

export default defineConfig({
  main: {
    plugins: [externalizeDepsPlugin()],
    resolve: {
      alias: {
        '@shared': resolve('src/shared')
      }
    }
  },
  preload: {
    plugins: [externalizeDepsPlugin()],
    resolve: {
      alias: {
        '@shared': resolve('src/shared')
      }
    }
  },
  renderer: {
    resolve: {
      alias: {
        '@renderer': resolve('src/renderer/src'),
        '@shared': resolve('src/shared'),
        '@chatctx/stretches.json': STRETCH_CATALOG
      }
    },
    // Dev serves files outside app/ only when listed: that one file, not the
    // repo root (which holds .env and private/).
    server: {
      fs: { allow: [searchForWorkspaceRoot(process.cwd()), STRETCH_CATALOG] }
    },
    plugins: [react()]
  }
})
