/**
 * Chained proxy for the kernel of an environment.
 *
 * The kernel is pointed at a local proxy of this process, that proxy reaches the
 * proxy of the environment over the preproxy, and the address the world sees
 * stays the one of the proxy of the environment. The preproxy only carries the
 * connection to it, so it never changes where the environment appears to come
 * from. The chain lives inside the launcher, so the kernel needs no new switch
 * and the credential of the preproxy never leaves this machine.
 *
 * This is the same chain the desktop client runs (`manager/proxy_chain.py`).
 */

import net from 'node:net';
import tls from 'node:tls';
import { domainToASCII } from 'node:url';

import { ProxyChainError } from './errors.js';

const CONNECT_TIMEOUT = 30_000;
const BUFFER_SIZE = 65_536;
const MAX_HEADER = 65_536;
const CRLF = Buffer.from('\r\n');
const HEADER_END = Buffer.from('\r\n\r\n');

/** Parse a proxy address the way the desktop client parses it. */
export function parseProxy(server, username = '', password = '') {
  const text = String(server || '').trim();
  if (!text) return null;
  let url;
  try {
    url = new URL(text.includes('://') ? text : `http://${text}`);
  } catch {
    throw new ProxyChainError(`无法理解代理地址 ${text}`);
  }
  const scheme = String(url.protocol || 'http:').replace(':', '').toLowerCase();
  if (!['http', 'https', 'socks5', 'socks5h'].includes(scheme)) {
    throw new ProxyChainError('代理协议只支持 HTTP、HTTPS 与 SOCKS5');
  }
  const host = String(url.hostname || '').replace(/^\[/, '').replace(/\]$/, '');
  if (!host) throw new ProxyChainError('代理地址缺少主机');
  const port = url.port ? Number(url.port) : 0;
  if (!port) throw new ProxyChainError('代理地址缺少端口');
  // A proxy that carries a name in its address keeps it, because the name
  // belongs to the proxy. The name that is given apart wins over it.
  return {
    scheme,
    host,
    port,
    username: String(username || url.username || ''),
    password: String(password || url.password || ''),
  };
}

function isIpLiteral(host) {
  const text = String(host || '');
  if (text.includes(':')) {
    return [...text].every((part) => '0123456789abcdefABCDEF:.'.includes(part));
  }
  return text.replace(/\./g, '').length > 0 && /^\d+$/.test(text.replace(/\./g, ''));
}

/** A socket with a read buffer, so a message can be read to its exact end. */
class Conn {
  constructor(socket, { deadline = null } = {}) {
    this.socket = socket;
    this.buffer = Buffer.alloc(0);
    this.ended = false;
    this.error = null;
    this.deadline = deadline;
    this.waiters = [];
    socket.on('data', (chunk) => {
      this.buffer = Buffer.concat([this.buffer, chunk]);
      this._wake();
    });
    socket.on('end', () => {
      this.ended = true;
      this._wake();
    });
    socket.on('close', () => {
      this.ended = true;
      this._wake();
    });
    socket.on('error', (err) => {
      this.error = err;
      this._wake();
    });
  }

  _wake() {
    const waiters = this.waiters;
    this.waiters = [];
    for (const resolve of waiters) resolve();
  }

  _fail() {
    if (this.error) throw new ProxyChainError(`连接出错：${this.error.message}`);
    throw new ProxyChainError('连接在回应之前就断了');
  }

  async _wait() {
    if (this.deadline !== null && Date.now() > this.deadline) {
      this.destroy();
      throw new ProxyChainError('代理握手超时');
    }
    await new Promise((resolve, reject) => {
      const timer =
        this.deadline === null
          ? null
          : setTimeout(() => {
              this.destroy();
              reject(new ProxyChainError('代理握手超时'));
            }, Math.max(0, this.deadline - Date.now()));
      this.waiters.push(() => {
        if (timer) clearTimeout(timer);
        resolve();
      });
    });
  }

  /** Read up to `max` bytes, or null when the connection ended. */
  async readUpTo(max = BUFFER_SIZE) {
    for (;;) {
      if (this.buffer.length) {
        const out = this.buffer.subarray(0, max);
        this.buffer = this.buffer.subarray(out.length);
        return out;
      }
      if (this.error) this._fail();
      if (this.ended) return null;
      await this._wait();
    }
  }

