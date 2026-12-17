using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.Playwright;

namespace R0Browser.Tests;

/// <summary>
/// Records every call a humanize wrapper makes on the Playwright object it decorates and
/// answers with what the test asks for. Playwright's interfaces are far too wide to implement
/// by hand, so the calls are intercepted (the pattern of <c>SessionTests</c>).
/// </summary>
public class Recorder : DispatchProxy
{
    private readonly List<(string Name, object?[] Args)> _calls = new List<(string, object?[])>();

    /// <summary>Answers a call; without one the call is refused, so a wrapper that reaches
    /// the original object where it should not is visible.</summary>
    public Func<MethodInfo, object?[]?, object?>? Handler { get; set; }

    public IReadOnlyList<(string Name, object?[] Args)> Calls => _calls;

    public bool Called(string name) => _calls.Any(c => c.Name == name);

    public int CountOf(string name) => _calls.Count(c => c.Name == name);

    public object?[] ArgsOf(string name) =>
        _calls.Where(c => c.Name == name).Select(c => c.Args).LastOrDefault() ?? Array.Empty<object?>();

    protected override object? Invoke(MethodInfo? targetMethod, object?[]? args)
    {
        string name = targetMethod?.Name ?? string.Empty;
        object?[] a = args ?? Array.Empty<object?>();
        _calls.Add((name, a));
        if (Handler != null) return Handler(targetMethod!, a);
        throw new NotSupportedException($"测试替身不实现 {targetMethod?.DeclaringType?.Name}.{name}");
    }
}

/// <summary>What a test wants a call to answer with, instead of the default of the rig.</summary>
public sealed class Override
{
    public Override(object? result) => Result = result;

    public object? Result { get; }
}

public static class Fake
{
    public static (T Proxy, Recorder State) Of<T>(Func<MethodInfo, object?[]?, object?> handler)
        where T : class
    {
        T proxy = DispatchProxy.Create<T, Recorder>();
        var state = (Recorder)(object)proxy;
        state.Handler = handler;
        return (proxy, state);
    }

    /// <summary>Wrap <paramref name="value"/> in whatever the member returns (a value, a
    /// <see cref="Task"/>, a <see cref="Task{T}"/> or a <see cref="ValueTask"/>).</summary>
    public static object? Answer(Type returnType, object? value)
    {
        if (returnType == typeof(void)) return null;
        if (returnType == typeof(Task)) return Task.CompletedTask;
        if (returnType == typeof(ValueTask)) return ValueTask.CompletedTask;
        if (returnType.IsGenericType && returnType.GetGenericTypeDefinition() == typeof(Task<>))
        {
            Type result = returnType.GetGenericArguments()[0];
            Type? underlying = Nullable.GetUnderlyingType(result);
            if (underlying != null)
                return FromNullableMethod.MakeGenericMethod(underlying).Invoke(null, new[] { value })!;
            return typeof(Task).GetMethod(nameof(Task.FromResult))!.MakeGenericMethod(result).Invoke(null, new[] { value })!;
        }
        return value;
    }

    private static readonly MethodInfo FromNullableMethod =
        typeof(Fake).GetMethod(nameof(FromNullable), BindingFlags.NonPublic | BindingFlags.Static)!;

    private static Task<T?> FromNullable<T>(object? value)
        where T : struct =>
        Task.FromResult<T?>((T?)value);
}

/// <summary>
/// A raw Playwright object graph (page, mouse, keyboard, main frame, context, locators,
/// element handles) that answers every member a humanize wrapper delegates, and records
/// what it was asked. No browser and no network are involved.
/// </summary>
public sealed class PageRig
{
    private readonly Dictionary<string, List<Delegate>> _handlers = new Dictionary<string, List<Delegate>>();

