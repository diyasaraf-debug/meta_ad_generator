import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { resolve, dirname, join } from 'path';
import { fileURLToPath } from 'url';
import { readFileSync, statSync, existsSync, createReadStream } from 'fs';

const __dirname = dirname(fileURLToPath(import.meta.url));
const DATA_PATH = resolve(__dirname, '..', 'data', 'dashboard.json');
const REPO_ROOT = resolve(__dirname, '..');

// Surface data/dashboard.json (written by tools/dashboard_data.py) as the
// virtual module 'virtual:dashboard-data'. Re-emits whenever the JSON file
// changes so HMR picks up new pipeline runs without a hard reload.
export default defineConfig({
  plugins: [
    react(),
    {
      name: 'dashboard-data-loader',
      resolveId(id) {
        if (id === 'virtual:dashboard-data') return '\0virtual:dashboard-data';
      },
      load(id) {
        if (id === '\0virtual:dashboard-data') {
          const raw = readFileSync(DATA_PATH, 'utf-8');
          return `export default ${raw};`;
        }
      },
      configureServer(server) {
        server.watcher.add(DATA_PATH);
        server.watcher.on('change', (file) => {
          if (file === DATA_PATH) {
            const mod = server.moduleGraph.getModuleById('\0virtual:dashboard-data');
            if (mod) server.reloadModule(mod);
          }
        });
        // Serve repo-relative static assets (peak frames, generated mp4s,
        // protagonist portraits) under /repo/<path>. dashboard.json emits
        // repo-relative paths like "data/peak_frames/foo.jpg" that the JSX
        // requests as /repo/data/peak_frames/foo.jpg.
        server.middlewares.use('/repo', (req, res, next) => {
          const cleanUrl = (req.url || '').split('?')[0];
          const filePath = join(REPO_ROOT, cleanUrl);
          if (!filePath.startsWith(REPO_ROOT) || !existsSync(filePath)) {
            return next();
          }
          const ext = filePath.split('.').pop().toLowerCase();
          const mime = {
            jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png',
            webp: 'image/webp', gif: 'image/gif',
            mp4: 'video/mp4', webm: 'video/webm',
          }[ext] || 'application/octet-stream';
          res.setHeader('Content-Type', mime);
          res.setHeader('Cache-Control', 'no-cache');
          createReadStream(filePath).pipe(res);
        });
      },
    },
  ],
  server: {
    port: 5173,
    fs: { allow: [resolve(__dirname, '..')] },
  },
});
