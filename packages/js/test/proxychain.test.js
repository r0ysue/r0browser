import assert from 'node:assert/strict';
import { once } from 'node:events';
import net from 'node:net';
import test from 'node:test';

import { ProxyChain, ProxyChainError, parseProxy, splitAbsoluteUrl, splitHostPort } from '../src/index.js';

function listen(server) {
  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => resolve(server.address().port));
  });
}

function close(server) {
  return new Promise((resolve) => server.close(() => resolve()));
}

function readHeader(socket) {
  return new Promise((resolve, reject) => {
    let buffer = Buffer.alloc(0);
    let settled = false;
    const finish = (error, value) => {
      if (settled) return;
      settled = true;
      socket.off('data', onData);
      socket.off('end', onEnd);
      socket.off('close', onEnd);
      socket.off('error', onError);
      if (error) reject(error);
      else resolve(value);
    };
    const onData = (chunk) => {
      buffer = Buffer.concat([buffer, chunk]);
      const index = buffer.indexOf('\r\n\r\n');
      if (index === -1) return;
      finish(null, {
        head: buffer.subarray(0, index).toString('latin1'),
        rest: buffer.subarray(index + 4),
      });
    };
    const onEnd = () => finish(new Error('连接已关闭'));
    const onError = (err) => finish(err);
    socket.on('data', onData);
    socket.on('end', onEnd);
    socket.on('close', onEnd);
    socket.on('error', onError);
  });
}

async function readToEnd(socket) {
  const chunks = [];
  for await (const chunk of socket) chunks.push(chunk);
  return Buffer.concat(chunks).toString('latin1');
}

function headerValue(lines, name) {
  const line = lines.find((item) => item.toLowerCase().startsWith(`${name.toLowerCase()}:`));
  return line ? line.slice(line.indexOf(':') + 1).trim() : null;
}

async function connectTo(address) {
  const [host, port] = address.split(':');
  const socket = net.connect({ host, port: Number(port) });
  await once(socket, 'connect');
  return socket;
}

function echoServer() {
  return net.createServer((socket) => {
    socket.on('data', (data) => socket.write(data));
    socket.on('end', () => socket.end());
  });
}

/** An HTTP proxy that tunnels CONNECT and checks a Basic credential. */
function httpProxy({ username = '', password = '' } = {}) {
  return net.createServer((socket) => {
    let buffer = Buffer.alloc(0);
    const onData = (chunk) => {
      buffer = Buffer.concat([buffer, chunk]);
      const index = buffer.indexOf('\r\n\r\n');
      if (index === -1) return;
      socket.off('data', onData);
      const lines = buffer.subarray(0, index).toString('latin1').split('\r\n');
      const [method, target] = lines[0].split(' ');
      if (username) {
        const expected = `Basic ${Buffer.from(`${username}:${password}`).toString('base64')}`;
        if (headerValue(lines, 'proxy-authorization') !== expected) {
          socket.write('HTTP/1.1 407 Proxy Authentication Required\r\n\r\n');
          socket.end();
          return;
        }
      }
      if (method !== 'CONNECT') {
        socket.write('HTTP/1.1 405 Method Not Allowed\r\n\r\n');
        socket.end();
        return;
      }
      const { host, port } = splitHostPort(target);
      const upstream = net.connect({ host, port }, () => {
        socket.write('HTTP/1.1 200 Connection established\r\n\r\n');
        const rest = buffer.subarray(index + 4);
        if (rest.length) upstream.write(rest);
        socket.pipe(upstream);
        upstream.pipe(socket);
      });
      upstream.on('error', () => socket.destroy());
    };
    socket.on('data', onData);
  });
}

/** A SOCKS5 proxy without authentication. */
function socks5Server() {
  return net.createServer((socket) => {
    let buffer = Buffer.alloc(0);
    let stage = 0;
    socket.on('data', (chunk) => {
      buffer = Buffer.concat([buffer, chunk]);
      for (;;) {
        if (stage === 0) {
          if (buffer.length < 2) return;
          const count = buffer[1];
          if (buffer.length < 2 + count) return;
          buffer = buffer.subarray(2 + count);
          socket.write(Buffer.from([0x05, 0x00]));
          stage = 1;
        } else if (stage === 1) {
          if (buffer.length < 4) return;
          const kind = buffer[3];
          let offset = 4;
          let host;
          if (kind === 1) {
            if (buffer.length < offset + 4) return;
            host = [...buffer.subarray(offset, offset + 4)].join('.');
            offset += 4;
          } else if (kind === 3) {
            const length = buffer[offset];
            if (buffer.length < offset + 1 + length) return;
            host = buffer.subarray(offset + 1, offset + 1 + length).toString('ascii');
            offset += 1 + length;
          } else {
            socket.destroy();
            return;
          }
          if (buffer.length < offset + 2) return;
          const port = buffer.readUInt16BE(offset);
          buffer = buffer.subarray(offset + 2);
          const upstream = net.connect({ host, port }, () => {
            socket.write(Buffer.from([0x05, 0x00, 0x00, 0x01, 127, 0, 0, 1, 0, 0]));
            if (buffer.length) upstream.write(buffer);
            socket.pipe(upstream);
            upstream.pipe(socket);
          });
          upstream.on('error', () => socket.destroy());
          stage = 2;
          return;
        } else {
          return;
        }
      }
    });
  });
}