  /** Read exactly `count` bytes. */
  async readExact(count) {
    while (this.buffer.length < count) {
      if (this.error) this._fail();
      if (this.ended) throw new ProxyChainError('连接在回应之前就断了');
      await this._wait();
    }
    const out = this.buffer.subarray(0, count);
    this.buffer = this.buffer.subarray(count);
    return out;
  }

  /**
   * Read a message that ends with an empty line.
   *
   * The header and the bytes that came after it are returned apart, because a
   * socket hands over the body of a message together with its header and
   * neither part may be lost.
   */
  async readHeader(initial = Buffer.alloc(0)) {
    let data = initial;
    while (data.indexOf(HEADER_END) === -1) {
      const chunk = await this.readUpTo(4096);
      if (chunk === null) throw new ProxyChainError('连接在回应之前就断了');
      data = Buffer.concat([data, chunk]);
      if (data.length > MAX_HEADER) throw new ProxyChainError('回应的头部过长');
    }
    const index = data.indexOf(HEADER_END);
    return { head: data.subarray(0, index + 4), rest: data.subarray(index + 4) };
  }

  write(data) {
    return new Promise((resolve, reject) => {
      this.socket.write(data, (err) => (err ? reject(err) : resolve()));
    });
  }

  end() {
    try {
      this.socket.end();
    } catch {
      // The socket is gone already.
    }
  }

  destroy() {
    try {
      this.socket.destroy();
    } catch {
      // The socket is gone already.
    }
  }
}

/** Open a plain connection to an address. */
function tcpConnect(host, port, timeout = CONNECT_TIMEOUT) {
  return new Promise((resolve, reject) => {
    const socket = net.connect({ host, port });
    const timer = setTimeout(() => {
      socket.destroy();
      reject(new ProxyChainError(`无法连接到 ${host}:${port}（超时）`));
    }, timeout);
    socket.once('connect', () => {
      clearTimeout(timer);
      socket.setNoDelay(true);
      socket.removeAllListeners('error');
      resolve(socket);
    });
    socket.once('error', (err) => {
      clearTimeout(timer);
      reject(new ProxyChainError(`无法连接到 ${host}:${port}（${err.message}）`));
    });
  });
}

/** Turn a connection into a tunnel to one address over SOCKS5. */
async function socks5Connect(conn, host, port, username = '', password = '') {
  const methods = username ? Buffer.from([0x00, 0x02]) : Buffer.from([0x00]);
  await conn.write(Buffer.concat([Buffer.from([0x05, methods.length]), methods]));
  const reply = await conn.readExact(2);
  if (reply[0] !== 5) throw new ProxyChainError('SOCKS5 代理的回应不正确');
  if (reply[1] === 2) {
    // The credential travels as two fields that each carry their own length,
    // the way RFC 1929 asks for it. One field that holds "user:password" is read
    // by the proxy as a user name alone, and the proxy then waits for a length
    // that never arrives.
    const uname = Buffer.from(username, 'utf8');
    const passwd = Buffer.from(password, 'utf8');
    if (uname.length > 255 || passwd.length > 255) {
      throw new ProxyChainError('SOCKS5 代理的账号或密码过长');
    }
    await conn.write(
      Buffer.concat([
        Buffer.from([0x01, uname.length]),
        uname,
        Buffer.from([passwd.length]),
        passwd,
      ])
    );
    const auth = await conn.readExact(2);
    if (auth[1] !== 0) throw new ProxyChainError('SOCKS5 代理拒绝了账号密码');
  } else if (reply[1] !== 0) {
    throw new ProxyChainError('SOCKS5 代理要求了不支持的认证方式');
  }
  let name;
  if (isIpLiteral(host)) {
    name = Buffer.from(host, 'ascii');
  } else {
    const ascii = domainToASCII(host);
    if (!ascii) throw new ProxyChainError(`无法理解代理目标 ${host}`);
    name = Buffer.from(ascii, 'ascii');
  }
  if (name.length > 255) throw new ProxyChainError('SOCKS5 代理的主机名过长');
  const portBytes = Buffer.alloc(2);
  portBytes.writeUInt16BE(port);
  await conn.write(
    Buffer.concat([Buffer.from([0x05, 0x01, 0x00, 0x03, name.length]), name, portBytes])
  );
  const answer = await conn.readExact(4);
  if (answer[1] !== 0) throw new ProxyChainError('SOCKS5 代理拒绝了这次连接');
  const kind = answer[3];
  if (kind === 1) {
    await conn.readExact(4);
  } else if (kind === 3) {
    const length = (await conn.readExact(1))[0];
    await conn.readExact(length);
  } else if (kind === 4) {
    await conn.readExact(16);
  } else {
    throw new ProxyChainError('SOCKS5 代理的回应里没有地址');
  }
  await conn.readExact(2);
  return conn;
}

