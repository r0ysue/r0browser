/**
 * CDP isolated worlds for every frame of a page (main, same-process, OOPIF).
 *
 * Each frame gets one isolated world per document, created through
 * `Page.createIsolatedWorld` on the CDP session that owns the frame. Into that
 * world we install Playwright's InjectedScript (see injected.js) and a small
 * helper object (see worldHelpers.js):
 *
 * - frame <-> CDP frame id mapping uses `Page.getFrameTree` only;
 * - iframe owner elements are reached via `DOM.getFrameOwner` +
 *   `DOM.resolveNode` straight into the parent frame's isolated world;
 * - elements are kept in a world-local registry and addressed by integer ids.
 *
 * Every DOM read of the humanized layer happens here, never through
 * `page.evaluate` on the page's main world.
 *
 * Ported from CloakBrowser (`js/src/human/world.ts`).
 * MIT License — Copyright (c) 2026 CloakHQ.
 */

import { AsyncLocalStorage } from 'node:async_hooks';

import { GLOBAL, buildInstallJs, findInjectedLiteral } from './injected.js';
import { HELPERS, HELPERS_JS } from './worldHelpers.js';

export { HELPERS };

let decodedSource = null;

export class StealthWorldError extends Error {
  constructor(message) {
    super(message);
    this.name = 'StealthWorldError';
  }
}

export class StaleElement extends Error {
  constructor() {
    super('element is not attached to the DOM');
    this.name = 'StaleElement';
  }
}

export const DEBUG = /\br0browser\b/.test(process.env.DEBUG ?? '');

/**
 * A browser call got no answer within the action's timeout: the page stopped
 * answering, e.g. an onchange running a synchronous XHR (#619). Every catch
 * that falls back or retries must rethrow it; the patch layer turns it into
 * Playwright's TimeoutError.
 */
export class PageStalled extends Error {
  constructor() {
    super('the page stopped answering');
    this.name = 'PageStalled';
  }
}

/**
 * The humanized action in progress: its timeout (ms, 0 = no limit) and whether
 * the page stopped answering.
 */
export const ACTION = new AsyncLocalStorage();

/**
 * Await one browser call, bounded by the action's timeout: pauses and typing
 * between calls never count, only a call the page does not answer. Once the
 * page stopped answering, later calls (key / mouse releases on the way out)
 * are still sent, but not waited on, and do not throw again.
 */
export async function bounded(call) {
  const act = ACTION.getStore();
  // Beyond setTimeout's range (2^31-1 ms) Node would fire at once: treat it as no limit.
  if (!act || !act.timeout || act.timeout > 2 ** 31 - 1) return call;
  const STALLED = Symbol('stalled');
  let timer;
  try {
    const r = await Promise.race([
      call,
      new Promise((res) => {
        timer = setTimeout(res, act.stalled ? 0 : act.timeout, STALLED);
        timer.unref(); // a pending bound never keeps Node alive on its own
      }),
    ]);
    if (r !== STALLED) return r;
  } finally {
    clearTimeout(timer);
  }
  // Abandoned: an answer that still comes arrives after the action gave up.
  call.catch((e) => {
    if (DEBUG) console.debug(`[r0browser] browser call failed after the page stalled: ${e}`);
  });
  // The action already failed and is unwinding: this cleanup call was sent;
  // nothing waits for it, and every release in a cleanup loop still goes out.
  if (act.stalled) return undefined;
  act.stalled = true;
  throw new PageStalled();
}

/** `obj` with every method that returns a promise going through `bounded`. */
export function boundedCalls(obj) {
  return new Proxy(obj, {
    get(target, key, receiver) {
      const v = Reflect.get(target, key, receiver);
      if (typeof v !== 'function') return v;
      return (...args) => {
        const r = v.apply(target, args);
        return r instanceof Promise ? bounded(r) : r;
      };
    },
  });
}

const STALE_MARKERS = [
  'Cannot find context',
  'Execution context was destroyed',
  'Inspected target navigated',
  'cloak:stale-world',
  'Cannot find default execution context',
];
const isStale = (e) => STALE_MARKERS.some((s) => String(e?.message ?? e).includes(s));