/** An HTTP proxy that refuses tunnels and only serves plain requests. */
function plainProxy() {
  return net.createServer((socket) => {
    let buffer = Buffer.alloc(0);
    const onData = (chunk) => {
      buffer = Buffer.concat([buffer, chunk]);
      const index = buffer.indexOf('\r\n\r\n');
      if (index === -1) return;
      socket.off('data', onData);
      const lines = buffer.subarray(0, index).toString('latin1').split('\r\n');
      const [method, target] = lines[0].split(' ');
      if (method === 'CONNECT') {
        socket.write('HTTP/1.1 405 Method Not Allowed\r\n\r\n');
        socket.end();
        return;
      }
      const url = new URL(target);
      const body = JSON.stringify({
        path: `${url.pathname}${url.search}`,
        auth: headerValue(lines, 'proxy-authorization'),
      });
      socket.write(
        `HTTP/1.1 200 OK\r\nContent-Length: ${Buffer.byteLength(body)}\r\n\r\n${body}`
      );
      socket.end();
    };
    socket.on('data', onData);
  });
}

test('a proxy address is read the way the desktop client reads it', () => {
  assert.deepEqual(parseProxy('127.0.0.1:1080'), {
    scheme: 'http',
    host: '127.0.0.1',
    port: 1080,
    username: '',
    password: '',
  });
  assert.deepEqual(parseProxy('socks5://proxy.local:1080', 'user', 'pass'), {
    scheme: 'socks5',
    host: 'proxy.local',
    port: 1080,
    username: 'user',
    password: 'pass',
  });
  assert.equal(parseProxy('http://inline:secret@proxy.local:8080').username, 'inline');
  assert.equal(parseProxy('http://inline:secret@proxy.local:8080', 'other').username, 'other');
  assert.equal(parseProxy('http://[::1]:8080').host, '::1');
  assert.equal(parseProxy(''), null);
  assert.throws(() => parseProxy('ftp://proxy:21'), ProxyChainError);
  assert.throws(() => parseProxy('http://proxy'), ProxyChainError);
  assert.throws(() => parseProxy('http://:8080'), ProxyChainError);
});

test('a CONNECT target and an absolute url are understood', () => {
  assert.deepEqual(splitHostPort('example.com:443'), { host: 'example.com', port: 443 });
  assert.deepEqual(splitHostPort('[::1]:443'), { host: '::1', port: 443 });
  assert.throws(() => splitHostPort('example.com'), ProxyChainError);
  assert.throws(() => splitHostPort('example.com:https'), ProxyChainError);
  assert.deepEqual(splitAbsoluteUrl('http://example.com/a?b=1'), {
    host: 'example.com',
    port: 80,
    path: '/a?b=1',
  });
  assert.deepEqual(splitAbsoluteUrl('https://example.com'), {
    host: 'example.com',
    port: 443,
    path: '/',
  });
  assert.throws(() => splitAbsoluteUrl('/relative'), ProxyChainError);
});

test('a chain without a proxy is refused', () => {
  assert.throws(() => new ProxyChain(''), ProxyChainError);
});

test('the kernel reaches its target over an HTTP proxy with a credential', async () => {
  const echo = echoServer();
  const echoPort = await listen(echo);
  const proxy = httpProxy({ username: 'user', password: 'pass' });
  const proxyPort = await listen(proxy);
  const chain = new ProxyChain(`http://127.0.0.1:${proxyPort}`, 'user', 'pass');
  const address = await chain.start();
  try {
    const socket = await connectTo(address);
    socket.write(
      `CONNECT 127.0.0.1:${echoPort} HTTP/1.1\r\nHost: 127.0.0.1:${echoPort}\r\n\r\n`
    );
    const { head } = await readHeader(socket);
    assert.match(head, /^HTTP\/1\.1 200 Connection established/);
    socket.write('ping');
    const [data] = await once(socket, 'data');
    assert.equal(data.toString(), 'ping');
    socket.destroy();
  } finally {
    await chain.stop();
    await close(proxy);
    await close(echo);
  }
});

