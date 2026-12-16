import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { mkdirSync } from 'node:fs';
import { homedir } from 'node:os';
import { createServer } from 'node:net';
import { randomUUID } from 'node:crypto';

export default function (pi: ExtensionAPI) {
  const serverId = process.env.TMUX?.split(',').at(-2);
  if (!serverId || !process.env.TMUX_PANE || process.env.PI_SUBAGENT_CHILD === '1') return;
  let pending = false;
  let stop: (() => void) | undefined;
  pi.registerCommand('tv-reload', {
    description: 'Reload Pi resources when idle',
    async handler(_, ctx) {
      if (!ctx.isIdle() || ctx.hasPendingMessages()) { pending = true; return; }
      await ctx.reload();
    },
  });
  function dispatch() {
    pending = false;
    pi.sendUserMessage('/tv-reload', { expandPromptTemplates: true });
  }
  pi.on('agent_settled', () => { if (pending) dispatch(); });
  pi.on('session_start', async (_, ctx) => {
    if (ctx.mode !== 'tui' || stop) return;
    const dir = `${homedir()}/.pi/tv`;
    mkdirSync(dir, { recursive: true, mode: 0o700 });
    const server = createServer(socket => {
      socket.on('error', () => {});
      socket.end();
      if (ctx.isIdle() && !ctx.hasPendingMessages()) dispatch();
      else pending = true;
    });
    server.on('error', err => ctx.ui.notify(`tv reload unavailable: ${err.message}`, 'warning'));
    server.listen(`${dir}/${serverId}-${randomUUID()}.sock`).unref();
    stop = () => server.close();
  });
  pi.on('session_shutdown', () => { stop?.(); stop = undefined; pending = false; });
}
