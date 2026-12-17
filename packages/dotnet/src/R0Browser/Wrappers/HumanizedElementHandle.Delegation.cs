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

using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Microsoft.Playwright;

namespace R0Browser.Wrappers;

public sealed partial class HumanizedElementHandle
{
    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.ElementHandleBoundingBoxResult> BoundingBoxAsync()
    {
        return _inner.BoundingBoxAsync();
    }

    public global::System.Threading.Tasks.ValueTask DisposeAsync()
    {
        return _inner.DisposeAsync();
    }

    public global::System.Threading.Tasks.Task<T> EvalOnSelectorAllAsync<T>(string selector, string expression, object arg)
    {
        return _inner.EvalOnSelectorAllAsync<T>(selector, expression, arg);
    }

    public global::System.Threading.Tasks.Task<T> EvalOnSelectorAsync<T>(string selector, string expression, object arg)
    {
        return _inner.EvalOnSelectorAsync<T>(selector, expression, arg);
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

    public global::System.Threading.Tasks.Task<global::System.Collections.Generic.Dictionary<string, global::Microsoft.Playwright.IJSHandle>> GetPropertiesAsync()
    {
        return _inner.GetPropertiesAsync();
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IJSHandle> GetPropertyAsync(string propertyName)
    {
        return _inner.GetPropertyAsync(propertyName);
    }

    public global::System.Threading.Tasks.Task<bool> IsCheckedAsync()
    {
        return _inner.IsCheckedAsync();
    }

    public global::System.Threading.Tasks.Task<bool> IsDisabledAsync()
    {
        return _inner.IsDisabledAsync();
    }

    public global::System.Threading.Tasks.Task<bool> IsEditableAsync()
    {
        return _inner.IsEditableAsync();
    }

    public global::System.Threading.Tasks.Task<bool> IsEnabledAsync()
    {
        return _inner.IsEnabledAsync();
    }

    public global::System.Threading.Tasks.Task<bool> IsHiddenAsync()
    {
        return _inner.IsHiddenAsync();
    }

    public global::System.Threading.Tasks.Task<bool> IsVisibleAsync()
    {
        return _inner.IsVisibleAsync();
    }

    public global::System.Threading.Tasks.Task<T> JsonValueAsync<T>()
    {
        return _inner.JsonValueAsync<T>();
    }

    public global::System.Threading.Tasks.Task SelectTextAsync(global::Microsoft.Playwright.ElementHandleSelectTextOptions options)
    {
        return _inner.SelectTextAsync(options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(string files, global::Microsoft.Playwright.ElementHandleSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(files, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(global::System.Collections.Generic.IEnumerable<string> files, global::Microsoft.Playwright.ElementHandleSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(files, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(global::Microsoft.Playwright.FilePayload files, global::Microsoft.Playwright.ElementHandleSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(files, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(global::System.Collections.Generic.IEnumerable<global::Microsoft.Playwright.FilePayload> files, global::Microsoft.Playwright.ElementHandleSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(files, options);
    }

    public global::System.Threading.Tasks.Task WaitForElementStateAsync(global::Microsoft.Playwright.ElementState state, global::Microsoft.Playwright.ElementHandleWaitForElementStateOptions options)
    {
        return _inner.WaitForElementStateAsync(state, options);
    }
}
