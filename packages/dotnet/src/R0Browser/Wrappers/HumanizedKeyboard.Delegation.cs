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

public sealed partial class HumanizedKeyboard
{
    public global::System.Threading.Tasks.Task DownAsync(string key)
    {
        return _inner.DownAsync(key);
    }

    public global::System.Threading.Tasks.Task InsertTextAsync(string text)
    {
        return _inner.InsertTextAsync(text);
    }

    public global::System.Threading.Tasks.Task PressAsync(string key, global::Microsoft.Playwright.KeyboardPressOptions options)
    {
        return _inner.PressAsync(key, options);
    }

    public global::System.Threading.Tasks.Task UpAsync(string key)
    {
        return _inner.UpAsync(key);
    }
}
