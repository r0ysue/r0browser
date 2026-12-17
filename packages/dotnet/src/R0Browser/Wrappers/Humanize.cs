// Ported from CloakBrowser (dotnet/src/CloakBrowser/Wrappers/Humanize.cs).
// CloakBrowser is MIT licensed: Copyright (c) 2026 CloakHQ.
// Adapted to R0Browser: namespace, no license-guard proxy, C# 10 / net6.0 only.
//
// Nullability is disabled in the wrappers on purpose: they implement Playwright
// interfaces whose annotations differ between versions, and every member is a
// pass-through to the original object.

#nullable disable

using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading.Tasks;
using Microsoft.Playwright;
using R0Browser.Human;

namespace R0Browser.Wrappers;

/// <summary>
/// Entry points and helpers for the transparent humanize layer.
///
/// User code keeps using the standard Playwright API - <c>page.ClickAsync(...)</c>,
/// <c>page.Locator(...).FillAsync(...)</c>, <c>page.Mouse.MoveAsync(...)</c> - and the
/// interaction methods are routed through the human-like engine. Non-interaction members
/// are delegated verbatim, and every object that can perform an interaction (mouse,
/// keyboard, locators, frames, child pages) is returned already wrapped, so there are no
/// raw leaks.
/// </summary>
public static class Humanize
{
    /// <summary>
    /// Wrap a raw Playwright <see cref="IPage"/> so that all interaction methods are
    /// humanized. Returns a fully-wrapping <see cref="IPage"/> - assign it to an
    /// <c>IPage</c> variable and use the standard API.
    /// </summary>
    public static async Task<IPage> PageAsync(IPage page, HumanConfig config = null)
    {
        if (page is HumanizedPage) return page; // already wrapped
        HumanConfig cfg = config ?? new HumanConfig();
        HumanCursor cursor = CursorCache.GetValue(page, key => new HumanCursor(key));
        await cursor.InitStealthAsync().ConfigureAwait(false);
        await cursor.EnsureInitializedAsync(cfg).ConfigureAwait(false);
        return new HumanizedPage(page, cursor, cfg);
    }

    /// <summary>Wrap a raw Playwright <see cref="IBrowserContext"/> so every page it produces
    /// (and already contains) is humanized.</summary>
    public static IBrowserContext Context(IBrowserContext context, HumanConfig config = null)
    {
        if (context is HumanizedBrowserContext) return context;
        // Memoize per raw context so page.Context returns a stable instance; a fresh
        // wrapper on every access would break reference identity and dictionary keys.
        return ContextCache.GetValue(context, key => new HumanizedBrowserContext(key, config ?? new HumanConfig()));
    }

    /// <summary>One humanized wrapper per raw context, so identity stays stable across accesses.</summary>
    private static readonly ConditionalWeakTable<IBrowserContext, HumanizedBrowserContext> ContextCache =
        new ConditionalWeakTable<IBrowserContext, HumanizedBrowserContext>();

    /// <summary>Wrap a raw Playwright <see cref="IBrowser"/> so every context / page it
    /// produces is humanized.</summary>
    public static IBrowser Browser(IBrowser browser, HumanConfig config = null)
    {
        if (browser is HumanizedBrowser) return browser;
        return new HumanizedBrowser(browser, config ?? new HumanConfig());
    }

    /// <summary>Recover the raw Playwright <see cref="IPage"/> behind a humanized wrapper.
    /// Pass the result to Playwright APIs that reject wrapped handles, e.g.
    /// <c>context.NewCDPSessionAsync(Humanize.Unwrap(page))</c>.</summary>
    public static IPage Unwrap(IPage page) => page is HumanizedPage hp ? hp.Original : page;

    /// <summary>Recover the raw Playwright <see cref="IFrame"/> behind a humanized wrapper.</summary>
    public static IFrame Unwrap(IFrame frame) => frame is HumanizedFrame hf ? hf.Original : frame;

    /// <summary>Recover the raw Playwright <see cref="IBrowserContext"/> behind a humanized wrapper.</summary>
    public static IBrowserContext Unwrap(IBrowserContext context) =>
        context is HumanizedBrowserContext hc ? hc.Original : context;

    /// <summary>Recover the raw Playwright <see cref="IElementHandle"/> behind a humanized wrapper.</summary>
    public static IElementHandle Unwrap(IElementHandle handle) =>
        handle is HumanizedElementHandle hh ? hh.Original : handle;