/** Turn a connection into a tunnel to one address over an HTTP proxy. */
async function httpConnect(conn, host, port, username = '', password = '') {
  let request = `CONNECT ${host}:${port} HTTP/1.1\r\nHost: ${host}:${port}\r\n`;
  if (username) {
    const secret = Buffer.from(`${username}:${password}`, 'utf8').toString('base64');
    request += `Proxy-Authorization: Basic ${secret}\r\n`;
  }
  request += 'Proxy-Connection: Keep-Alive\r\n\r\n';
  await conn.write(Buffer.from(request, 'utf8'));
  const { head } = await conn.readHeader();
  const status = head.toString('latin1').split('\r\n')[0].split(' ').slice(1, 2);
  if (!status.length || status[0] !== '200') {
    const code = status.length ? status[0] : '未知';
    throw new ProxyChainError(`代理拒绝了这次连接（HTTP ${code}）`);
  }
  return conn;
}

/** Return the host and the port of a CONNECT target. */
export function splitHostPort(target) {
  const text = String(target || '').trim();
  let host;
  let port;
  if (text.startsWith('[')) {
    const close = text.indexOf(']');
    host = text.slice(1, close === -1 ? text.length : close);
    port = text.slice(close === -1 ? text.length : close + 1).replace(/^:/, '');
  } else {
    const colon = text.lastIndexOf(':');
    host = colon === -1 ? '' : text.slice(0, colon);
    port = colon === -1 ? text : text.slice(colon + 1);
  }
  if (!host || !/^\d+$/.test(port)) {
    throw new ProxyChainError(`无法理解连接目标 ${target}`);
  }
  return { host, port: Number(port) };
}

/** Return the host, the port and the path of an absolute url. */
export function splitAbsoluteUrl(target) {
  let url;
  try {
    url = new URL(String(target || ''));
  } catch {
    throw new ProxyChainError(`无法理解请求目标 ${target}`);
  }
  const host = String(url.hostname || '').replace(/^\[/, '').replace(/\]$/, '');
  if (!host) throw new ProxyChainError(`无法理解请求目标 ${target}`);
  const port = url.port ? Number(url.port) : url.protocol === 'https:' ? 443 : 80;
  let path = url.pathname || '/';
  if (url.search) path += url.search;
  return { host, port, path };
}

/** Copy one direction of a tunnel until it ends. */
async function pump(source, destination) {
  try {
    for (;;) {
      const data = await source.readUpTo(BUFFER_SIZE);
      if (data === null) break;
      await destination.write(data);
    }
  } catch {
    // The tunnel ended on one side.
  } finally {
    destination.end();
  }
}

/** Carry a message that is divided into chunks. */
async function relayChunked(upstream, client, rest = Buffer.alloc(0)) {
  let buffer = rest;
  for (;;) {
    while (buffer.indexOf(CRLF) === -1) {
      const data = await upstream.readUpTo(4096);
      if (data === null) {
        if (buffer.length) await client.write(buffer);
        return;
      }
      buffer = Buffer.concat([buffer, data]);
    }
    const index = buffer.indexOf(CRLF);
    const line = buffer.subarray(0, index);
    buffer = buffer.subarray(index + 2);
    await client.write(Buffer.concat([line, CRLF]));
    const text = line.toString('latin1').trim().split(';')[0] || '0';
    const size = Number.parseInt(text, 16);
    if (!Number.isFinite(size)) throw new ProxyChainError('无法理解分块长度');
    if (size === 0) break;
    while (buffer.length < size + 2) {
      const data = await upstream.readUpTo(4096);
      if (data === null) {
        await client.write(buffer);
        return;
      }
      buffer = Buffer.concat([buffer, data]);
    }
    await client.write(buffer.subarray(0, size + 2));
    buffer = buffer.subarray(size + 2);
  }
  while (buffer.indexOf(HEADER_END) === -1) {
    const data = await upstream.readUpTo(4096);
    if (data === null) break;
    buffer = Buffer.concat([buffer, data]);
  }
  await client.write(buffer);
}

