// Ported from CloakBrowser (dotnet/src/CloakBrowser/Wrappers/HumanCursor.cs).
// CloakBrowser is MIT licensed: Copyright (c) 2026 CloakHQ.
// Adapted to R0Browser: namespace, C# 10 / net6.0 only, no implicit usings.

#nullable disable

using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Microsoft.Playwright;
using R0Browser.Human;

namespace R0Browser.Wrappers;

/// <summary>
/// Per-page shared humanize state: one <see cref="HumanEngine"/> (virtual cursor, per-frame
/// isolated worlds, raw input) shared by a <see cref="HumanizedPage"/>, its
/// <see cref="HumanizedMouse"/> / <see cref="HumanizedKeyboard"/>, and every frame, locator
/// and element handle it produces, so cursor motion is continuous across them.
/// </summary>
internal sealed class HumanCursor
{
    private readonly IPage _page;

    public HumanCursor(IPage page)
    {
        _page = page;
        Engine = new HumanEngine(page, new HumanConfig(), new CursorPosition());
    }

    internal HumanEngine Engine { get; private set; }

    internal IPage Page => _page;

    public double X => Engine.Cursor.X;

    public double Y => Engine.Cursor.Y;

    private bool _configured;

    /// <summary>Bind the page config (first wrap wins; per-call overrides go through
    /// <c>HumanConfig</c>).</summary>
    internal HumanEngine EngineFor(HumanConfig cfg)
    {
        if (!ReferenceEquals(Engine.Config, cfg) && !_configured)
            Engine = new HumanEngine(_page, cfg, Engine.Cursor);
        _configured = true;
        return Engine;
    }

    /// <summary>Kept for API compatibility: worlds are created lazily per frame.</summary>
    public Task InitStealthAsync() => Task.CompletedTask;

    public async Task EnsureInitializedAsync(HumanConfig cfg)
    {
        try { await EngineFor(cfg).EnsureCursorAsync(cfg).ConfigureAwait(false); }
        catch (PlaywrightException) { /* viewport may not be ready yet; done on first action */ }
    }
}

/// <summary>SelectOption arguments in the shape the engine's selectPlan understands.</summary>
internal sealed record SelectValues(IReadOnlyList<object> Options, IReadOnlyList<IElementHandle> Handles)
{
    private static IElementHandle Raw(IElementHandle h) => h is HumanizedElementHandle w ? w.Original : h;

    public static SelectValues Of(IEnumerable<string> values) =>
        new SelectValues(
            values.Select(v => (object)new Dictionary<string, object> { ["valueOrLabel"] = v }).ToList(),
            Array.Empty<IElementHandle>());

    public static SelectValues Of(IEnumerable<IElementHandle> handles) =>
        new SelectValues(Array.Empty<object>(), handles.Select(Raw).ToList());

    public static SelectValues Of(IEnumerable<SelectOptionValue> values) =>
        new SelectValues(
            values.Select(v =>
            {
                var o = new Dictionary<string, object>();
                if (v.Value != null) o["value"] = v.Value;
                if (v.Label != null) o["label"] = v.Label;
                if (v.Index != null) o["index"] = v.Index.Value;
                return (object)o;
            }).ToList(),
            Array.Empty<IElementHandle>());
}

/// <summary>
/// Re-subscribes an event of a wrapped object so the payload (a frame, a page) reaches the
/// subscriber already wrapped, and the sender is the wrapper. Every subscription of the
/// same handler is remembered, so <c>+= handler</c> / <c>-= handler</c> stay symmetric.
/// </summary>
internal sealed class EventBridge<TArg>
{
    private readonly object _sender;
    private readonly Func<TArg, TArg> _wrap;
    private readonly Action<EventHandler<TArg>> _add;
    private readonly Action<EventHandler<TArg>> _remove;
    private readonly Dictionary<EventHandler<TArg>, Stack<EventHandler<TArg>>> _handlers =
        new Dictionary<EventHandler<TArg>, Stack<EventHandler<TArg>>>();
    private readonly object _lock = new object();

    public EventBridge(object sender, Func<TArg, TArg> wrap, Action<EventHandler<TArg>> add, Action<EventHandler<TArg>> remove)
    {
        _sender = sender;
        _wrap = wrap;
        _add = add;
        _remove = remove;
    }

    public void Add(EventHandler<TArg> subscriber)
    {
        if (subscriber == null) return;
        EventHandler<TArg> wrapped = (_, arg) => subscriber(_sender, _wrap(arg));
        lock (_lock)
        {
            _add(wrapped);
            if (!_handlers.TryGetValue(subscriber, out Stack<EventHandler<TArg>> stack))
            {
                stack = new Stack<EventHandler<TArg>>();
                _handlers[subscriber] = stack;
            }
            stack.Push(wrapped);
        }
    }

    public void Remove(EventHandler<TArg> subscriber)
    {
        if (subscriber == null) return;
        lock (_lock)
        {
            if (!_handlers.TryGetValue(subscriber, out Stack<EventHandler<TArg>> stack) || stack.Count == 0) return;
            EventHandler<TArg> wrapped = stack.Pop();
            _remove(wrapped);
            if (stack.Count == 0) _handlers.Remove(subscriber);
        }
    }
}
