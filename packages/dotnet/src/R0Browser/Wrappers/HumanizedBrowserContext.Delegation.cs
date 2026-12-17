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

public sealed partial class HumanizedBrowserContext
{
    public global::Microsoft.Playwright.IAPIRequestContext APIRequest
    {
        get => _inner.APIRequest;
    }

    public global::System.Threading.Tasks.Task AddCookiesAsync(global::System.Collections.Generic.IEnumerable<global::Microsoft.Playwright.Cookie> cookies)
    {
        return _inner.AddCookiesAsync(cookies);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> AddInitScriptAsync(string script, string scriptPath)
    {
        return _inner.AddInitScriptAsync(script, scriptPath);
    }

    public global::Microsoft.Playwright.IBrowser Browser
    {
        get => _inner.Browser;
    }

    public global::System.Threading.Tasks.Task ClearCookiesAsync(global::Microsoft.Playwright.BrowserContextClearCookiesOptions options)
    {
        return _inner.ClearCookiesAsync(options);
    }

    public global::System.Threading.Tasks.Task ClearPermissionsAsync()
    {
        return _inner.ClearPermissionsAsync();
    }

    public global::Microsoft.Playwright.IClock Clock
    {
        get => _inner.Clock;
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IBrowserContext> Close
    {
        add => _inner.Close += value;
        remove => _inner.Close -= value;
    }

    public global::System.Threading.Tasks.Task CloseAsync(global::Microsoft.Playwright.BrowserContextCloseOptions options)
    {
        return _inner.CloseAsync(options);
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IConsoleMessage> Console
    {
        add => _inner.Console += value;
        remove => _inner.Console -= value;
    }

    public global::System.Threading.Tasks.Task<global::System.Collections.Generic.IReadOnlyList<global::Microsoft.Playwright.BrowserContextCookiesResult>> CookiesAsync(string urls)
    {
        return _inner.CookiesAsync(urls);
    }

    public global::System.Threading.Tasks.Task<global::System.Collections.Generic.IReadOnlyList<global::Microsoft.Playwright.BrowserContextCookiesResult>> CookiesAsync(global::System.Collections.Generic.IEnumerable<string> urls)
    {
        return _inner.CookiesAsync(urls);
    }

    public global::System.Threading.Tasks.Task<global::System.Collections.Generic.IReadOnlyList<global::Microsoft.Playwright.BrowserContextCookiesResult>> CookiesAsync()
    {
        return _inner.CookiesAsync();
    }

    public global::Microsoft.Playwright.ICredentials Credentials
    {
        get => _inner.Credentials;
    }

    public global::Microsoft.Playwright.IDebugger Debugger
    {
        get => _inner.Debugger;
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

    public global::System.Threading.Tasks.Task GrantPermissionsAsync(global::System.Collections.Generic.IEnumerable<string> permissions, global::Microsoft.Playwright.BrowserContextGrantPermissionsOptions options)
    {
        return _inner.GrantPermissionsAsync(permissions, options);
    }

    public bool IsClosed
    {
        get => _inner.IsClosed;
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

    public event global::System.EventHandler<global::Microsoft.Playwright.IResponse> Response
    {
        add => _inner.Response += value;
        remove => _inner.Response -= value;
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> RouteAsync(string url, global::System.Action<global::Microsoft.Playwright.IRoute> handler, global::Microsoft.Playwright.BrowserContextRouteOptions options)
    {
        return _inner.RouteAsync(url, handler, options);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> RouteAsync(global::System.Text.RegularExpressions.Regex url, global::System.Action<global::Microsoft.Playwright.IRoute> handler, global::Microsoft.Playwright.BrowserContextRouteOptions options)
    {
        return _inner.RouteAsync(url, handler, options);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> RouteAsync(global::System.Func<string, bool> url, global::System.Action<global::Microsoft.Playwright.IRoute> handler, global::Microsoft.Playwright.BrowserContextRouteOptions options)
    {
        return _inner.RouteAsync(url, handler, options);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> RouteAsync(string url, global::System.Func<global::Microsoft.Playwright.IRoute, global::System.Threading.Tasks.Task> handler, global::Microsoft.Playwright.BrowserContextRouteOptions options)
    {
        return _inner.RouteAsync(url, handler, options);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> RouteAsync(global::System.Text.RegularExpressions.Regex url, global::System.Func<global::Microsoft.Playwright.IRoute, global::System.Threading.Tasks.Task> handler, global::Microsoft.Playwright.BrowserContextRouteOptions options)
    {
        return _inner.RouteAsync(url, handler, options);
    }

    public global::System.Threading.Tasks.Task<global::System.IAsyncDisposable> RouteAsync(global::System.Func<string, bool> url, global::System.Func<global::Microsoft.Playwright.IRoute, global::System.Threading.Tasks.Task> handler, global::Microsoft.Playwright.BrowserContextRouteOptions options)
    {
        return _inner.RouteAsync(url, handler, options);
    }

    public global::System.Threading.Tasks.Task RouteFromHARAsync(string har, global::Microsoft.Playwright.BrowserContextRouteFromHAROptions options)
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

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IConsoleMessage> RunAndWaitForConsoleMessageAsync(global::System.Func<global::System.Threading.Tasks.Task> action, global::Microsoft.Playwright.BrowserContextRunAndWaitForConsoleMessageOptions options)
    {
        return _inner.RunAndWaitForConsoleMessageAsync(action, options);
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

    public global::System.Threading.Tasks.Task SetGeolocationAsync(global::Microsoft.Playwright.Geolocation geolocation)
    {
        return _inner.SetGeolocationAsync(geolocation);
    }

    public global::System.Threading.Tasks.Task SetOfflineAsync(bool offline)
    {
        return _inner.SetOfflineAsync(offline);
    }

    public global::System.Threading.Tasks.Task SetStorageStateAsync(string storageStatePath)
    {
        return _inner.SetStorageStateAsync(storageStatePath);
    }

    public global::System.Threading.Tasks.Task<string> StorageStateAsync(global::Microsoft.Playwright.BrowserContextStorageStateOptions options)
    {
        return _inner.StorageStateAsync(options);
    }

    public global::Microsoft.Playwright.ITracing Tracing
    {
        get => _inner.Tracing;
    }

    public global::System.Threading.Tasks.Task UnrouteAllAsync(global::Microsoft.Playwright.BrowserContextUnrouteAllOptions options)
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

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.IConsoleMessage> WaitForConsoleMessageAsync(global::Microsoft.Playwright.BrowserContextWaitForConsoleMessageOptions options)
    {
        return _inner.WaitForConsoleMessageAsync(options);
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IWebError> WebError
    {
        add => _inner.WebError += value;
        remove => _inner.WebError -= value;
    }
}