/** Send the answer of the proxy to the kernel and read it to its end. */
async function relayResponse(upstream, client, rest = Buffer.alloc(0)) {
  const { head, rest: remainder } = await upstream.readHeader(rest);
  await client.write(head);
  let length = null;
  let chunked = false;
  for (const line of head.toString('latin1').toLowerCase().split('\r\n')) {
    if (line.startsWith('content-length:')) {
      length = Number.parseInt(line.split(':')[1].trim() || '0', 10);
    } else if (line.includes('transfer-encoding:') && line.includes('chunked')) {
      chunked = true;
    }
  }
  if (length !== null && Number.isFinite(length)) {
    let remaining = length - remainder.length;
    if (remainder.length) await client.write(remainder);
    while (remaining > 0) {
      const data = await upstream.readUpTo(Math.min(BUFFER_SIZE, remaining));
      if (data === null) break;
      await client.write(data);
      remaining -= data.length;
    }
  } else if (chunked) {
    await relayChunked(upstream, client, remainder);
  } else {
    if (remainder.length) await client.write(remainder);
    for (;;) {
      const data = await upstream.readUpTo(BUFFER_SIZE);
      if (data === null) break;
      await client.write(data);
    }
  }
}

function splitLines(head) {
  const body = head.subarray(head.length - 4).equals(HEADER_END)
    ? head.subarray(0, head.length - 4)
    : head;
  return body.toString('latin1').split('\r\n');
}

function joinLines(lines) {
  return Buffer.from(`${lines.join('\r\n')}\r\n\r\n`, 'latin1');
}

/** Rewrite the request line of a header for a tunnel of a SOCKS5 proxy. */
function replaceRequestLine(head, path) {
  const lines = splitLines(head);
  const parts = lines[0].split(' ');
  if (parts.length >= 3) {
    lines[0] = [parts[0], path, parts.slice(2).join(' ')].join(' ');
  }
  return joinLines(lines);
}

/** Add the credential of an HTTP proxy to the header of a request. */
function withProxyAuthorization(head, proxy) {
  const lines = splitLines(head).filter(
    (line) => !line.toLowerCase().startsWith('proxy-authorization:')
  );
  if (proxy.username) {
    const secret = Buffer.from(`${proxy.username}:${proxy.password}`, 'utf8').toString('base64');
    lines.push(`Proxy-Authorization: Basic ${secret}`);
  }
  return joinLines(lines);
}

/**
 * A local proxy that reaches the proxy of an environment over a second hop.
 */
export class ProxyChain {
  constructor(
    upstream,
    upstreamUsername = '',
    upstreamPassword = '',
    preproxy = '',
    preproxyUsername = '',
    preproxyPassword = ''
  ) {
    this.upstream = parseProxy(upstream, upstreamUsername, upstreamPassword);
    this.preproxy = String(preproxy || '').trim()
      ? parseProxy(preproxy, preproxyUsername, preproxyPassword)
      : null;
    if (!this.upstream) throw new ProxyChainError('缺少环境代理');
    this._server = null;
    this._port = 0;
    this._connections = new Set();
    this._channels = new Set();
    this._stopped = false;
  }

  /** The address the kernel is pointed at. */
  get address() {
    if (!this._server) throw new ProxyChainError('代理链还没有启动');
    return `127.0.0.1:${this._port}`;
  }

  /** Listen on a free port of this machine and return the address. */
  start() {
    if (this._server) return Promise.resolve(this.address);
    this._stopped = false;
    return new Promise((resolve, reject) => {
      const server = net.createServer((socket) => {
        this._handle(socket).catch(() => {});
      });
      server.once('error', reject);
      server.listen(0, '127.0.0.1', () => {
        server.removeListener('error', reject);
        this._server = server;
        this._port = server.address().port;
        resolve(this.address);
      });
    });
  }

  /** Close the proxy and every connection it still holds. */
  async stop() {
    this._stopped = true;
    const server = this._server;
    this._server = null;
    if (server) {
      await new Promise((resolve) => server.close(() => resolve()));
    }
    const sockets = [...this._connections, ...this._channels];
    this._connections.clear();
    this._channels.clear();
    for (const item of sockets) {
      if (item instanceof Conn) item.destroy();
      else item.destroy();
    }
  }

  _carry(channel) {
    this._channels.add(channel);
    return channel;
  }

  _release(channel) {
    this._channels.delete(channel);
  }