    public PageRig()
    {
        (Mouse, MouseCalls) = Fake.Of<IMouse>((m, _) => Fake.Answer(m.ReturnType, null));
        (Keyboard, KeyboardCalls) = Fake.Of<IKeyboard>((m, _) => Fake.Answer(m.ReturnType, null));
        (Frame, FrameCalls) = Fake.Of<IFrame>((m, a) => FrameHandler(m, a ?? Array.Empty<object?>()));
        (Context, ContextCalls) = Fake.Of<IBrowserContext>((m, a) => ContextHandler(m, a ?? Array.Empty<object?>()));
        (Page, PageCalls) = Fake.Of<IPage>((m, a) => PageHandler(m, a ?? Array.Empty<object?>()));
    }

    public IPage Page { get; }

    public Recorder PageCalls { get; }

    public IMouse Mouse { get; }

    public Recorder MouseCalls { get; }

    public IKeyboard Keyboard { get; }

    public Recorder KeyboardCalls { get; }

    public IFrame Frame { get; }

    public Recorder FrameCalls { get; }

    public IBrowserContext Context { get; }

    public Recorder ContextCalls { get; }

    /// <summary>Answers a page call before the default of the rig does.</summary>
    public Func<MethodInfo, object?[]?, Override?>? PageOverride { get; set; }

    /// <summary>Answers a context call before the default of the rig does.</summary>
    public Func<MethodInfo, object?[]?, Override?>? ContextOverride { get; set; }

    public List<ILocator> Locators { get; } = new List<ILocator>();

    public List<Recorder> LocatorCalls { get; } = new List<Recorder>();

    public List<IElementHandle> Handles { get; } = new List<IElementHandle>();

    public List<Recorder> HandleCalls { get; } = new List<Recorder>();

    public List<IFrameLocator> FrameLocators { get; } = new List<IFrameLocator>();

    public ILocator LastLocator => Locators[Locators.Count - 1];

    public ILocator NewLocator()
    {
        (ILocator raw, Recorder calls) = Fake.Of<ILocator>((m, a) => LocatorHandler(m, a ?? Array.Empty<object?>()));
        Locators.Add(raw);
        LocatorCalls.Add(calls);
        return raw;
    }

    public IElementHandle NewHandle()
    {
        IElementHandle? self = null;
        (self, Recorder calls) = Fake.Of<IElementHandle>((m, a) => HandleHandler(m, a ?? Array.Empty<object?>(), self!));
        Handles.Add(self);
        HandleCalls.Add(calls);
        return self;
    }

    public IFrameLocator NewFrameLocator()
    {
        (IFrameLocator raw, Recorder _) = Fake.Of<IFrameLocator>((m, a) => FrameLocatorHandler(m, a ?? Array.Empty<object?>()));
        FrameLocators.Add(raw);
        return raw;
    }

    /// <summary>Raise an event of the raw page / context, the way Playwright would.</summary>
    public void Raise(string eventName, object sender, object arg)
    {
        if (!_handlers.TryGetValue(eventName, out List<Delegate>? handlers)) return;
        foreach (Delegate handler in handlers.ToList()) handler.DynamicInvoke(sender, arg);
    }

    /// <summary>The delegate the wrapper subscribed to the original object with.</summary>
    public Delegate Subscribed(Recorder recorder, string eventName) =>
        (Delegate)recorder.ArgsOf("add_" + eventName)[0]!;

    /// <summary>The delegate the wrapper unsubscribed from the original object with.</summary>
    public Delegate Unsubscribed(Recorder recorder, string eventName) =>
        (Delegate)recorder.ArgsOf("remove_" + eventName)[0]!;

    private object? Event(MethodInfo m, object?[] a)
    {
        if (m.Name.StartsWith("add_", StringComparison.Ordinal))
        {
            string name = m.Name.Substring(4);
            if (!_handlers.TryGetValue(name, out List<Delegate>? list))
            {
                list = new List<Delegate>();
                _handlers[name] = list;
            }
            list.Add((Delegate)a[0]!);
            return null;
        }
        if (m.Name.StartsWith("remove_", StringComparison.Ordinal))
        {
            if (_handlers.TryGetValue(m.Name.Substring(7), out List<Delegate>? list)) list.Remove((Delegate)a[0]!);
            return null;
        }
        return Unhandled(m);
    }