test('a wrong credential closes the connection instead of tunnelling', async () => {
  const echo = echoServer();
  const echoPort = await listen(echo);
  const proxy = httpProxy({ username: 'user', password: 'pass' });
  const proxyPort = await listen(proxy);
  const chain = new ProxyChain(`http://127.0.0.1:${proxyPort}`, 'user', 'wrong');
  const address = await chain.start();
  try {
    const socket = await connectTo(address);
    socket.write(
      `CONNECT 127.0.0.1:${echoPort} HTTP/1.1\r\nHost: 127.0.0.1:${echoPort}\r\n\r\n`
    );
    await assert.rejects(() => readHeader(socket));
    socket.destroy();
  } finally {
    await chain.stop();
    await close(proxy);
    await close(echo);
  }
});

test('the kernel reaches its target over a SOCKS5 proxy', async () => {
  const echo = echoServer();
  const echoPort = await listen(echo);
  const proxy = socks5Server();
  const proxyPort = await listen(proxy);
  const chain = new ProxyChain(`socks5://127.0.0.1:${proxyPort}`);
  const address = await chain.start();
  try {
    const socket = await connectTo(address);
    socket.write(
      `CONNECT 127.0.0.1:${echoPort} HTTP/1.1\r\nHost: 127.0.0.1:${echoPort}\r\n\r\n`
    );
    const { head } = await readHeader(socket);
    assert.match(head, /^HTTP\/1\.1 200/);
    socket.write('over-socks');
    const [data] = await once(socket, 'data');
    assert.equal(data.toString(), 'over-socks');
    socket.destroy();
  } finally {
    await chain.stop();
    await close(proxy);
    await close(echo);
  }
});

test('a plain request falls back to the proxy when a tunnel is refused', async () => {
  const proxy = plainProxy();
  const proxyPort = await listen(proxy);
  const chain = new ProxyChain(`http://127.0.0.1:${proxyPort}`, 'user', 'pass');
  const address = await chain.start();
  try {
    const socket = await connectTo(address);
    socket.write('GET http://127.0.0.1:1/path?q=1 HTTP/1.1\r\nHost: 127.0.0.1:1\r\n\r\n');
    const answer = await readToEnd(socket);
    assert.match(answer, /^HTTP\/1\.1 200 OK/);
    const body = JSON.parse(answer.split('\r\n\r\n')[1]);
    assert.equal(body.path, '/path?q=1');
    assert.equal(body.auth, `Basic ${Buffer.from('user:pass').toString('base64')}`);
  } finally {
    await chain.stop();
    await close(proxy);
  }
});

test('the chain carries a request over the preproxy to the proxy', async () => {
  const echo = echoServer();
  const echoPort = await listen(echo);
  const upstream = httpProxy({ username: 'up', password: 'upsecret' });
  const upstreamPort = await listen(upstream);
  const preproxy = socks5Server();
  const preproxyPort = await listen(preproxy);
  const chain = new ProxyChain(
    `http://127.0.0.1:${upstreamPort}`,
    'up',
    'upsecret',
    `socks5://127.0.0.1:${preproxyPort}`
  );
  const address = await chain.start();
  try {
    const socket = await connectTo(address);
    socket.write(
      `CONNECT 127.0.0.1:${echoPort} HTTP/1.1\r\nHost: 127.0.0.1:${echoPort}\r\n\r\n`
    );
    const { head } = await readHeader(socket);
    assert.match(head, /^HTTP\/1\.1 200/);
    socket.write('two-hops');
    const [data] = await once(socket, 'data');
    assert.equal(data.toString(), 'two-hops');
    socket.destroy();
  } finally {
    await chain.stop();
    await close(preproxy);
    await close(upstream);
    await close(echo);
  }
});

test('a stopped chain cannot be asked for its address', async () => {
  const proxy = httpProxy();
  await listen(proxy);
  const chain = new ProxyChain('http://127.0.0.1:1');
  const address = await chain.start();
  assert.match(address, /^127\.0\.0\.1:\d+$/);
  await chain.stop();
  assert.throws(() => chain.address, ProxyChainError);
  await close(proxy);
});