  async _handle(socket) {
    this._connections.add(socket);
    socket.setNoDelay(true);
    const conn = new Conn(socket, { deadline: Date.now() + CONNECT_TIMEOUT });
    try {
      const { head, rest } = await conn.readHeader();
      const parts = head.toString('latin1').split('\r\n')[0].trim().split(/\s+/);
      if (parts.length < 3) throw new ProxyChainError('请求行不正确');
      const method = parts[0].toUpperCase();
      const target = parts[1];
      // The handshake is over, so from here on the connection only carries
      // traffic and waits for as long as that traffic needs.
      conn.deadline = null;
      if (method === 'CONNECT') await this._tunnel(conn, target);
      else await this._forward(conn, head, rest, target);
    } catch {
      // A connection that could not be served is closed without an answer.
    } finally {
      this._connections.delete(socket);
      conn.destroy();
    }
  }

  async _secure(socket, proxy) {
    if (proxy.scheme !== 'https') return socket;
    return new Promise((resolve, reject) => {
      const secure = tls.connect({ socket, servername: proxy.host });
      secure.once('secureConnect', () => resolve(secure));
      secure.once('error', (err) => {
        socket.destroy();
        reject(new ProxyChainError(`无法与代理建立 TLS：${err.message}`));
      });
    });
  }

  /** Open a channel that ends at the proxy of the environment. */
  async _openToUpstream() {
    const deadline = Date.now() + CONNECT_TIMEOUT;
    if (!this.preproxy) {
      const base = await this._secure(
        await tcpConnect(this.upstream.host, this.upstream.port),
        this.upstream
      );
      return new Conn(base, { deadline });
    }
    const base = await this._secure(
      await tcpConnect(this.preproxy.host, this.preproxy.port),
      this.preproxy
    );
    const conn = new Conn(base, { deadline });
    if (['socks5', 'socks5h'].includes(this.preproxy.scheme)) {
      return socks5Connect(
        conn,
        this.upstream.host,
        this.upstream.port,
        this.preproxy.username,
        this.preproxy.password
      );
    }
    return httpConnect(
      conn,
      this.upstream.host,
      this.upstream.port,
      this.preproxy.username,
      this.preproxy.password
    );
  }

  /** Open a channel that ends at the target of the request. */
  async _openToTarget(host, port) {
    const channel = await this._openToUpstream();
    try {
      if (['socks5', 'socks5h'].includes(this.upstream.scheme)) {
        await socks5Connect(channel, host, port, this.upstream.username, this.upstream.password);
      } else {
        await httpConnect(channel, host, port, this.upstream.username, this.upstream.password);
      }
      // The channel is whole, so from here on it only carries traffic. The
      // deadline that guarded the handshake must not stay on it: a page that
      // takes its time to answer, a stream that waits between two messages and
      // a tunnel the kernel keeps between two requests would all be cut off.
      channel.deadline = null;
      return channel;
    } catch (exc) {
      channel.destroy();
      throw exc;
    }
  }

  /** Carry a CONNECT request of the kernel to the target. */
  async _tunnel(connection, target) {
    const { host, port } = splitHostPort(target);
    const channel = this._carry(await this._openToTarget(host, port));
    try {
      await connection.write(Buffer.from('HTTP/1.1 200 Connection established\r\n\r\n'));
      const up = pump(connection, channel);
      await pump(channel, connection);
      await Promise.race([up, new Promise((resolve) => setTimeout(resolve, 5000))]);
    } finally {
      this._release(channel);
      channel.destroy();
    }
  }

  /**
   * Carry a plain request of the kernel to the target.
   *
   * The request travels over a tunnel to the target, the same way a secure page
   * does, because a proxy of the library often only serves tunnels. A proxy that
   * refuses a tunnel to a plain page is asked again in the plain way of an HTTP
   * proxy.
   */
  async _forward(connection, head, body, target) {
    const { host, port, path } = splitAbsoluteUrl(target);
    let channel;
    try {
      channel = await this._openToTarget(host, port);
    } catch (exc) {
      if (!(exc instanceof ProxyChainError)) throw exc;
      channel = this._carry(await this._openToUpstream());
      try {
        channel.deadline = null;
        await channel.write(
          Buffer.concat([withProxyAuthorization(head, this.upstream), body])
        );
        await relayResponse(channel, connection);
      } finally {
        this._release(channel);
        channel.destroy();
      }
      return;
    }
    this._carry(channel);
    try {
      await channel.write(Buffer.concat([replaceRequestLine(head, path), body]));
      await relayResponse(channel, connection);
    } finally {
      this._release(channel);
      channel.destroy();
    }
  }
}
