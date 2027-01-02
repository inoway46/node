'use strict';

const common = require('../common');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { Worker } = require('node:worker_threads');

if (!common.isLinux || common.isASan || process.arch !== 'x64' ||
    process.config.variables.v8_enable_pointer_compression) {
  common.skip('requires Linux x64 without ASan or V8 pointer compression');
}

if (process.argv[2] === 'child') {
  const workers = [];
  const script = `
    const { parentPort } = require('node:worker_threads');
    parentPort.on('message', (message) => parentPort.postMessage(message));
    parentPort.postMessage('ready');
  `;

  async function run() {
    for (let i = 0; i < 60; i++) {
      const worker = new Worker(script, { eval: true });
      const exit = new Promise((resolve) => worker.once('exit', resolve));
      const result = await new Promise((resolve) => {
        function onMessage(message) {
          worker.removeListener('error', onError);
          resolve({ message });
        }
        function onError(error) {
          worker.removeListener('message', onMessage);
          resolve({ error });
        }
        worker.once('message', onMessage);
        worker.once('error', onError);
      });

      if (result.error) {
        assert.strictEqual(result.error.code, 'ERR_WORKER_INIT_FAILED');
        assert.strictEqual(await exit, 1);
        assert.ok(workers.length > 0);

        const reply = new Promise((resolve) => workers[0].once('message', resolve));
        workers[0].postMessage('still running');
        assert.strictEqual(await reply, 'still running');

        await Promise.all(workers.map((existing) => existing.terminate()));
        console.log('worker error handled; existing worker kept running');
        return;
      }

      assert.strictEqual(result.message, 'ready');
      workers.push(worker);
    }
    assert.fail('CodeRange reservation did not fail under the memory limit');
  }

  run().catch((error) => {
    console.error(error);
    process.exitCode = 1;
    for (const worker of workers) worker.terminate();
  });
} else {
  const result = spawnSync(
    '/bin/bash',
    ['-c', 'ulimit -v 7864320 && exec "$@"',
     'bash', process.execPath, __filename, 'child'],
    { encoding: 'utf8', timeout: 60_000 });
  assert.ifError(result.error);
  assert.strictEqual(result.signal, null, result.stderr);
  assert.strictEqual(result.status, 0, result.stderr);
  assert.match(result.stdout,
               /worker error handled; existing worker kept running/);
}
