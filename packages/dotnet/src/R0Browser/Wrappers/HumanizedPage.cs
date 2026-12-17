// Ported from CloakBrowser (dotnet/src/CloakBrowser/Wrappers/HumanizedPage.cs).
// CloakBrowser is MIT licensed: Copyright (c) 2026 CloakHQ.
// Adapted to R0Browser: namespace, explicit delegation (no source generator), C# 10.

#nullable disable

using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Microsoft.Playwright;
using R0Browser.Human;

namespace R0Browser.Wrappers;

/// <summary>
/// Transparent humanizing decorator over Playwright's <see cref="IPage"/>.
///
/// Selector-based interaction methods (Click/Fill/Type/Hover/Press/Tap/Check/...), the
/// element reads (InputValue/TextContent/InnerText/InnerHTML/GetAttribute) and
/// DispatchEvent are routed through the unified <see cref="HumanEngine"/>. <c>Mouse</c> and
/// <c>Keyboard</c> return humanized wrappers; <c>Locator</c>/<c>GetBy*</c>/frames return
/// re-wrapped objects so the whole chain stays humanized. Everything else is delegated to
/// the inner page by the generated half of this class.
/// </summary>
public sealed partial class HumanizedPage : IPage
{
    private readonly IPage _inner;
    private readonly HumanCursor _cursor;
    private readonly HumanConfig _cfg;
    private readonly HumanEngine _engine;
    private readonly HumanizedMouse _mouse;
    private readonly HumanizedKeyboard _keyboard;
    private readonly EventBridge<IFrame> _frameAttached;
    private readonly EventBridge<IFrame> _frameDetached;
    private readonly EventBridge<IFrame> _frameNavigated;
    private readonly EventBridge<IPage> _popup;

    internal HumanizedPage(IPage inner, HumanCursor cursor, HumanConfig cfg)
    {
        _inner = inner;
        _cursor = cursor;
        _cfg = cfg;
        _engine = cursor.EngineFor(cfg);
        _mouse = new HumanizedMouse(inner.Mouse, cursor, cfg);
        _keyboard = new HumanizedKeyboard(inner.Keyboard, cursor, cfg);
        // Isolated worlds are dropped per frame on navigation / detach by HumanWorld itself,
        // so click / form navigations never leave a stale document.
        _frameAttached = new EventBridge<IFrame>(this, Wrap, h => _inner.FrameAttached += h, h => _inner.FrameAttached -= h);
        _frameDetached = new EventBridge<IFrame>(this, Wrap, h => _inner.FrameDetached += h, h => _inner.FrameDetached -= h);
        _frameNavigated = new EventBridge<IFrame>(this, Wrap, h => _inner.FrameNavigated += h, h => _inner.FrameNavigated -= h);
        _popup = new EventBridge<IPage>(this, WrapPage, h => _inner.Popup += h, h => _inner.Popup -= h);
    }

    /// <summary>The original, un-humanized Playwright page (escape hatch for raw speed).</summary>
    public IPage Original => _inner;

    /// <summary>Alias of <see cref="Original"/>.</summary>
    public IPage Inner => _inner;

    private static ActOpts Opt(object options) => ActOpts.From(options);

    private Target T(string selector, object options) =>
        new Target(_inner.MainFrame, selector, ActOpts.From(options).Strict);

    private ILocator Wrap(ILocator l) => Humanize.WrapLocator(l, _cursor, _cfg);

    private ILocator Wrap(ILocator l, string selector) => Humanize.WrapLocator(l, _cursor, _cfg, selector);

    private IFrame Wrap(IFrame f) => Humanize.WrapFrame(f, _cursor, _cfg);

    private IPage WrapPage(IPage p) => Humanize.WrapPage(p, _cfg);

    private static ILocator Unwrap(ILocator l) => l is HumanizedLocator hl ? hl.Original : l;

    // -----------------------------------------------------------------------
    // Humanized wrappers for nested objects
    // -----------------------------------------------------------------------

    public IMouse Mouse => _mouse;

    public IKeyboard Keyboard => _keyboard;

    /// <summary>Re-wrap the owning context so pages / CDP sessions obtained via page.Context
    /// stay humanized.</summary>
    public IBrowserContext Context => Humanize.Context(_inner.Context, _cfg);

