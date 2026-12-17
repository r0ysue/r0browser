/**
 * Human-like mouse movement and clicking.
 *
 * Ported from CloakBrowser (`js/src/human/mouse.ts`).
 * MIT License — Copyright (c) 2026 CloakHQ.
 */

import { rand, randLognormal, randRange, sleep } from './config.js';

// ---------------------------------------------------------------------------
// Easing
// ---------------------------------------------------------------------------

export function easeInOut(t) {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

// ---------------------------------------------------------------------------
// Bezier
// ---------------------------------------------------------------------------

export function bezier(p0, p1, p2, p3, t) {
  const u = 1 - t;
  const uu = u * u;
  const uuu = uu * u;
  const tt = t * t;
  const ttt = tt * t;
  return {
    x: uuu * p0.x + 3 * uu * t * p1.x + 3 * u * tt * p2.x + ttt * p3.x,
    y: uuu * p0.y + 3 * uu * t * p1.y + 3 * u * tt * p2.y + ttt * p3.y,
  };
}

export function randomControlPoints(start, end, curvature = 0.3) {
  const dx = end.x - start.x;
  const dy = end.y - start.y;
  const dist = Math.hypot(dx, dy);
  const px = -dy / (dist || 1);
  const py = dx / (dist || 1);
  // Both control points bend the same way more often than not: a hand sweeps
  // an arc, it rarely draws an S.
  const bias1 = rand(-curvature, curvature) * dist;
  const bias2 = Math.random() < 0.8 ? bias1 * rand(0.2, 1.2) : rand(-curvature, curvature) * dist;
  return [
    { x: start.x + dx * 0.25 + px * bias1, y: start.y + dy * 0.25 + py * bias1 },
    { x: start.x + dx * 0.75 + px * bias2, y: start.y + dy * 0.75 + py * bias2 },
  ];
}

// ---------------------------------------------------------------------------
// Stroke planning (shared by the action pipeline and humanMove)
// ---------------------------------------------------------------------------
//
// A pointing movement is a fast main stroke whose speed peaks early, then a
// slow approach to the target, often finished by a short corrective stroke
// (Meyer's optimised sub-movements; Plamondon's log-normal strokes). How long
// it takes grows with log2 of the distance (Fitts' law) and varies a lot from
// one move to the next. A mouse reports its position at a steady rate and
// only when it actually moved.

/** Pointer events arrive about once per display frame. */
export const FRAME_MS = 1000 / 60;
const PEAK = [0.22, 0.38]; // where the speed peaks (fraction of the stroke time)

/**
 * Smooth 0->1 distance curve whose speed peaks at `peak` of the time (a
 * time-warped minimum-jerk profile: fast early, long slow tail).
 */
export function progressCurve(peak) {
  const k = Math.log(0.5) / Math.log(peak); // u = t**k puts the mid point at peak
  return (t) => {
    const u = Math.pow(t, k);
    return u * u * u * (10 - 15 * u + 6 * u * u);
  };
}

/** Milliseconds for a `dist` px stroke (Fitts' law, log-normal spread). */
export function strokeDuration(dist, cfg) {
  const median = cfg.mouse_time_base + cfg.mouse_time_per_bit * Math.log2(1 + dist / 8);
  return Math.max(FRAME_MS * 2, randLognormal(median, cfg.mouse_time_spread));
}

/**
 * Points of one stroke; the last point is exactly (ex, ey). Consecutive points
 * always differ by a pixel or more (a mouse does not report a move without
 * movement). Each point is `[x, y, msSincePrevious]`.
 */
export function planStroke(sx, sy, ex, ey, cfg, duration) {
  const dist = Math.hypot(ex - sx, ey - sy);
  if (dist < 0.5) return [];
  const total = duration ?? strokeDuration(dist, cfg);
  const n = Math.max(
    1,
    Math.trunc(
      Math.max(cfg.mouse_min_steps, Math.min(cfg.mouse_max_steps, Math.round(total / FRAME_MS)))
    )
  );
  const start = { x: sx, y: sy };
  const end = { x: ex, y: ey };
  const [cp1, cp2] = randomControlPoints(start, end, 0.12);
  const curve = progressCurve(rand(PEAK[0], PEAK[1]));
  // Low-frequency sideways drift (a hand is not a ruler), zero at both ends.
  const ux = (ex - sx) / dist;
  const uy = (ey - sy) / dist;
  const amp = Math.min(cfg.mouse_wobble_max, dist * 0.02) * rand(-1, 1);
  const waves = rand(0.5, 1.5);
  const phase = rand(0, Math.PI);
  const out = [];
  let lx = sx;
  let ly = sy;
  let tPrev = 0;
  for (let i = 1; i <= n; i++) {
    // Frame timing jitters a little; the final event lands on the target.
    const t = Math.min(1, (i + (i < n ? rand(-0.2, 0.2) : 0)) / n);
    let x;
    let y;
    if (i === n) {
      x = ex;
      y = ey;
      if (Math.abs(x - lx) < 1 && Math.abs(y - ly) < 1) {
        if (!out.length) break; // already there (sub-pixel move): nothing to report
        // The last frame already got there: land exactly on it instead.
        const [, , pdt] = out.pop();
        out.push([x, y, pdt + (t - tPrev) * total]);
        break;
      }
    } else {
      const p = bezier(start, cp1, cp2, end, curve(t));
      const w = amp * Math.sin(Math.PI * t) * Math.sin(phase + 2 * Math.PI * waves * t);
      x = Math.round(p.x - uy * w);
      y = Math.round(p.y + ux * w);
      if (Math.abs(x - lx) < 1 && Math.abs(y - ly) < 1) continue;
    }
    out.push([x, y, (t - tPrev) * total]);
    tPrev = t;
    lx = x;
    ly = y;
  }
  return out;
}

/**
 * A whole move: main stroke, and sometimes a miss near the target plus a short
 * corrective stroke onto it.
 */
export function planMove(sx, sy, ex, ey, cfg) {
  const dist = Math.hypot(ex - sx, ey - sy);
  if (dist < 0.5) return [];
  if (dist > 40 && Math.random() < cfg.mouse_overshoot_chance) {
    // Land a little past (or short of) the target, slightly off-line.
    const ang = Math.atan2(ey - sy, ex - sx) + rand(-0.25, 0.25);
    let miss = dist * rand(0.01, 0.05) + randRange(cfg.mouse_overshoot_px);
    if (Math.random() < 0.3) miss = -miss; // undershoot
    const mx = Math.round(ex + Math.cos(ang) * miss);
    const my = Math.round(ey + Math.sin(ang) * miss);
    const pts = planStroke(sx, sy, mx, my, cfg);
    const corr = Math.hypot(ex - mx, ey - my);
    const pause = rand(40, 140);
    const tail = planStroke(
      mx,
      my,
      ex,
      ey,
      cfg,
      Math.max(FRAME_MS * 2, randLognormal(90 + 25 * Math.log2(1 + corr), 0.3))
    );
    if (tail.length) tail[0] = [tail[0][0], tail[0][1], tail[0][2] + pause];
    return pts.concat(tail);
  }
  return planStroke(sx, sy, ex, ey, cfg);
}

// ---------------------------------------------------------------------------
// Human mouse movement
// ---------------------------------------------------------------------------

/** Walk a planned stroke against the clock, one raw move per point. */
export async function humanMove(raw, startX, startY, endX, endY, cfg) {
  let clock = Date.now();
  for (const [x, y, dt] of planMove(startX, startY, endX, endY, cfg)) {
    clock += dt;
    const wait = clock - Date.now();
    if (wait > 0) await sleep(wait);
    await raw.move(x, y);
  }
}

// ---------------------------------------------------------------------------
// Human click
// ---------------------------------------------------------------------------

/** Where inside `box` a person aims: the text of an input, the middle of a button. */
export function clickTarget(box, isInput, cfg) {
  if (isInput) {
    const xFrac = randRange(cfg.click_input_x_range);
    const yFrac = rand(0.3, 0.7);
    return {
      x: Math.round(box.x + box.width * xFrac),
      y: Math.round(box.y + box.height * yFrac),
    };
  }
  const xFrac = rand(0.35, 0.65);
  const yFrac = rand(0.35, 0.65);
  return {
    x: Math.round(box.x + box.width * xFrac),
    y: Math.round(box.y + box.height * yFrac),
  };
}

export async function humanClick(raw, isInput, cfg) {
  const aimDelay = isInput ? randRange(cfg.click_aim_delay_input) : randRange(cfg.click_aim_delay_button);
  await sleep(aimDelay);

  const holdTime = isInput ? randRange(cfg.click_hold_input) : randRange(cfg.click_hold_button);
  await raw.down();
  await sleep(holdTime);
  await raw.up();
}

// ---------------------------------------------------------------------------
// Human idle / drift
// ---------------------------------------------------------------------------

/**
 * Micro-movements around a resting point.
 *
 * Called either as `humanIdle(raw, cx, cy, cfg)` — the duration then comes
 * from `cfg.idle_between_duration` — or as `humanIdle(raw, seconds, cx, cy, cfg)`.
 */
export async function humanIdle(raw, secondsOrCx, cxOrCy, cyOrCfg, maybeCfg) {
  const hasExplicitSeconds = maybeCfg !== undefined;
  const seconds = hasExplicitSeconds
    ? secondsOrCx
    : rand(cyOrCfg.idle_between_duration[0], cyOrCfg.idle_between_duration[1]);
  const cx = hasExplicitSeconds ? cxOrCy : secondsOrCx;
  const cy = hasExplicitSeconds ? cyOrCfg : cxOrCy;
  const cfg = hasExplicitSeconds ? maybeCfg : cyOrCfg;
  const endTime = Date.now() + seconds * 1000;
  let x = cx;
  let y = cy;
  while (Date.now() < endTime) {
    const dx = (Math.random() - 0.5) * 2 * cfg.idle_drift_px;
    const dy = (Math.random() - 0.5) * 2 * cfg.idle_drift_px;
    x += dx;
    y += dy;
    await raw.move(Math.round(x), Math.round(y));
    await sleep(randRange(cfg.idle_pause_range));
  }
}