    private static object? Unhandled(MethodInfo m) =>
        throw new NotSupportedException($"测试替身不实现 {m.DeclaringType?.Name}.{m.Name}");

    private object? PageHandler(MethodInfo m, object?[] a)
    {
        if (PageOverride?.Invoke(m, a) is Override over) return over.Result;
        switch (m.Name)
        {
            case "get_Mouse": return Mouse;
            case "get_Keyboard": return Keyboard;
            case "get_MainFrame": return Frame;
            case "get_Frames": return (IReadOnlyList<IFrame>)new List<IFrame> { Frame };
            case "get_Context": return Context;
            case "get_Url": return "https://example.test/";
            case "get_IsClosed": return false;
            case "get_ViewportSize": return null;
            case "TitleAsync": return Fake.Answer(m.ReturnType, "fake title");
            case "EvaluateAsync":
            {
                // The untyped overload asks for the raw json of the page.
                Type result = m.ReturnType.GetGenericArguments()[0];
                Type bare = Nullable.GetUnderlyingType(result) ?? result;
                object? value = bare == typeof(JsonElement)
                    ? JsonSerializer.Deserialize<JsonElement>("{ \"ok\": true }")
                    : bare.IsValueType ? Activator.CreateInstance(bare) : null;
                return Fake.Answer(m.ReturnType, value);
            }
            case "Locator":
            case "GetByAltText":
            case "GetByLabel":
            case "GetByPlaceholder":
            case "GetByRole":
            case "GetByTestId":
            case "GetByText":
            case "GetByTitle":
            case "GetByRef":
            case "PickLocatorAsync": return Fake.Answer(m.ReturnType, NewLocator());
            case "FrameLocator": return Fake.Answer(m.ReturnType, NewFrameLocator());
            case "Frame":
            case "FrameByUrl": return Frame;
            case "QuerySelectorAsync":
            case "WaitForSelectorAsync":
            case "AddScriptTagAsync":
            case "AddStyleTagAsync": return Fake.Answer(m.ReturnType, NewHandle());
            case "QuerySelectorAllAsync":
                return Fake.Answer(m.ReturnType, (IReadOnlyList<IElementHandle>)new List<IElementHandle> { NewHandle() });
            case "ScreenshotAsync": return Fake.Answer(m.ReturnType, new byte[] { 1, 2, 3 });
            case "OpenerAsync":
            case "WaitForPopupAsync":
            case "RunAndWaitForPopupAsync": return Fake.Answer(m.ReturnType, Page);
            case "AddLocatorHandlerAsync":
            case "RemoveLocatorHandlerAsync":
            case "CloseAsync": return Fake.Answer(m.ReturnType, null);
            default: return Event(m, a);
        }
    }

    private object? FrameHandler(MethodInfo m, object?[] a)
    {
        switch (m.Name)
        {
            case "get_Page": return Page;
            case "get_Url": return "https://example.test/";
            case "get_Name": return "main";
            case "get_IsDetached": return false;
            case "get_ParentFrame": return null;
            case "get_ChildFrames": return (IReadOnlyList<IFrame>)Array.Empty<IFrame>();
            case "Locator":
            case "GetByAltText":
            case "GetByLabel":
            case "GetByPlaceholder":
            case "GetByRole":
            case "GetByTestId":
            case "GetByText":
            case "GetByTitle": return Fake.Answer(m.ReturnType, NewLocator());
            case "FrameLocator": return Fake.Answer(m.ReturnType, NewFrameLocator());
            case "QuerySelectorAsync":
            case "WaitForSelectorAsync":
            case "FrameElementAsync":
            case "AddScriptTagAsync":
            case "AddStyleTagAsync": return Fake.Answer(m.ReturnType, NewHandle());
            case "QuerySelectorAllAsync":
                return Fake.Answer(m.ReturnType, (IReadOnlyList<IElementHandle>)new List<IElementHandle> { NewHandle() });
            default: return Event(m, a);
        }
    }