    // -----------------------------------------------------------------------
    // Humanized selector actions
    // -----------------------------------------------------------------------

    public Task ClickAsync(string selector, PageClickOptions options = null) =>
        _engine.ClickAsync(T(selector, options), Opt(options), "Page.ClickAsync");

    public Task DblClickAsync(string selector, PageDblClickOptions options = null) =>
        _engine.ClickAsync(T(selector, options), Opt(options), "Page.DblClickAsync", 2);

    public Task HoverAsync(string selector, PageHoverOptions options = null) =>
        _engine.HoverAsync(T(selector, options), Opt(options), "Page.HoverAsync");

    public Task TapAsync(string selector, PageTapOptions options = null) =>
        _engine.TapAsync(T(selector, options), Opt(options), "Page.TapAsync");

    public Task FillAsync(string selector, string value, PageFillOptions options = null) =>
        _engine.FillAsync(T(selector, options), value, Opt(options), "Page.FillAsync");

    public Task TypeAsync(string selector, string text, PageTypeOptions options = null) =>
        _engine.TypeAsync(T(selector, options), text, Opt(options), "Page.TypeAsync");

    public Task PressAsync(string selector, string key, PagePressOptions options = null) =>
        _engine.PressAsync(T(selector, options), key, Opt(options), "Page.PressAsync");

    public Task CheckAsync(string selector, PageCheckOptions options = null) =>
        _engine.SetCheckedAsync(T(selector, options), true, Opt(options), "Page.CheckAsync");

    public Task UncheckAsync(string selector, PageUncheckOptions options = null) =>
        _engine.SetCheckedAsync(T(selector, options), false, Opt(options), "Page.UncheckAsync");

    public Task SetCheckedAsync(string selector, bool checkedState, PageSetCheckedOptions options = null) =>
        _engine.SetCheckedAsync(T(selector, options), checkedState, Opt(options), "Page.SetCheckedAsync");

    public Task FocusAsync(string selector, PageFocusOptions options = null) =>
        _engine.FocusAsync(T(selector, options), Opt(options), "Page.FocusAsync");

    public Task DragAndDropAsync(string source, string target, PageDragAndDropOptions options = null) =>
        _engine.DragAsync(T(source, options), T(target, options), Opt(options), "Page.DragAndDropAsync");

    private Task<IReadOnlyList<string>> Select(string selector, SelectValues v, PageSelectOptionOptions options) =>
        _engine.SelectOptionAsync(T(selector, options), v.Options, v.Handles, Opt(options), "Page.SelectOptionAsync");

    public Task<IReadOnlyList<string>> SelectOptionAsync(string selector, string values, PageSelectOptionOptions options = null) =>
        Select(selector, SelectValues.Of(new[] { values }), options);

    public Task<IReadOnlyList<string>> SelectOptionAsync(string selector, IEnumerable<string> values, PageSelectOptionOptions options = null) =>
        Select(selector, SelectValues.Of(values), options);

    public Task<IReadOnlyList<string>> SelectOptionAsync(string selector, IElementHandle values, PageSelectOptionOptions options = null) =>
        Select(selector, SelectValues.Of(new[] { values }), options);

    public Task<IReadOnlyList<string>> SelectOptionAsync(string selector, IEnumerable<IElementHandle> values, PageSelectOptionOptions options = null) =>
        Select(selector, SelectValues.Of(values), options);

    public Task<IReadOnlyList<string>> SelectOptionAsync(string selector, SelectOptionValue values, PageSelectOptionOptions options = null) =>
        Select(selector, SelectValues.Of(new[] { values }), options);

    public Task<IReadOnlyList<string>> SelectOptionAsync(string selector, IEnumerable<SelectOptionValue> values, PageSelectOptionOptions options = null) =>
        Select(selector, SelectValues.Of(values), options);

    // -----------------------------------------------------------------------
    // Element reads and event dispatch: resolved and executed by the engine in the
    // frame's isolated world, like the actions above. The raw Playwright methods stay
    // reachable through Original / Humanize.Unwrap(page) (escape hatch).
    // -----------------------------------------------------------------------

