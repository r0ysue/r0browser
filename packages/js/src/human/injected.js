/**
 * Loads Playwright's selector / actionability engine for the humanized layer.
 *
 * Playwright ships its InjectedScript (selector engines for role, label, text,
 * test-id, `>>` chains, `has` / `has-text` filters, `nth`, `visible`, plus
 * `checkElementStates` / `expectHitTarget` / `fill` rules) as a string literal
 * inside playwright-core. The humanized layer evaluates that same source in
 * its own execution context, so it gets exact Playwright selector semantics
 * and strict mode instead of re-implementing accessible-name computation.
 *
 * The literal is extracted from the installed playwright-core, so selector
 * syntax always matches the client that produced the selector string. When
 * the literal cannot be found the layer fails loudly: quietly degrading to a
 * weaker resolver would make every humanized action unreliable.
 *
 * Ported from CloakBrowser (`js/src/human/injected.ts`).
 * MIT License — Copyright (c) 2026 CloakHQ.
 */

import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

/** Global name inside the isolated world (invisible to page scripts). */
export const GLOBAL = '__cloakInjected';

/** The marker of the generated module inside the bundled playwright-core. */
export const MARKER = 'generated/injectedScriptSource.ts';

/** The file the bundled layout (playwright-core >= 1.55) keeps it in. */
export const BUNDLE = 'coreBundle.js';

const LITERAL_START = /\bsource\d*\s*[=:]\s*(['"`])/g;
const cache = new Map();

/** The `lib` directories of every playwright-core this process can resolve. */
export function libDirs() {
  const require = createRequire(import.meta.url);
  const dirs = [];
  for (const name of ['playwright-core', 'playwright']) {
    try {
      const pkg = require.resolve(`${name}/package.json`);
      const lib = path.join(path.dirname(pkg), 'lib');
      if (fs.existsSync(lib) && !dirs.includes(lib)) dirs.push(lib);
    } catch {
      // Not installed under this name.
    }
  }
  return dirs;
}

/** The JS string literal starting at `text[start]` (quotes included). */
export function readLiteral(text, start) {
  const quote = text[start];
  let i = start + 1;
  while (text[i] !== quote) i += text[i] === '\\' ? 2 : 1;
  return text.slice(start, i + 1);
}

function literalAfter(text, from) {
  LITERAL_START.lastIndex = from;
  const m = LITERAL_START.exec(text);
  if (!m) return null;
  return readLiteral(text, m.index + m[0].length - 1);
}

function* walk(dir) {
  for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, ent.name);
    if (ent.isDirectory()) yield* walk(p);
    else if (ent.name === 'injectedScriptSource.js') yield p;
  }
}

/**
 * Locate the InjectedScript source literal in playwright-core. Supports the
 * bundled layout (`coreBundle.js`, >= 1.55) and the older per-file layout
 * (`generated/injectedScriptSource.js`).
 *
 * Returns `{ file, marker, literal }`; `marker` is null for the per-file
 * layout, which has no marker comment.
 */
export function locateInjectedLiteral(dirs = libDirs()) {
  const key = dirs.join('|');
  const hit = cache.get(key);
  if (hit) return hit;
  for (const d of dirs) {
    const bundle = path.join(d, BUNDLE);
    if (fs.existsSync(bundle)) {
      const text = fs.readFileSync(bundle, 'utf-8');
      const pos = text.indexOf(MARKER);
      if (pos >= 0) {
        const lit = literalAfter(text, pos);
        if (lit) {
          const found = { file: bundle, marker: MARKER, index: pos, literal: lit };
          cache.set(key, found);
          return found;
        }
      }
    }
    for (const f of [...walk(d)].sort()) {
      const lit = literalAfter(fs.readFileSync(f, 'utf-8'), 0);
      if (lit) {
        const found = { file: f, marker: null, index: 0, literal: lit };
        cache.set(key, found);
        return found;
      }
    }
  }
  throw new Error(
    `r0browser humanize: Playwright's InjectedScript source was not found in ${JSON.stringify(dirs)}; ` +
      `neither the marker "${MARKER}" inside ${BUNDLE} nor a generated/injectedScriptSource.js file exists, ` +
      'so the installed playwright-core layout is not supported'
  );
}

/** The InjectedScript source literal (a JS string literal expression). */
export function findInjectedLiteral(dirs = libDirs()) {
  return locateInjectedLiteral(dirs).literal;
}

/**
 * Expression that installs the engine in the current (isolated) world.
 * `source` is the *decoded* InjectedScript module text. Idempotent.
 */
export function buildInstallJs(source, sdkLanguage = 'javascript', testIdAttribute = 'data-testid') {
  const opts = JSON.stringify({
    isUnderTest: false,
    sdkLanguage,
    testIdAttributeName: testIdAttribute,
    stableRafCount: 1,
    browserName: 'chromium',
    isUtilityWorld: true,
    customEngines: [],
  });
  return (
    '(() => {\n' +
    `if (globalThis.${GLOBAL}) return true;\n` +
    'const module = { exports: {} }; const exports = module.exports;\n' +
    `${source}\n` +
    ';const exp = module.exports.InjectedScript;\n' +
    'const C = (exp && exp.prototype && exp.prototype.querySelectorAll) ? exp : exp();\n' +
    // Both hooks register listeners / dispatch events on the shared window.
    'C.prototype._setupGlobalListenersRemovalDetection = function () {};\n' +
    'C.prototype._setupHitTargetInterceptors = function () {};\n' +
    `const o = ${opts};\n` +
    'const inj = C.length > 2\n' +
    '  ? new C(globalThis, o.isUnderTest, o.sdkLanguage, o.testIdAttributeName, o.stableRafCount, o.browserName, o.customEngines)\n' +
    '  : new C(globalThis, o);\n' +
    `Object.defineProperty(globalThis, ${JSON.stringify(GLOBAL)}, { value: inj });\n` +
    'return true; })()'
  );
}
