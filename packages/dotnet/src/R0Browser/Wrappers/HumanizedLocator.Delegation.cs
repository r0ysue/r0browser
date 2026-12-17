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

public sealed partial class HumanizedLocator
{
    public global::System.Threading.Tasks.Task<global::System.Collections.Generic.IReadOnlyList<string>> AllInnerTextsAsync()
    {
        return _inner.AllInnerTextsAsync();
    }

    public global::System.Threading.Tasks.Task<global::System.Collections.Generic.IReadOnlyList<string>> AllTextContentsAsync()
    {
        return _inner.AllTextContentsAsync();
    }

    public global::System.Threading.Tasks.Task<string> AriaSnapshotAsync(global::Microsoft.Playwright.LocatorAriaSnapshotOptions options)
    {
        return _inner.AriaSnapshotAsync(options);
    }

    public global::System.Threading.Tasks.Task BlurAsync(global::Microsoft.Playwright.LocatorBlurOptions options)
    {
        return _inner.BlurAsync(options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.LocatorBoundingBoxResult> BoundingBoxAsync(global::Microsoft.Playwright.LocatorBoundingBoxOptions options)
    {
        return _inner.BoundingBoxAsync(options);
    }

    public global::System.Threading.Tasks.Task<int> CountAsync()
    {
        return _inner.CountAsync();
    }

    public string Description
    {
        get => _inner.Description;
    }

    public global::System.Threading.Tasks.Task DropAsync(global::Microsoft.Playwright.DropPayload payload, global::Microsoft.Playwright.LocatorDropOptions options)
    {
        return _inner.DropAsync(payload, options);
    }

    public global::System.Threading.Tasks.Task<T> EvaluateAllAsync<T>(string expression, object arg)
    {
        return _inner.EvaluateAllAsync<T>(expression, arg);
    }

    public global::System.Threading.Tasks.Task<T> EvaluateAsync<T>(string expression, object arg, global::Microsoft.Playwright.LocatorEvaluateOptions options)
    {
        return _inner.EvaluateAsync<T>(expression, arg, options);
    }

    public global::System.Threading.Tasks.Task<global::System.Text.Json.JsonElement?> EvaluateAsync(string expression, object arg, global::Microsoft.Playwright.LocatorEvaluateOptions options)
    {
        return _inner.EvaluateAsync(expression, arg, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IJSHandle> EvaluateHandleAsync(string expression, object arg, global::Microsoft.Playwright.LocatorEvaluateHandleOptions options)
    {
        return _inner.EvaluateHandleAsync(expression, arg, options);
    }

    public global::System.Threading.Tasks.Task HideHighlightAsync()
    {
        return _inner.HideHighlightAsync();
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> HighlightAsync(global::Microsoft.Playwright.LocatorHighlightOptions options)
    {
        return _inner.HighlightAsync(options);
    }

    public global::System.Threading.Tasks.Task<bool> IsCheckedAsync(global::Microsoft.Playwright.LocatorIsCheckedOptions options)
    {
        return _inner.IsCheckedAsync(options);
    }

    public global::System.Threading.Tasks.Task<bool> IsDisabledAsync(global::Microsoft.Playwright.LocatorIsDisabledOptions options)
    {
        return _inner.IsDisabledAsync(options);
    }

    public global::System.Threading.Tasks.Task<bool> IsEditableAsync(global::Microsoft.Playwright.LocatorIsEditableOptions options)
    {
        return _inner.IsEditableAsync(options);
    }

    public global::System.Threading.Tasks.Task<bool> IsEnabledAsync(global::Microsoft.Playwright.LocatorIsEnabledOptions options)
    {
        return _inner.IsEnabledAsync(options);
    }

    public global::System.Threading.Tasks.Task<bool> IsHiddenAsync(global::Microsoft.Playwright.LocatorIsHiddenOptions options)
    {
        return _inner.IsHiddenAsync(options);
    }

    public global::System.Threading.Tasks.Task<bool> IsVisibleAsync(global::Microsoft.Playwright.LocatorIsVisibleOptions options)
    {
        return _inner.IsVisibleAsync(options);
    }

    public global::System.Threading.Tasks.Task<byte[]> ScreenshotAsync(global::Microsoft.Playwright.LocatorScreenshotOptions options)
    {
        return _inner.ScreenshotAsync(options);
    }

    public global::System.Threading.Tasks.Task SelectTextAsync(global::Microsoft.Playwright.LocatorSelectTextOptions options)
    {
        return _inner.SelectTextAsync(options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(string files, global::Microsoft.Playwright.LocatorSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(files, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(global::System.Collections.Generic.IEnumerable<string> files, global::Microsoft.Playwright.LocatorSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(files, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(global::Microsoft.Playwright.FilePayload files, global::Microsoft.Playwright.LocatorSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(files, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(global::System.Collections.Generic.IEnumerable<global::Microsoft.Playwright.FilePayload> files, global::Microsoft.Playwright.LocatorSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(files, options);
    }

    public global::System.Threading.Tasks.Task WaitForAsync(global::Microsoft.Playwright.LocatorWaitForOptions options)
    {
        return _inner.WaitForAsync(options);
    }

    public global::System.Threading.Tasks.Task WaitForFunctionAsync(string expression, object arg, global::Microsoft.Playwright.LocatorWaitForFunctionOptions options)
    {
        return _inner.WaitForFunctionAsync(expression, arg, options);
    }
}
