// Ported from CloakBrowser (dotnet/src/CloakBrowser/Wrappers/HumanizedBrowserContext.cs).
// CloakBrowser is MIT licensed: Copyright (c) 2026 CloakHQ.
// Adapted to R0Browser: namespace, explicit delegation (no source generator), C# 10, no
// license-guard proxy. Page / frame event payloads are bridged so subscribers never see a
// raw Playwright object.

#nullable disable

using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using Microsoft.Playwright;
using R0Browser.Human;

namespace R0Browser.Wrappers;

/// <summary>
/// Transparent humanizing decorator over Playwright's <see cref="IBrowserContext"/>.
///
/// Intercepted: page-producing members (<c>NewPageAsync</c>, <c>Pages</c>,
/// <c>BackgroundPages</c>, <c>WaitForPageAsync</c>, <c>RunAndWaitForPageAsync</c>) return
/// humanized pages, the page / frame events deliver wrapped payloads, and
/// <c>NewCDPSessionAsync</c> unwraps its argument. Everything else is delegated to the inner
/// context by the generated half of this class.
/// </summary>
public sealed partial class HumanizedBrowserContext : IBrowserContext
{
    private readonly IBrowserContext _inner;
    private readonly HumanConfig _cfg;
    private readonly EventBridge<IPage> _page;
    private readonly EventBridge<IPage> _pageClose;
    private readonly EventBridge<IPage> _pageLoad;
    private readonly EventBridge<IPage> _backgroundPage;
    private readonly EventBridge<IFrame> _frameAttached;
    private readonly EventBridge<IFrame> _frameDetached;
    private readonly EventBridge<IFrame> _frameNavigated;

    internal HumanizedBrowserContext(IBrowserContext inner, HumanConfig cfg)
    {
        _inner = inner;
        _cfg = cfg;
        _page = new EventBridge<IPage>(this, Wrap, h => _inner.Page += h, h => _inner.Page -= h);
        _pageClose = new EventBridge<IPage>(this, Wrap, h => _inner.PageClose += h, h => _inner.PageClose -= h);
        _pageLoad = new EventBridge<IPage>(this, Wrap, h => _inner.PageLoad += h, h => _inner.PageLoad -= h);
#pragma warning disable CS0612
        _backgroundPage = new EventBridge<IPage>(this, Wrap, h => _inner.BackgroundPage += h, h => _inner.BackgroundPage -= h);
#pragma warning restore CS0612
        _frameAttached = new EventBridge<IFrame>(this, WrapFrame, h => _inner.FrameAttached += h, h => _inner.FrameAttached -= h);
        _frameDetached = new EventBridge<IFrame>(this, WrapFrame, h => _inner.FrameDetached += h, h => _inner.FrameDetached -= h);
        _frameNavigated = new EventBridge<IFrame>(this, WrapFrame, h => _inner.FrameNavigated += h, h => _inner.FrameNavigated -= h);
    }

    /// <summary>The original, un-humanized Playwright context (escape hatch).</summary>
    public IBrowserContext Original => _inner;

    /// <summary>Alias of <see cref="Original"/>.</summary>
    public IBrowserContext Inner => _inner;

    private IPage Wrap(IPage p) => p == null ? null : Humanize.WrapPage(p, _cfg);

    private IFrame WrapFrame(IFrame f)
    {
        if (f == null || f is HumanizedFrame) return f;
        return Humanize.WrapFrame(f, Humanize.CursorFor(f.Page), _cfg);
    }

    public async Task<IPage> NewPageAsync() =>
        await Humanize.WrapPageAsync(await _inner.NewPageAsync().ConfigureAwait(false), _cfg).ConfigureAwait(false);

    public IReadOnlyList<IPage> Pages => Humanize.WrapPages(_inner.Pages, _cfg);

    // Playwright marks the background-page members obsolete (Chromium-only), but they are
    // still part of IBrowserContext and must be implemented.
#pragma warning disable CS0612
    public IReadOnlyList<IPage> BackgroundPages => Humanize.WrapPages(_inner.BackgroundPages, _cfg);
#pragma warning restore CS0612

    public async Task<IPage> WaitForPageAsync(BrowserContextWaitForPageOptions options = null) =>
        await Humanize.WrapPageAsync(await _inner.WaitForPageAsync(options).ConfigureAwait(false), _cfg).ConfigureAwait(false);

    public async Task<IPage> RunAndWaitForPageAsync(Func<Task> action, BrowserContextRunAndWaitForPageOptions options = null) =>
        await Humanize.WrapPageAsync(
            await _inner.RunAndWaitForPageAsync(action, options).ConfigureAwait(false), _cfg).ConfigureAwait(false);

    // NewCDPSessionAsync internally down-casts its IPage/IFrame argument to Playwright's
    // concrete Page/Frame (it reads .Guid) instead of using the interface, so a humanized
    // handle throws NullReferenceException. Unwrap the argument to the raw Playwright object
    // before delegating.
    public Task<ICDPSession> NewCDPSessionAsync(IPage page) =>
        _inner.NewCDPSessionAsync(Humanize.Unwrap(page));

    public Task<ICDPSession> NewCDPSessionAsync(IFrame frame) =>
        _inner.NewCDPSessionAsync(Humanize.Unwrap(frame));

    // Event payloads would otherwise expose Playwright's raw pages and frames.
    public event EventHandler<IPage> Page
    {
        add => _page.Add(value);
        remove => _page.Remove(value);
    }

    public event EventHandler<IPage> PageClose
    {
        add => _pageClose.Add(value);
        remove => _pageClose.Remove(value);
    }

    public event EventHandler<IPage> PageLoad
    {
        add => _pageLoad.Add(value);
        remove => _pageLoad.Remove(value);
    }

    public event EventHandler<IPage> BackgroundPage
    {
#pragma warning disable CS0612
        add => _backgroundPage.Add(value);
        remove => _backgroundPage.Remove(value);
#pragma warning restore CS0612
    }

    public event EventHandler<IFrame> FrameAttached
    {
        add => _frameAttached.Add(value);
        remove => _frameAttached.Remove(value);
    }

    public event EventHandler<IFrame> FrameDetached
    {
        add => _frameDetached.Add(value);
        remove => _frameDetached.Remove(value);
    }

    public event EventHandler<IFrame> FrameNavigated
    {
        add => _frameNavigated.Add(value);
        remove => _frameNavigated.Remove(value);
    }
}