    private Task<string> Read(string selector, string op, object options, string api, params object[] extra) =>
        _engine.ReadAsync(T(selector, options), op, Opt(options), api, extra);

    public async Task<string> InputValueAsync(string selector, PageInputValueOptions options = null) =>
        (await Read(selector, "inputValue", options, "Page.InputValueAsync").ConfigureAwait(false))!;

    public Task<string> TextContentAsync(string selector, PageTextContentOptions options = null) =>
        Read(selector, "textContent", options, "Page.TextContentAsync");

    public async Task<string> InnerTextAsync(string selector, PageInnerTextOptions options = null) =>
        (await Read(selector, "innerText", options, "Page.InnerTextAsync").ConfigureAwait(false))!;

    public async Task<string> InnerHTMLAsync(string selector, PageInnerHTMLOptions options = null) =>
        (await Read(selector, "innerHTML", options, "Page.InnerHTMLAsync").ConfigureAwait(false))!;

    public Task<string> GetAttributeAsync(string selector, string name, PageGetAttributeOptions options = null) =>
        Read(selector, "getAttribute", options, "Page.GetAttributeAsync", name);

    public async Task DispatchEventAsync(string selector, string type, object eventInit = null, PageDispatchEventOptions options = null)
    {
        // A JSHandle in eventInit lives in the main world: Playwright's own call.
        try
        {
            await _engine.DispatchAsync(T(selector, options), Opt(options), "Page.DispatchEventAsync", type, eventInit).ConfigureAwait(false);
        }
        catch (RawFallbackException)
        {
            await _inner.DispatchEventAsync(selector, type, eventInit, options).ConfigureAwait(false);
        }
    }

    // Playwright down-casts ILocator arguments to its concrete Locator: unwrap ours first.
    public Task AddLocatorHandlerAsync(ILocator locator, Func<Task> handler, PageAddLocatorHandlerOptions options = null) =>
        _inner.AddLocatorHandlerAsync(Unwrap(locator), handler, options);

    // Re-wrap the callback locator so the user's handler stays humanized.
    public Task AddLocatorHandlerAsync(ILocator locator, Func<ILocator, Task> handler, PageAddLocatorHandlerOptions options = null) =>
        _inner.AddLocatorHandlerAsync(Unwrap(locator), l => handler(Wrap(l)), options);

    public Task RemoveLocatorHandlerAsync(ILocator locator) =>
        _inner.RemoveLocatorHandlerAsync(Unwrap(locator));

    // Unwrap masked locators in place (rebuilding options would drop future fields).
    public Task<byte[]> ScreenshotAsync(PageScreenshotOptions options = null)
    {
        if (options?.Mask != null)
            options.Mask = options.Mask.Select(Unwrap).ToList();
        return _inner.ScreenshotAsync(options);
    }

    // -----------------------------------------------------------------------
    // Locator-returning members - re-wrap.
    // -----------------------------------------------------------------------

    public IFrameLocator FrameLocator(string selector = null) =>
        Humanize.WrapFrameLocator(_inner.FrameLocator(selector), _cursor, _cfg);

    public ILocator Locator(string selector, PageLocatorOptions options = null) =>
        Wrap(_inner.Locator(selector, options), options == null ? selector : null);

    public ILocator GetByAltText(string text, PageGetByAltTextOptions options = null) => Wrap(_inner.GetByAltText(text, options));

    public ILocator GetByAltText(Regex text, PageGetByAltTextOptions options = null) => Wrap(_inner.GetByAltText(text, options));

    public ILocator GetByLabel(string text, PageGetByLabelOptions options = null) => Wrap(_inner.GetByLabel(text, options));

    public ILocator GetByLabel(Regex text, PageGetByLabelOptions options = null) => Wrap(_inner.GetByLabel(text, options));

    public ILocator GetByPlaceholder(string text, PageGetByPlaceholderOptions options = null) => Wrap(_inner.GetByPlaceholder(text, options));

    public ILocator GetByPlaceholder(Regex text, PageGetByPlaceholderOptions options = null) => Wrap(_inner.GetByPlaceholder(text, options));

    public ILocator GetByRole(AriaRole role, PageGetByRoleOptions options = null) => Wrap(_inner.GetByRole(role, options));

