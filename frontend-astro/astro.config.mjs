// @ts-check
import { defineConfig } from 'astro/config';

import tailwindcss from '@tailwindcss/vite';

const proxy = {
  '/api': {
    target: 'http://127.0.0.1:8001',
    rewrite: (path) => path.replace(/^\/api/, ''),
  },
};

// https://astro.build/config
export default defineConfig({
  vite: {
    plugins: [tailwindcss()],
    server: { proxy },
    preview: { proxy },
  }
});
