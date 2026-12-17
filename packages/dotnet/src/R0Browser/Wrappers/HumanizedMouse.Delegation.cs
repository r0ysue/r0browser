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

public sealed partial class HumanizedMouse
{
    public global::System.Threading.Tasks.Task DownAsync(global::Microsoft.Playwright.MouseDownOptions options)
    {
        return _inner.DownAsync(options);
    }

    public global::System.Threading.Tasks.Task UpAsync(global::Microsoft.Playwright.MouseUpOptions options)
    {
        return _inner.UpAsync(options);
    }

    public global::System.Threading.Tasks.Task WheelAsync(float deltaX, float deltaY)
    {
        return _inner.WheelAsync(deltaX, deltaY);
    }
}
