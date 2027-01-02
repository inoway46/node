'use strict';
const assert = require('node:assert/strict');
const common = require('../../test/common');
assert.ok(common.isLinux && process.arch === 'x64' && !common.isASan &&
          !process.config.variables.v8_enable_pointer_compression);

if (process.argv[2] === 'crash') {
  const { spawnSync } = require('node:child_process');
  const result = spawnSync('/bin/bash', [
    '-c', 'ulimit -v 7864320 && exec "$@"', 'bash', process.execPath,
    'test/parallel/test-worker-code-range-reservation-failure.js', 'child',
  ], { encoding: 'utf8', timeout: 60_000 });
  assert.ifError(result.error);
  console.error(result.stderr);
  console.log('Child signal:', result.signal);
  assert.ok(['SIGABRT', 'SIGTRAP'].includes(result.signal), result.stderr);
  assert.match(result.stderr, /Failed to reserve virtual memory for CodeRange/);
}
