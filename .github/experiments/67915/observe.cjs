// Fork-only experiment for #67915. Never include in the upstream PR.
'use strict';

const assert = require('node:assert/strict');
const { Server, ServerResponse } = require('node:http');

const original = Server.prototype.closeIdleConnections.toString();
const oldGuard = '!connections[i].socket._httpMessage.finished';
assert.strictEqual(original.split(oldGuard).length, 2, 'unexpected nightly implementation');

let queue;
const end = ServerResponse.prototype.end;
ServerResponse.prototype.end = function(...args) {
  const result = end.apply(this, args);
  queue = this.socket.writableLength;
  return result;
};
// Keep output off the path between end() and server.close().
process.once('exit', () => console.log('queueAfterEnd=' + queue));