    public ILocator GetByTestId(string testId) => Wrap(_inner.GetByTestId(testId));

    public ILocator GetByTestId(Regex testId) => Wrap(_inner.GetByTestId(testId));

    public ILocator GetByText(string text, PageGetByTextOptions options = null) => Wrap(_inner.GetByText(text, options));

    public ILocator GetByText(Regex text, PageGetByTextOptions options = null) => Wrap(_inner.GetByText(text, options));

    public ILocator GetByTitle(string text, PageGetByTitleOptions options = null) => Wrap(_inner.GetByTitle(text, options));

    public ILocator GetByTitle(Regex text, PageGetByTitleOptions options = null) => Wrap(_inner.GetByTitle(text, options));

    public ILocator GetByRef(string @ref) => Wrap(_inner.GetByRef(@ref));

    public async Task<ILocator> PickLocatorAsync() =>
        Wrap(await _inner.PickLocatorAsync().ConfigureAwait(false));

    // -----------------------------------------------------------------------
    // Frame-returning members - re-wrap.
    // -----------------------------------------------------------------------

    public IReadOnlyList<IFrame> Frames => Humanize.WrapFrames(_inner.Frames, _cursor, _cfg);

    public IFrame MainFrame => Wrap(_inner.MainFrame);

    // Event payloads would otherwise expose Playwright's raw frames and pages.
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

    public event EventHandler<IPage> Popup
    {
        add => _popup.Add(value);
        remove => _popup.Remove(value);
    }

    public IFrame Frame(string name)
    {
        IFrame f = _inner.Frame(name);
        return f == null ? null : Wrap(f);
    }

    public IFrame FrameByUrl(string url)
    {
        IFrame f = _inner.FrameByUrl(url);
        return f == null ? null : Wrap(f);
    }

    public IFrame FrameByUrl(Regex url)
    {
        IFrame f = _inner.FrameByUrl(url);
        return f == null ? null : Wrap(f);
    }

    public IFrame FrameByUrl(Func<string, bool> url)
    {
        IFrame f = _inner.FrameByUrl(url);
        return f == null ? null : Wrap(f);
    }

    // -----------------------------------------------------------------------
    // Page-returning members - re-wrap.
    // -----------------------------------------------------------------------

    public async Task<IPage> OpenerAsync() => WrapPage(await _inner.OpenerAsync().ConfigureAwait(false));

    public async Task<IPage> WaitForPopupAsync(PageWaitForPopupOptions options = null) =>
        WrapPage(await _inner.WaitForPopupAsync(options).ConfigureAwait(false));

    public async Task<IPage> RunAndWaitForPopupAsync(Func<Task> action, PageRunAndWaitForPopupOptions options = null) =>
        WrapPage(await _inner.RunAndWaitForPopupAsync(action, options).ConfigureAwait(false));

    // -----------------------------------------------------------------------
    // Handle-returning members - re-wrap so handle actions stay humanized.
    // -----------------------------------------------------------------------

    private IElementHandle H(IElementHandle h) => h == null ? null : Humanize.WrapElementHandle(h, _cursor, _cfg);

    public async Task<IElementHandle> QuerySelectorAsync(string selector, PageQuerySelectorOptions options = null) =>
        H(await _inner.QuerySelectorAsync(selector, options).ConfigureAwait(false));

    public async Task<IReadOnlyList<IElementHandle>> QuerySelectorAllAsync(string selector) =>
        Humanize.WrapHandles(await _inner.QuerySelectorAllAsync(selector).ConfigureAwait(false), _cursor, _cfg);

    public async Task<IElementHandle> WaitForSelectorAsync(string selector, PageWaitForSelectorOptions options = null) =>
        H(await _inner.WaitForSelectorAsync(selector, options).ConfigureAwait(false));

    public async Task<IElementHandle> AddScriptTagAsync(PageAddScriptTagOptions options = null) =>
        H(await _inner.AddScriptTagAsync(options).ConfigureAwait(false));

    public async Task<IElementHandle> AddStyleTagAsync(PageAddStyleTagOptions options = null) =>
        H(await _inner.AddStyleTagAsync(options).ConfigureAwait(false));
}
