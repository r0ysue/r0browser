// Ported from CloakBrowser's humanize wrappers
// (dotnet/src/CloakBrowser/Wrappers/).
// CloakBrowser is MIT licensed: Copyright (c) 2026 CloakHQ.
//
// Explicit delegation of every member of the Playwright interface that is not
// humanized in the hand-written half of this class. CloakBrowser generated this
// with a Roslyn source generator; R0Browser writes it out once, so the build
// carries no generator. Nullability is disabled here on purpose: the members
// are pure pass-throughs.

#nullable disable

// Pass-throughs of interface members that Playwright marks obsolete
// (WaitForNavigationAsync / RunAndWaitForNavigationAsync): kept for completeness.
#pragma warning disable CS0612, CS0618

using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Microsoft.Playwright;

namespace R0Browser.Wrappers;

public sealed partial class HumanizedFrame
{
    public global::System.Threading.Tasks.Task<string> ContentAsync(global::Microsoft.Playwright.FrameContentOptions options)
    {
        return _inner.ContentAsync(options);
    }

    public global::System.Threading.Tasks.Task<T> EvalOnSelectorAllAsync<T>(string selector, string expression, object arg)
    {
        return _inner.EvalOnSelectorAllAsync<T>(selector, expression, arg);
    }

    public global::System.Threading.Tasks.Task<global::System.Text.Json.JsonElement?> EvalOnSelectorAllAsync(string selector, string expression, object arg)
    {
        return _inner.EvalOnSelectorAllAsync(selector, expression, arg);
    }

    public global::System.Threading.Tasks.Task<T> EvalOnSelectorAsync<T>(string selector, string expression, object arg, global::Microsoft.Playwright.FrameEvalOnSelectorOptions options)
    {
        return _inner.EvalOnSelectorAsync<T>(selector, expression, arg, options);
    }

    public global::System.Threading.Tasks.Task<global::System.Text.Json.JsonElement?> EvalOnSelectorAsync(string selector, string expression, object arg)
    {
        return _inner.EvalOnSelectorAsync(selector, expression, arg);
    }

    public global::System.Threading.Tasks.Task<T> EvaluateAsync<T>(string expression, object arg)
    {
        return _inner.EvaluateAsync<T>(expression, arg);
    }

    public global::System.Threading.Tasks.Task<global::System.Text.Json.JsonElement?> EvaluateAsync(string expression, object arg)
    {
        return _inner.EvaluateAsync(expression, arg);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IJSHandle> EvaluateHandleAsync(string expression, object arg)
    {
        return _inner.EvaluateHandleAsync(expression, arg);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> GotoAsync(string url, global::Microsoft.Playwright.FrameGotoOptions options)
    {
        return _inner.GotoAsync(url, options);
    }

    public global::System.Threading.Tasks.Task<bool> IsCheckedAsync(string selector, global::Microsoft.Playwright.FrameIsCheckedOptions options)
    {
        return _inner.IsCheckedAsync(selector, options);
    }

    public bool IsDetached
    {
        get => _inner.IsDetached;
    }

    public global::System.Threading.Tasks.Task<bool> IsDisabledAsync(string selector, global::Microsoft.Playwright.FrameIsDisabledOptions options)
    {
        return _inner.IsDisabledAsync(selector, options);
    }

    public global::System.Threading.Tasks.Task<bool> IsEditableAsync(string selector, global::Microsoft.Playwright.FrameIsEditableOptions options)
    {
        return _inner.IsEditableAsync(selector, options);
    }

    public global::System.Threading.Tasks.Task<bool> IsEnabledAsync(string selector, global::Microsoft.Playwright.FrameIsEnabledOptions options)
    {
        return _inner.IsEnabledAsync(selector, options);
    }

    public global::System.Threading.Tasks.Task<bool> IsHiddenAsync(string selector, global::Microsoft.Playwright.FrameIsHiddenOptions options)
    {
        return _inner.IsHiddenAsync(selector, options);
    }

    public global::System.Threading.Tasks.Task<bool> IsVisibleAsync(string selector, global::Microsoft.Playwright.FrameIsVisibleOptions options)
    {
        return _inner.IsVisibleAsync(selector, options);
    }

    public string Name
    {
        get => _inner.Name;
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> RunAndWaitForNavigationAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::Microsoft.Playwright.FrameRunAndWaitForNavigationOptions options)
    {
        return _inner.RunAndWaitForNavigationAsync(action, options);
    }

    public global::System.Threading.Tasks.Task SetContentAsync(string html, global::Microsoft.Playwright.FrameSetContentOptions options)
    {
        return _inner.SetContentAsync(html, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(string selector, string files, global::Microsoft.Playwright.FrameSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(selector, files, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(string selector, global::System.Collections.Generic.IEnumerable<string> files, global::Microsoft.Playwright.FrameSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(selector, files, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(string selector, global::Microsoft.Playwright.FilePayload files, global::Microsoft.Playwright.FrameSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(selector, files, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(string selector, global::System.Collections.Generic.IEnumerable<global::Microsoft.Playwright.FilePayload> files, global::Microsoft.Playwright.FrameSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(selector, files, options);
    }

    public global::System.Threading.Tasks.Task<string> TitleAsync()
    {
        return _inner.TitleAsync();
    }

    public string Url
    {
        get => _inner.Url;
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IJSHandle> WaitForFunctionAsync(string expression, object arg, global::Microsoft.Playwright.FrameWaitForFunctionOptions options)
    {
        return _inner.WaitForFunctionAsync(expression, arg, options);
    }

    public global::System.Threading.Tasks.Task WaitForLoadStateAsync(global::Microsoft.Playwright.LoadState? state, global::Microsoft.Playwright.FrameWaitForLoadStateOptions options)
    {
        return _inner.WaitForLoadStateAsync(state, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> WaitForNavigationAsync(global::Microsoft.Playwright.FrameWaitForNavigationOptions options)
    {
        return _inner.WaitForNavigationAsync(options);
    }

    public global::System.Threading.Tasks.Task WaitForTimeoutAsync(float timeout)
    {
        return _inner.WaitForTimeoutAsync(timeout);
    }

    public global::System.Threading.Tasks.Task WaitForURLAsync(string url, global::Microsoft.Playwright.FrameWaitForURLOptions options)
    {
        return _inner.WaitForURLAsync(url, options);
    }

    public global::System.Threading.Tasks.Task WaitForURLAsync(global::System.Text.RegularExpressions.Regex url, global::Microsoft.Playwright.FrameWaitForURLOptions options)
    {
        return _inner.WaitForURLAsync(url, options);
    }

    public global::System.Threading.Tasks.Task WaitForURLAsync(global::System.Func<string, bool> url, global::Microsoft.Playwright.FrameWaitForURLOptions options)
    {
        return _inner.WaitForURLAsync(url, options);
    }

    public global::Microsoft.Playwright.IWebMCP Webmcp
    {
        get => _inner.Webmcp;
    }
}
