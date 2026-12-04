// Fork-only experiment for #67915. Never include in the upstream PR.
'use strict';

const assert = require('node:assert/strict');
const { Server, ServerResponse } = require('node:http');

const original = Server.prototype.closeIdleConnections.toString();
const prGuard = '!connections[i].socket._httpMessage.writableFinished';
assert.strictEqual(original.split(prGuard).length, 2, 'expected the PR guard in the built executable');

let queue;
const end = ServerResponse.prototype.end;
ServerResponse.prototype.end = function(...args) {
  const result = end.apply(this, args);
  queue = this.socket.writableLength;
  return result;
};
// Keep output off the path between end() and server.close().
process.once('exit', () => console.log('queueAfterEnd=' + queue));
