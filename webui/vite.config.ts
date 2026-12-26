import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  base: './',
  plugins: [react(), tailwindcss()],
  // A Select can open a Dialog before its exit animation finishes. Both
  // layers must share the stack that restores pointer events on the body.
  resolve: { dedupe: ['@radix-ui/react-dismissable-layer'] },
  build: {
    target: 'es2022',
    assetsInlineLimit: 0,
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [{ name: 'controls', test: /node_modules[\\/](@radix-ui|@floating-ui)[\\/]/ }],
        },
      },
    },
  },
})