export function intersect(a, b) {
  const x0 = Math.max(a.x, b.x);
  const y0 = Math.max(a.y, b.y);
  const x1 = Math.min(a.x + a.width, b.x + b.width);
  const y1 = Math.min(a.y + a.height, b.y + b.height);
  return { x: x0, y: y0, width: Math.max(0, x1 - x0), height: Math.max(0, y1 - y0) };
}

function isDescendant(frame, ancestor) {
  for (let p = frame.parentFrame(); p; p = p.parentFrame()) if (p === ancestor) return true;
  return false;
}

function findNode(tree, cdpId) {
  if (tree.frame.id === cdpId) return tree;
  for (const c of tree.childFrames ?? []) {
    const f = findNode(c, cdpId);
    if (f) return f;
  }
  return null;
}

/**
 * Pick the CDP child frame for a Playwright frame. Playwright and CDP list
 * child frames in attach order; frames sharing the same url are matched by
 * their position within that group. The name is not part of the key: page JS
 * can set window.name, which CDP reports but Playwright never refreshes.
 */
export function matchChild(frame, parent, kids) {
  const keyPw = (f) => f.url();
  const keyCdp = (k) => (k.url ?? '') + (k.urlFragment ?? '');
  const want = keyPw(frame);
  const cands = kids.filter((k) => keyCdp(k) === want);
  const siblings = parent.childFrames();
  const peers = siblings.filter((f) => keyPw(f) === want);
  if (cands.length && peers.includes(frame) && cands.length === peers.length) {
    return cands[peers.indexOf(frame)].id;
  }
  if (cands.length === 1) return cands[0].id;
  if (kids.length === siblings.length && siblings.includes(frame)) return kids[siblings.indexOf(frame)].id;
  return null;
}

async function release(session, objectId) {
  try {
    await session.send('Runtime.releaseObject', { objectId });
  } catch (e) {
    if (e instanceof PageStalled) throw e;
    // gone
  }
}

/** Isolated worlds for all frames of one Playwright page. */
export class Worlds {
  constructor(page) {
    this.page = page;
    this._session = null;
    this._sessionP = null;
    this.frames = new Map();
    this.locating = new Map();
    this.lock = Promise.resolve();
    try {
      page.on('framenavigated', (f) => this.invalidate(f));
      page.on('framedetached', (f) => this.invalidate(f));
    } catch {
      // emitter missing in mocks
    }
  }

  // -- sessions / frame mapping -------------------------------------------

  async session() {
    if (this._session) return this._session;
    if (!this._sessionP) {
      this._sessionP = bounded(this.page.context().newCDPSession(this.page)).then(boundedCalls);
    }
    try {
      this._session = await this._sessionP;
    } finally {
      this._sessionP = null;
    }
    return this._session;
  }

  /** Forget worlds of `frame` and its descendants (all when undefined). */
  invalidate(frame) {
    if (!frame) {
      this.frames.clear();
      return;
    }
    for (const f of [...this.frames.keys()]) {
      if (f === frame || isDescendant(f, frame)) this.frames.delete(f);
    }
  }

  async locate(frame) {
    const rec = this.frames.get(frame);
    if (rec) return rec;
    const pending = this.locating.get(frame);
    if (pending) return pending;
    const p = (async () => {
      if (frame.isDetached()) throw new Error('Frame was detached');
      const parent = frame.parentFrame();
      let r;
      if (!parent) {
        const session = await this.session();
        const tree = await session.send('Page.getFrameTree');
        r = { session, cdpId: tree.frameTree.frame.id, ctx: null };
      } else {
        r = await this.locateChild(frame, parent);
      }
      this.frames.set(frame, r);
      return r;
    })();
    this.locating.set(frame, p);
    try {
      return await p;
    } finally {
      this.locating.delete(frame);
    }
  }

