import test from 'node:test';
import assert from 'node:assert/strict';
import { connect } from 'node:net';
import { once } from 'node:events';
import { mkdtempSync, readdirSync, rmSync } from 'node:fs';
import extension from './tv-reload.ts';

test('idle reloads immediately; busy requests coalesce until settled', async t => {
  process.env.HOME = mkdtempSync('/tmp/tv-');
  process.env.TMUX = '/tmp/default,123,0';
  process.env.TMUX_PANE = '%1';
  delete process.env.PI_SUBAGENT_CHILD;
  const events = {}, sent = [];
  let idle = true;
  extension({registerCommand() {}, on: (name, fn) => events[name] = fn, sendUserMessage: cmd => sent.push(cmd)});
  await events.session_start({}, {mode:'rpc', hasUI:true});
  assert.deepEqual(readdirSync(process.env.HOME), []);
  await events.session_start({}, {mode:'tui', hasUI:true, hasPendingMessages:()=>false, isIdle:()=>idle});
  t.after(()=>{events.session_shutdown(); rmSync(process.env.HOME,{recursive:true});});
  const dir = process.env.HOME + '/.pi/tv';
  async function request() {
    const client = connect(dir+'/'+readdirSync(dir)[0]);
    client.resume();
    await once(client, 'end');
  }
  await request();
  idle = false;
  await request(); await request();
  assert.deepEqual(sent,['/tv-reload']);
  idle = true;
  events.agent_settled(); events.agent_settled();
  assert.deepEqual(sent,['/tv-reload','/tv-reload']);
});