    private object? ContextHandler(MethodInfo m, object?[] a)
    {
        if (ContextOverride?.Invoke(m, a) is Override over) return over.Result;
        switch (m.Name)
        {
            case "get_Pages": return (IReadOnlyList<IPage>)new List<IPage> { Page };
            case "get_BackgroundPages": return (IReadOnlyList<IPage>)Array.Empty<IPage>();
            case "get_IsClosed": return false;
            case "NewPageAsync":
            case "WaitForPageAsync":
            case "RunAndWaitForPageAsync": return Fake.Answer(m.ReturnType, Page);
            case "NewCDPSessionAsync": throw new PlaywrightException("测试替身没有 CDP 会话");
            case "CloseAsync": return Fake.Answer(m.ReturnType, null);
            default: return Event(m, a);
        }
    }

    private object? LocatorHandler(MethodInfo m, object?[] a)
    {
        switch (m.Name)
        {
            case "get_First":
            case "get_Last":
            case "get_Visible":
            case "Nth":
            case "Or":
            case "And":
            case "Within":
            case "Describe":
            case "Filter":
            case "Locator":
            case "GetByAltText":
            case "GetByLabel":
            case "GetByPlaceholder":
            case "GetByRole":
            case "GetByTestId":
            case "GetByText":
            case "GetByTitle": return Fake.Answer(m.ReturnType, NewLocator());
            case "NormalizeAsync": return Fake.Answer(m.ReturnType, NewLocator());
            case "AllAsync":
                return Fake.Answer(m.ReturnType, (IReadOnlyList<ILocator>)new List<ILocator> { NewLocator(), NewLocator() });
            case "ElementHandleAsync": return Fake.Answer(m.ReturnType, NewHandle());
            case "ElementHandlesAsync":
                return Fake.Answer(m.ReturnType, (IReadOnlyList<IElementHandle>)new List<IElementHandle> { NewHandle() });
            case "FrameLocator":
            case "get_ContentFrame": return Fake.Answer(m.ReturnType, NewFrameLocator());
            case "get_Page": return Page;
            case "get_Description": return "fake locator";
            case "CountAsync": return Fake.Answer(m.ReturnType, 3);
            case "IsVisibleAsync":
            case "IsHiddenAsync":
            case "IsEnabledAsync":
            case "IsDisabledAsync":
            case "IsEditableAsync":
            case "IsCheckedAsync": return Fake.Answer(m.ReturnType, true);
            case "AllInnerTextsAsync":
            case "AllTextContentsAsync":
                return Fake.Answer(m.ReturnType, (IReadOnlyList<string>)new List<string> { "a", "b" });
            default: return Unhandled(m);
        }
    }

    private object? HandleHandler(MethodInfo m, object?[] a, IElementHandle self)
    {
        switch (m.Name)
        {
            case "AsElement": return self;
            case "QuerySelectorAsync":
            case "WaitForSelectorAsync": return Fake.Answer(m.ReturnType, NewHandle());
            case "QuerySelectorAllAsync":
                return Fake.Answer(m.ReturnType, (IReadOnlyList<IElementHandle>)new List<IElementHandle> { NewHandle() });
            case "ContentFrameAsync":
            case "OwnerFrameAsync": return Fake.Answer(m.ReturnType, Frame);
            default: return Unhandled(m);
        }
    }

    private object? FrameLocatorHandler(MethodInfo m, object?[] a)
    {
        switch (m.Name)
        {
            case "FrameLocator":
            case "get_First":
            case "get_Last":
            case "Nth": return Fake.Answer(m.ReturnType, NewFrameLocator());
            case "get_Owner":
            case "Locator":
            case "GetByAltText":
            case "GetByLabel":
            case "GetByPlaceholder":
            case "GetByRole":
            case "GetByTestId":
            case "GetByText":
            case "GetByTitle": return Fake.Answer(m.ReturnType, NewLocator());
            default: return Unhandled(m);
        }
    }
}
