// Fork-only experiment for #67915. Never include in the upstream PR.
'use strict';

const assert = require('node:assert/strict');
const { Server, ServerResponse } = require('node:http');

const original = Server.prototype.closeIdleConnections.toString();
const oldGuard = '!connections[i].socket._httpMessage.finished';
assert.strictEqual(original.split(oldGuard).length, 2, 'unexpected nightly implementation');

if (process.env.GUARD === 'pr') {
  // The built-in function closes over the private kConnections symbol.
  // Bind the same symbol from the live server, changing only the PR predicate.
  const source = original.replace(oldGuard, oldGuard.replace('.finished', '.writableFinished'));
  const bind = new Function('kConnections', 'return ' + source);
  Server.prototype.closeIdleConnections = function() {
    const key = Object.getOwnPropertySymbols(this).find(
      (symbol) => symbol.description === 'http.server.connections');
    assert.ok(key, 'server connection list missing');
    return bind(key).call(this);
  };
} else {
  assert.strictEqual(process.env.GUARD, 'stock');
}

let queue;
const end = ServerResponse.prototype.end;
ServerResponse.prototype.end = function(...args) {
  const result = end.apply(this, args);
  queue = this.socket.writableLength;
  return result;
};
// Keep output off the path between end() and server.close().
process.once('exit', () => console.log('queueAfterEnd=' + queue));
