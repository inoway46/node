'use strict';

const common = require('../common');
const assert = require('node:assert/strict');
const { createServer, get } = require('node:http');
const { mock } = require('node:test');

const body = 'ok';
const server = createServer(common.mustCall((req, res) => {
  req.resume();
  req.on('end', common.mustCall(() => {
    const socket = res.socket;
    res.writeHead(200, { 'Content-Length': body.length });
    res.flushHeaders();

    // Keep the body queued when end() tries to uncork the socket.
    socket.cork();
    const uncork = mock.method(socket, 'uncork', () => {});
    res.end(body, common.mustCall());
    assert.strictEqual(res.finished, true);
    assert.strictEqual(res.writableFinished, false);
    assert.ok(socket.writableLength >= body.length);

    server.close(common.mustCall());
    uncork.mock.restore();
    socket.uncork();
  }));
}));

server.listen(0, '127.0.0.1', common.mustCall(() => {
  get({ host: '127.0.0.1', port: server.address().port, agent: false }, common.mustCall((res) => {
    assert.strictEqual(res.statusCode, 200);
    let received = '';
    res.setEncoding('utf8');
    res.on('data', (chunk) => { received += chunk; });
    res.on('error', common.mustNotCall());
    res.on('end', common.mustCall(() => {
      assert.strictEqual(received, body);
    }));
  }));
}));