  async locateChild(frame, parent) {
    let own = null;
    try {
      // out-of-process iframe: it has its own target/session
      own = boundedCalls(await bounded(this.page.context().newCDPSession(frame)));
    } catch (e) {
      if (e instanceof PageStalled) throw e;
      own = null;
    }
    if (own) {
      const tree = await own.send('Page.getFrameTree');
      return { session: own, cdpId: tree.frameTree.frame.id, ctx: null };
    }
    const prec = await this.locate(parent);
    const tree = await prec.session.send('Page.getFrameTree');
    const node = findNode(tree.frameTree, prec.cdpId);
    const kids = (node?.childFrames ?? []).map((k) => k.frame);
    const cdpId = matchChild(frame, parent, kids);
    if (!cdpId) throw new Error('r0browser humanize: could not map the frame to a CDP frame');
    return { session: prec.session, cdpId, ctx: null };
  }

  async frameForCdpId(parent, cdpId) {
    for (const child of parent.childFrames()) {
      try {
        if ((await this.locate(child)).cdpId === cdpId) return child;
      } catch (e) {
        if (e instanceof PageStalled) throw e;
        // skip
      }
    }
    return null;
  }

  // -- world lifecycle ----------------------------------------------------

  async ready(frame) {
    const rec = await this.locate(frame);
    if (rec.ctx !== null) return rec;
    const run = this.lock.then(async () => {
      if (rec.ctx !== null) return;
      const res = await rec.session.send('Page.createIsolatedWorld', {
        frameId: rec.cdpId,
        worldName: '',
        grantUniveralAccess: true,
      });
      const ctx = res.executionContextId;
      await this.install(rec.session, ctx);
      rec.ctx = ctx;
    });
    this.lock = run.catch(() => undefined);
    await run;
    return rec;
  }

  async install(session, ctx) {
    if (decodedSource === null) decodedSource = await Worlds.rawEval(session, ctx, findInjectedLiteral());
    await Worlds.rawEval(session, ctx, buildInstallJs(decodedSource));
    await Worlds.rawEval(session, ctx, HELPERS_JS);
  }

  static async rawEval(session, ctx, expression, byValue = true) {
    const res = await session.send('Runtime.evaluate', {
      expression,
      contextId: ctx,
      returnByValue: byValue,
      awaitPromise: true,
    });
    if (res.exceptionDetails) {
      const det = res.exceptionDetails;
      const desc = det.exception?.description || det.text || '';
      if (desc.includes('cloak:stale-element')) throw new StaleElement();
      throw new StealthWorldError(
        `r0browser humanize: isolated-world script failed: ${desc.split('\n')[0]}`
      );
    }
    return byValue ? res.result?.value : res.result;
  }

  // -- evaluation ---------------------------------------------------------

  /** Evaluate in `frame`'s isolated world; recreate the world once if stale. */
  async evaluate(frame, expression, byValue = true) {
    for (let attempt = 0; attempt < 2; attempt++) {
      const rec = await this.ready(frame);
      try {
        return await Worlds.rawEval(rec.session, rec.ctx, expression, byValue);
      } catch (e) {
        if (e instanceof StaleElement) throw e;
        if (attempt === 0 && isStale(e)) {
          rec.ctx = null;
          continue;
        }
        throw e;
      }
    }
    throw new StealthWorldError('r0browser humanize: isolated world unavailable');
  }

  call(frame, method, ...args) {
    return this.evaluate(
      frame,
      `${HELPERS}.${method}(${args.map((a) => JSON.stringify(a)).join(', ')})`
    );
  }

  async elementObjectId(frame, id) {
    const rec = await this.ready(frame);
    const obj = await Worlds.rawEval(rec.session, rec.ctx, `${HELPERS}.el(${Math.trunc(id)})`, false);
    return [rec.session, obj.objectId];
  }

