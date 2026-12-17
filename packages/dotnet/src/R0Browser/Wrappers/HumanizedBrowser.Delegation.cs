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

public sealed partial class HumanizedBrowser
{
    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.BrowserBindResult> BindAsync(string title, global::Microsoft.Playwright.BrowserBindOptions options)
    {
        return _inner.BindAsync(title, options);
    }

    public global::Microsoft.Playwright.IBrowserType BrowserType
    {
        get => _inner.BrowserType;
    }

    public global::System.Threading.Tasks.Task CloseAsync(global::Microsoft.Playwright.BrowserCloseOptions options)
    {
        return _inner.CloseAsync(options);
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IBrowserContext> Context
    {
        add => _inner.Context += value;
        remove => _inner.Context -= value;
    }

    public event global::System.EventHandler<global::Microsoft.Playwright.IBrowser> Disconnected
    {
        add => _inner.Disconnected += value;
        remove => _inner.Disconnected -= value;
    }

    public global::System.Threading.Tasks.ValueTask DisposeAsync()
    {
        return _inner.DisposeAsync();
    }

    public bool IsConnected
    {
        get => _inner.IsConnected;
    }

    public global::System.Threading.Tasks.Task<global::Microsoft.Playwright.ICDPSession> NewBrowserCDPSessionAsync()
    {
        return _inner.NewBrowserCDPSessionAsync();
    }

    public global::System.Threading.Tasks.Task UnbindAsync()
    {
        return _inner.UnbindAsync();
    }

    public string Version
    {
        get => _inner.Version;
    }
}