    /// <summary>Recover the raw Playwright <see cref="ILocator"/> behind a humanized wrapper
    /// (for APIs that down-cast their locator argument).</summary>
    public static ILocator Unwrap(ILocator locator) => locator is HumanizedLocator hl ? hl.Original : locator;

    /// <summary>Recover the raw Playwright <see cref="IFrameLocator"/> behind a humanized wrapper.</summary>
    public static IFrameLocator Unwrap(IFrameLocator frameLocator) =>
        frameLocator is HumanizedFrameLocator hf ? hf.Original : frameLocator;

    /// <summary>Recover the raw Playwright <see cref="IMouse"/> behind a humanized wrapper.</summary>
    public static IMouse Unwrap(IMouse mouse) => mouse is HumanizedMouse hm ? hm.Original : mouse;

    /// <summary>Recover the raw Playwright <see cref="IKeyboard"/> behind a humanized wrapper.</summary>
    public static IKeyboard Unwrap(IKeyboard keyboard) => keyboard is HumanizedKeyboard hk ? hk.Original : keyboard;

    /// <summary>Recover the raw Playwright <see cref="IBrowser"/> behind a humanized wrapper.</summary>
    public static IBrowser Unwrap(IBrowser browser) => browser is HumanizedBrowser hb ? hb.Original : browser;

    // -----------------------------------------------------------------------
    // Internal re-wrap helpers (shared by the wrappers).
    // -----------------------------------------------------------------------

    internal static ILocator WrapLocator(ILocator locator, HumanCursor cursor, HumanConfig cfg, string selector = null) =>
        locator is HumanizedLocator ? locator : new HumanizedLocator(locator, cursor, cfg, selector);

    internal static IFrameLocator WrapFrameLocator(IFrameLocator frameLocator, HumanCursor cursor, HumanConfig cfg) =>
        frameLocator is HumanizedFrameLocator ? frameLocator : new HumanizedFrameLocator(frameLocator, cursor, cfg);

    internal static IFrame WrapFrame(IFrame frame, HumanCursor cursor, HumanConfig cfg) =>
        frame is HumanizedFrame ? frame : new HumanizedFrame(frame, cursor, cfg);

    internal static IElementHandle WrapElementHandle(IElementHandle handle, HumanCursor cursor, HumanConfig cfg) =>
        handle is HumanizedElementHandle ? handle : new HumanizedElementHandle(handle, cursor, cfg);

    internal static IReadOnlyList<IFrame> WrapFrames(IReadOnlyList<IFrame> frames, HumanCursor cursor, HumanConfig cfg) =>
        frames.Select(f => WrapFrame(f, cursor, cfg)).ToList();

    internal static IReadOnlyList<IElementHandle> WrapHandles(IReadOnlyList<IElementHandle> handles, HumanCursor cursor, HumanConfig cfg) =>
        handles.Select(h => WrapElementHandle(h, cursor, cfg)).ToList();

    /// <summary>Per-page cursor cache so pages from a context / browser share state across re-wraps.</summary>
    private static readonly ConditionalWeakTable<IPage, HumanCursor> CursorCache =
        new ConditionalWeakTable<IPage, HumanCursor>();

    /// <summary>The shared humanize state of an already-humanized raw page, if any.</summary>
    internal static bool TryGetCursor(IPage page, out HumanCursor cursor) => CursorCache.TryGetValue(page, out cursor);

    internal static async Task<IPage> WrapPageAsync(IPage page, HumanConfig cfg)
    {
        if (page is HumanizedPage) return page;
        if (CursorCache.TryGetValue(page, out HumanCursor existing))
            return new HumanizedPage(page, existing, cfg);

        var cursor = new HumanCursor(page);
        await cursor.InitStealthAsync().ConfigureAwait(false);
        await cursor.EnsureInitializedAsync(cfg).ConfigureAwait(false);
        CursorCache.Add(page, cursor);
        return new HumanizedPage(page, cursor, cfg);
    }

    /// <summary>The shared humanize state of a raw page (created on first use).</summary>
    internal static HumanCursor CursorFor(IPage page) => CursorCache.GetValue(page, key => new HumanCursor(key));

    /// <summary>Synchronous wrap for pages handed out by events and properties; the virtual
    /// cursor is placed lazily on the first action.</summary>
    internal static IPage WrapPage(IPage page, HumanConfig cfg)
    {
        if (page is HumanizedPage) return page;
        return new HumanizedPage(page, CursorFor(page), cfg);
    }

    internal static IReadOnlyList<IPage> WrapPages(IReadOnlyList<IPage> pages, HumanConfig cfg) =>
        pages.Select(p => WrapPage(p, cfg)).ToList();
}
