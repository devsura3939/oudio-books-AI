import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
const root = fileURLToPath(new URL('../', import.meta.url));
const files = ['index.html', 'sw.js', 'manifest.webmanifest', ...['app.js', 'scanner.js', 'georgian-linguistics.js', 'engine-pack.js', 'supabase-store.js', 'engine-core.js', 'job-store.js', 'repair-review.js', 'training-client.js', 'narration.js', 'training-runner.js', 'training-studio.js', 'studio-ui.js', 'provider-runtime.js', 'model-discovery.js', 'studio-ui.css', 'styles.css'].map(name => `static/${name}`)];
files.push('static/audio-transfer.js', 'static/offline.html', 'static/offline-audio.js', 'static/offline-audio.css');
files.push('static/editions.js', 'static/library-sync.js', 'static/translation-phases.js', 'static/lm-studio.js', 'static/local-translation.js', 'static/ai-settings.js', 'static/translation-machine.js', 'static/reading-state.js', 'static/reading-ui.js', 'static/book-structure.js', 'static/english-linguistics.js', 'static/embeddinggemma-studio.js', 'static/chapter-context.js', 'static/pwa-install.js');
files.push('data/training/active_pack_ka.json', 'data/training/active_pack_en.json');
files.push(...['apple-touch-icon','favicon-32','icon-192','icon-512','icon-maskable-192','icon-maskable-512'].map(name => `static/icons/${name}.png`));
let failed = false;
for (const file of files) {
    const source = await readFile(path.join(root, file));
    const target = path.join(root, 'lovable-app/public/studio', file);
    if (process.argv.includes('--check')) {
        const existing = await readFile(target).catch(() => Buffer.alloc(0));
        if (file.endsWith('.png') ? !source.equals(existing) : source.toString().replace(/\r\n/g, '\n') !== existing.toString().replace(/\r\n/g, '\n')) {
            console.error(`Studio mirror differs: ${file}`); failed = true;
        }
    } else {
        await mkdir(path.dirname(target), { recursive: true });
        await writeFile(target, source);
    }
}
if (failed) process.exitCode = 1;
else console.log(process.argv.includes('--check') ? 'Studio mirrors match.' : 'Studio mirrors synchronized.');
