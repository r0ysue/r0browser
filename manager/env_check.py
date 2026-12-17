"""体检一个正在运行的环境。

站点是拿浏览器里的东西打分的，所以体检也分三层看：

1. 浏览器级：内核刚起来的一两秒里，浏览器自己的 UA 还带 ``HeadlessChrome``。
   那是内核异步应用指纹配置之前的窗口，页面级此时已经干净了。
2. 页面级：``navigator.userAgent`` 与 ``navigator.userAgentData``。内核在
   Blink 层覆盖，页面一加载就是指纹值。
3. 资源：``screen.*`` 由 ``screen_fp`` 覆盖，但 ``about:blank`` 那个初始空白页
   是在配置应用之前初始化的，拿不到覆盖；``devicePixelRatio`` 没有模块可配，
   无头恒为 1，这是唯一改不了的一项。

取分要等。LeakDig 顶部在服务端跑完之前是「检测中」，页面上的分数是中间值
（0% → 70% → 90% → 100%），直接读会拿到一个假分数。所以这里一直等到页面里
不再有「检测中」才取分。
"""

from __future__ import annotations

import json
import re
import time

# 两个站点与它们的分数位置。
SITES = (
    (
        'BrowserScan',
        'https://www.browserscan.net/',
        r'Browser fingerprint authenticity[^0-9]{0,8}(\d{1,3}(?:\.\d+)?)\s*%',
    ),
    (
        'LeakDig',
        'https://leakdig.com/',
        r'(?:浏览器指纹真实度|指纹真实度)[^0-9]{0,8}(\d{1,3}(?:\.\d+)?)\s*%',
    ),
)

# 页面级指纹的读法，一次读完，免得每读一项都跑一趟。
PAGE_FINGERPRINT_JS = r"""(() => {
  const out = {};
  const mm = (q) => { try { return matchMedia(q).matches; } catch (e) { return null; } };
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl');
    const ext = gl && gl.getExtension('WEBGL_debug_renderer_info');
    out.canvas = canvas.toDataURL().slice(-40);
    out.webgl_vendor = ext ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) : null;
    out.webgl_renderer = ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : null;
  } catch (e) { /* 页面还没画布就跳过 */ }
  out.ua = navigator.userAgent;
  out.platform = navigator.platform;
  out.languages = navigator.languages;
  out.hardware_concurrency = navigator.hardwareConcurrency;
  out.device_memory = navigator.deviceMemory;
  out.screen = [screen.width, screen.height, screen.colorDepth];
  out.device_pixel_ratio = window.devicePixelRatio;
  out.inner = [window.innerWidth, window.innerHeight];
  out.outer = [window.outerWidth, window.outerHeight];
  out.timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  out.webdriver = navigator.webdriver;
  out.user_agent_data = navigator.userAgentData
    ? {
        platform: navigator.userAgentData.platform,
        brands: navigator.userAgentData.brands
          .map(b => b.brand + ' ' + b.version)
          .join(' | '),
      }
    : null;
  out.headless_ua = /Headless/i.test(navigator.userAgent);
  out.automation_keys = Object.keys(window)
    .filter(k => /cdc_|__webdriver|__driver|phantom|selenium/i.test(k));
  out.fonts = (() => {
    try { return document.fonts ? document.fonts.size : null; } catch (e) { return null; }
  })();
  return JSON.stringify(out);
})()"""

# 页面上是不是还在检测中。LeakDig 的分数在检测结束前是中间值。
PAGE_STATE_JS = r"""(() => {
  const text = document.body ? document.body.innerText : '';
  const match = text.match(
    /(?:浏览器指纹真实度|指纹真实度|Browser fingerprint authenticity)[^0-9]{0,8}(\d{1,3}(?:\.\d+)?)\s*%/i
  );
  return JSON.stringify({
    score: match ? match[1] : null,
    pending: (text.match(/检测中/g) || []).length,
    analysing: text.indexOf('AI 检测分析') >= 0,
  });
})()"""


def fingerprint_checks(data):
    """Turn the readings of a page into checks with a verdict.

    Three levels, because not every difference is a defect:

    - ``pass``: the reading is what a real browser of that platform gives.
    - ``warn``: the reading gives a point away, so the score of the sites
      will be lower than it could be.
    - ``info``: a limit of the kernel that nobody can change, so it is only
      written down.
    """
    data = data or {}
    checks = []

    def add(name, level, detail):
        checks.append(
            {
                'name': name,
                'level': level,
                'ok': level != 'warn',
                'detail': str(detail),
            }
        )

    ua = str(data.get('ua') or '')
    add('页面级 UA', 'pass' if 'Headless' not in ua else 'warn', ua or '(空)')
    uad = data.get('user_agent_data')
    add(
        'UA-CH',
        'pass' if uad is not None else 'warn',
        (uad or {}).get('platform') if uad else 'undefined',
    )
    webdriver = data.get('webdriver')
    add('webdriver', 'pass' if webdriver is False else 'warn', webdriver)
    keys = data.get('automation_keys')
    add('自动化痕迹', 'pass' if not keys else 'warn', keys or '无')
    screen = data.get('screen') or []
    add(
        '屏幕',
        'pass' if screen and screen[0] != 800 and screen[1] != 600 else 'warn',
        f'{screen[0]}x{screen[1]}' if screen else '(读不到)',
    )
    add(
        'devicePixelRatio',
        'info',
        f'{data.get("device_pixel_ratio")}（内核没有 DPR 模块，无头恒为 1）',
    )
    return checks


async def probe_action(page, _context=None, _index=None):
    """Read the fingerprint of the page that is open."""
    await page.wait_for_load_state('domcontentloaded')
    raw = await page.evaluate(PAGE_FINGERPRINT_JS)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = {}
    return {
        'url': page.url,
        'fingerprint': raw or {},
        'checks': fingerprint_checks(raw),
    }


def score_action(url, pattern, budget=300, interval=3):
    """Return the action that visits a site and reads its score."""

    async def action(page, _context=None, _index=None):
        await page.goto(url, wait_until='domcontentloaded', timeout=60000)
        deadline = time.monotonic() + budget
        score = None
        pending = 0
        while time.monotonic() < deadline:
            await page.wait_for_timeout(interval * 1000)
            raw = await page.evaluate(PAGE_STATE_JS)
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw)
                except ValueError:
                    continue
            if not isinstance(raw, dict):
                continue
            if raw.get('score'):
                score = raw['score']
            pending = int(raw.get('pending') or 0)
            if score and not pending and not raw.get('analysing'):
                break
        # 页面最后再读一遍，分数就是最终的那一个。
        body = ''
        try:
            body = await page.locator('body').inner_text(timeout=15000)
        except Exception:  # noqa: BLE001 - the page may be closed while it is read
            body = ''
        found = re.search(pattern, body or '')
        if found:
            score = found.group(1)
        return {
            'url': page.url,
            'score': f'{score}%' if score else '',
            'pending': pending,
            'body': body or '',
        }

    return action


def summarize(body, keys):
    """Pick the lines of a page that say something about the result."""
    lines = []
    for line in (body or '').splitlines():
        text = line.strip()
        if not text or len(text) > 120:
            continue
        if any(key in text for key in keys):
            lines.append(text)
    return lines