  /**
   * Segments of a native date/time editor in visual order, with centres
   * relative to the input's border box. They live in the input's closed
   * user-agent shadow root; CDP's DOM domain (`pierce`) sees them without
   * running any script in the page.
   */
  async editorFields(frame, id) {
    const [session, objectId] = await this.elementObjectId(frame, id);
    let node;
    let own;
    try {
      node = (await session.send('DOM.describeNode', { objectId, depth: -1, pierce: true })).node;
      own = (await session.send('DOM.getBoxModel', { objectId })).model.border;
    } finally {
      await release(session, objectId);
    }
    const out = [];
    const walk = async (n) => {
      const attrs = n.attributes ?? [];
      let pseudo = '';
      for (let i = 0; i + 1 < attrs.length; i += 2) if (attrs[i] === 'pseudo') pseudo = attrs[i + 1];
      if (
        pseudo.startsWith('-webkit-datetime-edit-') &&
        pseudo.endsWith('-field') &&
        !pseudo.includes('wrapper')
      ) {
        const q = (await session.send('DOM.getBoxModel', { backendNodeId: n.backendNodeId })).model.border;
        out.push({
          kind: pseudo.slice('-webkit-datetime-edit-'.length, -'-field'.length),
          dx: (q[0] + q[2]) / 2 - own[0],
          dy: (q[1] + q[5]) / 2 - own[1],
        });
      }
      for (const c of [...(n.children ?? []), ...(n.shadowRoots ?? [])]) await walk(c);
    };
    await walk(node);
    out.sort((a, b) => Math.round(a.dy / 4) - Math.round(b.dy / 4) || a.dx - b.dx);
    return out;
  }

  /** Child frame owned by the <iframe> element `id` in `frame`. */
  async contentFrame(frame, id) {
    const [session, objectId] = await this.elementObjectId(frame, id);
    let node;
    try {
      node = (await session.send('DOM.describeNode', { objectId })).node;
    } finally {
      await release(session, objectId);
    }
    if (!node.frameId) return null;
    return this.frameForCdpId(frame, node.frameId);
  }

  // -- geometry across frames ---------------------------------------------

  /**
   * Call `declaration` with `this` = the frame's <iframe> element, inside the
   * parent frame's isolated world.
   */
  async ownerCall(frame, declaration, ...args) {
    const parent = frame.parentFrame();
    const rec = await this.locate(frame);
    const prec = await this.ready(parent);
    const owner = await prec.session.send('DOM.getFrameOwner', { frameId: rec.cdpId });
    const obj = (
      await prec.session.send('DOM.resolveNode', {
        backendNodeId: owner.backendNodeId,
        executionContextId: prec.ctx,
      })
    ).object;
    let res;
    try {
      res = await prec.session.send('Runtime.callFunctionOn', {
        objectId: obj.objectId,
        functionDeclaration: declaration,
        arguments: args.map((value) => ({ value })),
        returnByValue: true,
      });
    } finally {
      await release(prec.session, obj.objectId);
    }
    if (res.exceptionDetails) {
      throw new StealthWorldError('r0browser humanize: frame owner evaluation failed');
    }
    return res.result?.value;
  }

  async viewport() {
    const size = this.page.viewportSize();
    if (size && size.width) return { width: size.width, height: size.height };
    const doc = await this.call(this.page.mainFrame(), 'doc');
    return { width: doc.width, height: doc.height };
  }

  /**
   * `[offsetX, offsetY, clip]`: the frame's origin in viewport coordinates and
   * the visible part of it (intersection of all ancestor iframe content boxes
   * and the viewport).
   */
  async frameGeometry(frame) {
    const parent = frame.parentFrame();
    if (!parent) {
      const vp = await this.viewport();
      return [0, 0, { x: 0, y: 0, width: vp.width, height: vp.height }];
    }
    const [px, py, pclip] = await this.frameGeometry(parent);
    const box = await this.ownerCall(
      frame,
      `function () { return ${HELPERS}.ownerContent.call(this); }`
    );
    const ox = px + box.x;
    const oy = py + box.y;
    return [ox, oy, intersect(pclip, { x: ox, y: oy, width: box.width, height: box.height })];
  }

  /** Check that the viewport point hits each ancestor <iframe> owner. */
  async ownersHit(frame, vx, vy) {
    let child = frame;
    while (child.parentFrame()) {
      const [px, py] = await this.frameGeometry(child.parentFrame());
      const desc = await this.ownerCall(
        child,
        `function (x, y) { const r = globalThis.${GLOBAL}.expectHitTarget({ x, y }, this);` +
          ` return r === 'done' ? null : r.hitTargetDescription; }`,
        vx - px,
        vy - py
      );
      if (desc) return desc;
      child = child.parentFrame();
    }
    return null;
  }
}
