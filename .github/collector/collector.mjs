// Deliberately small runtime boundary. Endpoint/schema and patch policy remain configuration blockers.
import { mkdir, readFile, writeFile } from 'node:fs/promises';
const statePath = '.collector-state/state.json';
await mkdir('.collector-state', { recursive: true });
let state = { seenMatchIds: [], lastRunAt: null };
try { state = JSON.parse(await readFile(statePath, 'utf8')); } catch { /* First run has no saved state. */ }
state.lastRunAt = new Date().toISOString();
// Network collection is intentionally not enabled until endpoint, schema, queue and patch are approved.
await writeFile(statePath, JSON.stringify(state) + '\n', { mode: 0o600 });
