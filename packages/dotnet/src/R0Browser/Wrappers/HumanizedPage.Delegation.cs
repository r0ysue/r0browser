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

public sealed partial class HumanizedPage
{
    public global::Microsoft.Playwright.IAPIRequestContext APIRequest
    {
        get => _inner.APIRequest;
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> AddInitScriptAsync(string script, string scriptPath)
    {
        return _inner.AddInitScriptAsync(script, scriptPath);
    }

    public global::System.Threading.Tasks.Task<string> AriaSnapshotAsync(global::Microsoft.Playwright.PageAriaSnapshotOptions options)
    {
        return _inner.AriaSnapshotAsync(options);
    }

    public global::System.Threading.Tasks.Task BringToFrontAsync()
    {
        return _inner.BringToFrontAsync();
    }

    public global::System.Threading.Tasks.Task CancelPickLocatorAsync()
    {
        return _inner.CancelPickLocatorAsync();
    }

    public global::System.Threading.Tasks.Task ClearConsoleMessagesAsync()
    {
        return _inner.ClearConsoleMessagesAsync();
    }

    public global::System.Threading.Tasks.Task ClearPageErrorsAsync()
    {
        return _inner.ClearPageErrorsAsync();
    }

    public global::Microsoft.Playwright.IClock Clock
    {
        get => _inner.Clock;
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IPage> Close
    {
        add => _inner.Close += value;
        remove => _inner.Close -= value;
    }

    public global::System.Threading.Tasks.Task CloseAsync(global::Microsoft.Playwright.PageCloseOptions options)
    {
        return _inner.CloseAsync(options);
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IConsoleMessage> Console
    {
        add => _inner.Console += value;
        remove => _inner.Console -= value;
    }

    public global::System.Threading.Tasks.Task<global::System.Collections.Generic.IReadOnlyList<global::Microsoft.Playwright.IConsoleMessage>> ConsoleMessagesAsync(global::Microsoft.Playwright.PageConsoleMessagesOptions options)
    {
        return _inner.ConsoleMessagesAsync(options);
    }

    public global::System.Threading.Tasks.Task<string> ContentAsync(global::Microsoft.Playwright.PageContentOptions options)
    {
        return _inner.ContentAsync(options);
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IPage> Crash
    {
        add => _inner.Crash += value;
        remove => _inner.Crash -= value;
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IPage> DOMContentLoaded
    {
        add => _inner.DOMContentLoaded += value;
        remove => _inner.DOMContentLoaded -= value;
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IDialog> Dialog
    {
        add => _inner.Dialog += value;
        remove => _inner.Dialog -= value;
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IDialog> DialogClosed
    {
        add => _inner.DialogClosed += value;
        remove => _inner.DialogClosed -= value;
    }

    public global::System.Threading.Tasks.ValueTask DisposeAsync()
    {
        return _inner.DisposeAsync();
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IDownload> Download
    {
        add => _inner.Download += value;
        remove => _inner.Download -= value;
    }

    public global::System.Threading.Tasks.Task EmulateMediaAsync(global::Microsoft.Playwright.PageEmulateMediaOptions options)
    {
        return _inner.EmulateMediaAsync(options);
    }

    public global::System.Threading.Tasks.Task<T> EvalOnSelectorAllAsync<T>(string selector, string expression, object arg)
    {
        return _inner.EvalOnSelectorAllAsync<T>(selector, expression, arg);
    }

    public global::System.Threading.Tasks.Task<global::System.Text.Json.JsonElement?> EvalOnSelectorAllAsync(string selector, string expression, object arg)
    {
        return _inner.EvalOnSelectorAllAsync(selector, expression, arg);
    }

    public global::System.Threading.Tasks.Task<T> EvalOnSelectorAsync<T>(string selector, string expression, object arg, global::Microsoft.Playwright.PageEvalOnSelectorOptions options)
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

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeBindingAsync(string name, global::System.Action callback)
    {
        return _inner.ExposeBindingAsync(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeBindingAsync(string name, global::System.Action<global::Microsoft.Playwright.BindingSource> callback)
    {
        return _inner.ExposeBindingAsync(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeBindingAsync<T>(string name, global::System.Action<global::Microsoft.Playwright.BindingSource, T> callback)
    {
        return _inner.ExposeBindingAsync<T>(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeBindingAsync<TResult>(string name, global::System.Func<global::Microsoft.Playwright.BindingSource, TResult> callback)
    {
        return _inner.ExposeBindingAsync<TResult>(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeBindingAsync<T, TResult>(string name, global::System.Func<global::Microsoft.Playwright.BindingSource, T, TResult> callback)
    {
        return _inner.ExposeBindingAsync<T, TResult>(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeBindingAsync<T1, T2, TResult>(string name, global::System.Func<global::Microsoft.Playwright.BindingSource, T1, T2, TResult> callback)
    {
        return _inner.ExposeBindingAsync<T1, T2, TResult>(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeBindingAsync<T1, T2, T3, TResult>(string name, global::System.Func<global::Microsoft.Playwright.BindingSource, T1, T2, T3, TResult> callback)
    {
        return _inner.ExposeBindingAsync<T1, T2, T3, TResult>(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeBindingAsync<T1, T2, T3, T4, TResult>(string name, global::System.Func<global::Microsoft.Playwright.BindingSource, T1, T2, T3, T4, TResult> callback)
    {
        return _inner.ExposeBindingAsync<T1, T2, T3, T4, TResult>(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeFunctionAsync(string name, global::System.Action callback)
    {
        return _inner.ExposeFunctionAsync(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeFunctionAsync<T>(string name, global::System.Action<T> callback)
    {
        return _inner.ExposeFunctionAsync<T>(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeFunctionAsync<TResult>(string name, global::System.Func<TResult> callback)
    {
        return _inner.ExposeFunctionAsync<TResult>(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeFunctionAsync<T, TResult>(string name, global::System.Func<T, TResult> callback)
    {
        return _inner.ExposeFunctionAsync<T, TResult>(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeFunctionAsync<T1, T2, TResult>(string name, global::System.Func<T1, T2, TResult> callback)
    {
        return _inner.ExposeFunctionAsync<T1, T2, TResult>(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeFunctionAsync<T1, T2, T3, TResult>(string name, global::System.Func<T1, T2, T3, TResult> callback)
    {
        return _inner.ExposeFunctionAsync<T1, T2, T3, TResult>(name, callback);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> ExposeFunctionAsync<T1, T2, T3, T4, TResult>(string name, global::System.Func<T1, T2, T3, T4, TResult> callback)
    {
        return _inner.ExposeFunctionAsync<T1, T2, T3, T4, TResult>(name, callback);
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IFileChooser> FileChooser
    {
        add => _inner.FileChooser += value;
        remove => _inner.FileChooser -= value;
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> GoBackAsync(global::Microsoft.Playwright.PageGoBackOptions options)
    {
        return _inner.GoBackAsync(options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> GoForwardAsync(global::Microsoft.Playwright.PageGoForwardOptions options)
    {
        return _inner.GoForwardAsync(options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> GotoAsync(string url, global::Microsoft.Playwright.PageGotoOptions options)
    {
        return _inner.GotoAsync(url, options);
    }

    public global::System.Threading.Tasks.Task HideHighlightAsync()
    {
        return _inner.HideHighlightAsync();
    }

    public global::System.Threading.Tasks.Task<bool> IsCheckedAsync(string selector, global::Microsoft.Playwright.PageIsCheckedOptions options)
    {
        return _inner.IsCheckedAsync(selector, options);
    }

    public bool IsClosed
    {
        get => _inner.IsClosed;
    }

    public global::System.Threading.Tasks.Task<bool> IsDisabledAsync(string selector, global::Microsoft.Playwright.PageIsDisabledOptions options)
    {
        return _inner.IsDisabledAsync(selector, options);
    }

    public global::System.Threading.Tasks.Task<bool> IsEditableAsync(string selector, global::Microsoft.Playwright.PageIsEditableOptions options)
    {
        return _inner.IsEditableAsync(selector, options);
    }

    public global::System.Threading.Tasks.Task<bool> IsEnabledAsync(string selector, global::Microsoft.Playwright.PageIsEnabledOptions options)
    {
        return _inner.IsEnabledAsync(selector, options);
    }

    public global::System.Threading.Tasks.Task<bool> IsHiddenAsync(string selector, global::Microsoft.Playwright.PageIsHiddenOptions options)
    {
        return _inner.IsHiddenAsync(selector, options);
    }

    public global::System.Threading.Tasks.Task<bool> IsVisibleAsync(string selector, global::Microsoft.Playwright.PageIsVisibleOptions options)
    {
        return _inner.IsVisibleAsync(selector, options);
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IPage> Load
    {
        add => _inner.Load += value;
        remove => _inner.Load -= value;
    }

    public global::Microsoft.Playwright.IWebStorage LocalStorage
    {
        get => _inner.LocalStorage;
    }

    public event global::System.EventHandler<string> PageError
    {
        add => _inner.PageError += value;
        remove => _inner.PageError -= value;
    }

    public global::System.Threading.Tasks.Task<global::System.Collections.Generic.IReadOnlyList<string>> PageErrorsAsync()
    {
        return _inner.PageErrorsAsync();
    }

    public global::System.Threading.Tasks.Task PauseAsync()
    {
        return _inner.PauseAsync();
    }

    public global::System.Threading.Tasks.Task<byte[]> PdfAsync(global::Microsoft.Playwright.PagePdfOptions options)
    {
        return _inner.PdfAsync(options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> ReloadAsync(global::Microsoft.Playwright.PageReloadOptions options)
    {
        return _inner.ReloadAsync(options);
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IRequest> Request
    {
        add => _inner.Request += value;
        remove => _inner.Request -= value;
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IRequest> RequestFailed
    {
        add => _inner.RequestFailed += value;
        remove => _inner.RequestFailed -= value;
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IRequest> RequestFinished
    {
        add => _inner.RequestFinished += value;
        remove => _inner.RequestFinished -= value;
    }

    public global::System.Threading.Tasks.Task RequestGCAsync()
    {
        return _inner.RequestGCAsync();
    }

    public global::System.Threading.Tasks.Task<global::System.Collections.Generic.IReadOnlyList<global::Microsoft.Playwright.IRequest>> RequestsAsync()
    {
        return _inner.RequestsAsync();
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IResponse> Response
    {
        add => _inner.Response += value;
        remove => _inner.Response -= value;
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> RouteAsync(string url, global::System.Action<global::Microsoft.Playwright.IRoute> handler, global::Microsoft.Playwright.PageRouteOptions options)
    {
        return _inner.RouteAsync(url, handler, options);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> RouteAsync(global::System.Text.RegularExpressions.Regex url, global::System.Action<global::Microsoft.Playwright.IRoute> handler, global::Microsoft.Playwright.PageRouteOptions options)
    {
        return _inner.RouteAsync(url, handler, options);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> RouteAsync(global::System.Func<string, bool> url, global::System.Action<global::Microsoft.Playwright.IRoute> handler, global::Microsoft.Playwright.PageRouteOptions options)
    {
        return _inner.RouteAsync(url, handler, options);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> RouteAsync(string url, global::System.Func<global::Microsoft.Playwright.IRoute, global::System.Threading.Tasks.Task> handler, global::Microsoft.Playwright.PageRouteOptions options)
    {
        return _inner.RouteAsync(url, handler, options);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> RouteAsync(global::System.Text.RegularExpressions.Regex url, global::System.Func<global::Microsoft.Playwright.IRoute, global::System.Threading.Tasks.Task> handler, global::Microsoft.Playwright.PageRouteOptions options)
    {
        return _inner.RouteAsync(url, handler, options);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> RouteAsync(global::System.Func<string, bool> url, global::System.Func<global::Microsoft.Playwright.IRoute, global::System.Threading.Tasks.Task> handler, global::Microsoft.Playwright.PageRouteOptions options)
    {
        return _inner.RouteAsync(url, handler, options);
    }

    public global::System.Threading.Tasks.Task RouteFromHARAsync(string har, global::Microsoft.Playwright.PageRouteFromHAROptions options)
    {
        return _inner.RouteFromHARAsync(har, options);
    }

    public global::System.Threading.Tasks.Task RouteWebSocketAsync(string url, global::System.Action<global::Microsoft.Playwright.IWebSocketRoute> handler)
    {
        return _inner.RouteWebSocketAsync(url, handler);
    }

    public global::System.Threading.Tasks.Task RouteWebSocketAsync(global::System.Text.RegularExpressions.Regex url, global::System.Action<global::Microsoft.Playwright.IWebSocketRoute> handler)
    {
        return _inner.RouteWebSocketAsync(url, handler);
    }

    public global::System.Threading.Tasks.Task RouteWebSocketAsync(global::System.Func<string, bool> url, global::System.Action<global::Microsoft.Playwright.IWebSocketRoute> handler)
    {
        return _inner.RouteWebSocketAsync(url, handler);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IConsoleMessage> RunAndWaitForConsoleMessageAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::Microsoft.Playwright.PageRunAndWaitForConsoleMessageOptions options)
    {
        return _inner.RunAndWaitForConsoleMessageAsync(action, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IDownload> RunAndWaitForDownloadAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::Microsoft.Playwright.PageRunAndWaitForDownloadOptions options)
    {
        return _inner.RunAndWaitForDownloadAsync(action, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IFileChooser> RunAndWaitForFileChooserAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::Microsoft.Playwright.PageRunAndWaitForFileChooserOptions options)
    {
        return _inner.RunAndWaitForFileChooserAsync(action, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> RunAndWaitForNavigationAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::Microsoft.Playwright.PageRunAndWaitForNavigationOptions options)
    {
        return _inner.RunAndWaitForNavigationAsync(action, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IRequest> RunAndWaitForRequestAsync(global::System.Func<global::System.Threading.Tasks.Task> action, string urlOrPredicate, global::Microsoft.Playwright.PageRunAndWaitForRequestOptions options)
    {
        return _inner.RunAndWaitForRequestAsync(action, urlOrPredicate, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IRequest> RunAndWaitForRequestAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::System.Text.RegularExpressions.Regex urlOrPredicate, global::Microsoft.Playwright.PageRunAndWaitForRequestOptions options)
    {
        return _inner.RunAndWaitForRequestAsync(action, urlOrPredicate, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IRequest> RunAndWaitForRequestAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::System.Func<global::Microsoft.Playwright.IRequest, bool> urlOrPredicate, global::Microsoft.Playwright.PageRunAndWaitForRequestOptions options)
    {
        return _inner.RunAndWaitForRequestAsync(action, urlOrPredicate, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IRequest> RunAndWaitForRequestFinishedAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::Microsoft.Playwright.PageRunAndWaitForRequestFinishedOptions options)
    {
        return _inner.RunAndWaitForRequestFinishedAsync(action, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> RunAndWaitForResponseAsync(global::System.Func<global::System.Threading.Tasks.Task> action, string urlOrPredicate, global::Microsoft.Playwright.PageRunAndWaitForResponseOptions options)
    {
        return _inner.RunAndWaitForResponseAsync(action, urlOrPredicate, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> RunAndWaitForResponseAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::System.Text.RegularExpressions.Regex urlOrPredicate, global::Microsoft.Playwright.PageRunAndWaitForResponseOptions options)
    {
        return _inner.RunAndWaitForResponseAsync(action, urlOrPredicate, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> RunAndWaitForResponseAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::System.Func<global::Microsoft.Playwright.IResponse, bool> urlOrPredicate, global::Microsoft.Playwright.PageRunAndWaitForResponseOptions options)
    {
        return _inner.RunAndWaitForResponseAsync(action, urlOrPredicate, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IWebSocket> RunAndWaitForWebSocketAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::Microsoft.Playwright.PageRunAndWaitForWebSocketOptions options)
    {
        return _inner.RunAndWaitForWebSocketAsync(action, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IWorker> RunAndWaitForWorkerAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::Microsoft.Playwright.PageRunAndWaitForWorkerOptions options)
    {
        return _inner.RunAndWaitForWorkerAsync(action, options);
    }

    public global::Microsoft.Playwright.IScreencast Screencast
    {
        get => _inner.Screencast;
    }

    public global::Microsoft.Playwright.IWebStorage SessionStorage
    {
        get => _inner.SessionStorage;
    }

    public global::System.Threading.Tasks.Task SetContentAsync(string html, global::Microsoft.Playwright.PageSetContentOptions options)
    {
        return _inner.SetContentAsync(html, options);
    }

    public void SetDefaultNavigationTimeout(float timeout)
    {
        _inner.SetDefaultNavigationTimeout(timeout);
    }

    public void SetDefaultTimeout(float timeout)
    {
        _inner.SetDefaultTimeout(timeout);
    }

    public global::System.Threading.Tasks.Task SetExtraHTTPHeadersAsync(global::System.Collections.Generic.IEnumerable<global::System.Collections.Generic.KeyValuePair<string, string>> headers)
    {
        return _inner.SetExtraHTTPHeadersAsync(headers);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(string selector, string files, global::Microsoft.Playwright.PageSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(selector, files, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(string selector, global::System.Collections.Generic.IEnumerable<string> files, global::Microsoft.Playwright.PageSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(selector, files, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(string selector, global::Microsoft.Playwright.FilePayload files, global::Microsoft.Playwright.PageSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(selector, files, options);
    }

    public global::System.Threading.Tasks.Task SetInputFilesAsync(string selector, global::System.Collections.Generic.IEnumerable<global::Microsoft.Playwright.FilePayload> files, global::Microsoft.Playwright.PageSetInputFilesOptions options)
    {
        return _inner.SetInputFilesAsync(selector, files, options);
    }

    public global::System.Threading.Tasks.Task SetViewportSizeAsync(int width, int height)
    {
        return _inner.SetViewportSizeAsync(width, height);
    }

    public global::System.Threading.Tasks.Task<string> TitleAsync()
    {
        return _inner.TitleAsync();
    }

    public global::Microsoft.Playwright.ITouchscreen Touchscreen
    {
        get => _inner.Touchscreen;
    }

    public global::System.Threading.Tasks.Task UnrouteAllAsync(global::Microsoft.Playwright.PageUnrouteAllOptions options)
    {
        return _inner.UnrouteAllAsync(options);
    }

    public global::System.Threading.Tasks.Task UnrouteAsync(string url, global::System.Action<global::Microsoft.Playwright.IRoute> handler)
    {
        return _inner.UnrouteAsync(url, handler);
    }

    public global::System.Threading.Tasks.Task UnrouteAsync(global::System.Text.RegularExpressions.Regex url, global::System.Action<global::Microsoft.Playwright.IRoute> handler)
    {
        return _inner.UnrouteAsync(url, handler);
    }

    public global::System.Threading.Tasks.Task UnrouteAsync(global::System.Func<string, bool> url, global::System.Action<global::Microsoft.Playwright.IRoute> handler)
    {
        return _inner.UnrouteAsync(url, handler);
    }

    public global::System.Threading.Tasks.Task UnrouteAsync(string url, global::System.Func<global::Microsoft.Playwright.IRoute, global::System.Threading.Tasks.Task> handler)
    {
        return _inner.UnrouteAsync(url, handler);
    }

    public global::System.Threading.Tasks.Task UnrouteAsync(global::System.Text.RegularExpressions.Regex url, global::System.Func<global::Microsoft.Playwright.IRoute, global::System.Threading.Tasks.Task> handler)
    {
        return _inner.UnrouteAsync(url, handler);
    }

    public global::System.Threading.Tasks.Task UnrouteAsync(global::System.Func<string, bool> url, global::System.Func<global::Microsoft.Playwright.IRoute, global::System.Threading.Tasks.Task> handler)
    {
        return _inner.UnrouteAsync(url, handler);
    }

    public string Url
    {
        get => _inner.Url;
    }

    public global::Microsoft.Playwright.IVideo Video
    {
        get => _inner.Video;
    }

    public global::Microsoft.Playwright.PageViewportSizeResult ViewportSize
    {
        get => _inner.ViewportSize;
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IConsoleMessage> WaitForConsoleMessageAsync(global::Microsoft.Playwright.PageWaitForConsoleMessageOptions options)
    {
        return _inner.WaitForConsoleMessageAsync(options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IDownload> WaitForDownloadAsync(global::Microsoft.Playwright.PageWaitForDownloadOptions options)
    {
        return _inner.WaitForDownloadAsync(options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IFileChooser> WaitForFileChooserAsync(global::Microsoft.Playwright.PageWaitForFileChooserOptions options)
    {
        return _inner.WaitForFileChooserAsync(options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IJSHandle> WaitForFunctionAsync(string expression, object arg, global::Microsoft.Playwright.PageWaitForFunctionOptions options)
    {
        return _inner.WaitForFunctionAsync(expression, arg, options);
    }

    public global::System.Threading.Tasks.Task WaitForLoadStateAsync(global::Microsoft.Playwright.LoadState? state, global::Microsoft.Playwright.PageWaitForLoadStateOptions options)
    {
        return _inner.WaitForLoadStateAsync(state, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> WaitForNavigationAsync(global::Microsoft.Playwright.PageWaitForNavigationOptions options)
    {
        return _inner.WaitForNavigationAsync(options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IRequest> WaitForRequestAsync(string urlOrPredicate, global::Microsoft.Playwright.PageWaitForRequestOptions options)
    {
        return _inner.WaitForRequestAsync(urlOrPredicate, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IRequest> WaitForRequestAsync(global::System.Text.RegularExpressions.Regex urlOrPredicate, global::Microsoft.Playwright.PageWaitForRequestOptions options)
    {
        return _inner.WaitForRequestAsync(urlOrPredicate, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IRequest> WaitForRequestAsync(global::System.Func<global::Microsoft.Playwright.IRequest, bool> urlOrPredicate, global::Microsoft.Playwright.PageWaitForRequestOptions options)
    {
        return _inner.WaitForRequestAsync(urlOrPredicate, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IRequest> WaitForRequestFinishedAsync(global::Microsoft.Playwright.PageWaitForRequestFinishedOptions options)
    {
        return _inner.WaitForRequestFinishedAsync(options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> WaitForResponseAsync(string urlOrPredicate, global::Microsoft.Playwright.PageWaitForResponseOptions options)
    {
        return _inner.WaitForResponseAsync(urlOrPredicate, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> WaitForResponseAsync(global::System.Text.RegularExpressions.Regex urlOrPredicate, global::Microsoft.Playwright.PageWaitForResponseOptions options)
    {
        return _inner.WaitForResponseAsync(urlOrPredicate, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IResponse> WaitForResponseAsync(global::System.Func<global::Microsoft.Playwright.IResponse, bool> urlOrPredicate, global::Microsoft.Playwright.PageWaitForResponseOptions options)
    {
        return _inner.WaitForResponseAsync(urlOrPredicate, options);
    }

    public global::System.Threading.Tasks.Task WaitForTimeoutAsync(float timeout)
    {
        return _inner.WaitForTimeoutAsync(timeout);
    }

    public global::System.Threading.Tasks.Task WaitForURLAsync(string url, global::Microsoft.Playwright.PageWaitForURLOptions options)
    {
        return _inner.WaitForURLAsync(url, options);
    }

    public global::System.Threading.Tasks.Task WaitForURLAsync(global::System.Text.RegularExpressions.Regex url, global::Microsoft.Playwright.PageWaitForURLOptions options)
    {
        return _inner.WaitForURLAsync(url, options);
    }

    public global::System.Threading.Tasks.Task WaitForURLAsync(global::System.Func<string, bool> url, global::Microsoft.Playwright.PageWaitForURLOptions options)
    {
        return _inner.WaitForURLAsync(url, options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IWebSocket> WaitForWebSocketAsync(global::Microsoft.Playwright.PageWaitForWebSocketOptions options)
    {
        return _inner.WaitForWebSocketAsync(options);
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IWorker> WaitForWorkerAsync(global::Microsoft.Playwright.PageWaitForWorkerOptions options)
    {
        return _inner.WaitForWorkerAsync(options);
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IWebSocket> WebSocket
    {
        add => _inner.WebSocket += value;
        remove => _inner.WebSocket -= value;
    }

    public global::Microsoft.Playwright.IWebMCP Webmcp
    {
        get => _inner.Webmcp;
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IWorker> Worker
    {
        add => _inner.Worker += value;
        remove => _inner.Worker -= value;
    }

    public global::System.Collections.Generic.IReadOnlyList<global::Microsoft.Playwright.IWorker> Workers
    {
        get => _inner.Workers;
    }
}
