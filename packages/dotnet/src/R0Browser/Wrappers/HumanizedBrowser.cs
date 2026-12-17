// Ported from CloakBrowser (dotnet/src/CloakBrowser/Wrappers/HumanizedBrowser.cs).
// CloakBrowser is MIT licensed: Copyright (c) 2026 CloakHQ.
// Adapted to R0Browser: namespace, explicit delegation (no source generator), C# 10,
// no viewport defaults (R0Browser has no ViewportDefaults equivalent).

#nullable disable

using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Microsoft.Playwright;
using R0Browser.Human;

namespace R0Browser.Wrappers;

/// <summary>
/// Transparent humanizing decorator over Playwright's <see cref="IBrowser"/>.
///
/// Intercepted: <c>NewPageAsync</c> / <c>NewContextAsync</c> / <c>Contexts</c> return
/// humanized pages and contexts so the entire object graph reachable from the browser
/// is humanized. Everything else is delegated to the inner browser by the generated half of
/// this class.
/// </summary>
public sealed partial class HumanizedBrowser : IBrowser
{
    private readonly IBrowser _inner;
    private readonly HumanConfig _cfg;

    internal HumanizedBrowser(IBrowser inner, HumanConfig cfg)
    {
        _inner = inner;
        _cfg = cfg;
    }

    /// <summary>The original, un-humanized Playwright browser (escape hatch).</summary>
    public IBrowser Original => _inner;

    /// <summary>Alias of <see cref="Original"/>.</summary>
    public IBrowser Inner => _inner;

    public async Task<IPage> NewPageAsync(BrowserNewPageOptions options = null) =>
        await Humanize.WrapPageAsync(
            await _inner.NewPageAsync(options).ConfigureAwait(false),
            _cfg).ConfigureAwait(false);

    public async Task<IBrowserContext> NewContextAsync(BrowserNewContextOptions options = null) =>
        Humanize.Context(
            await _inner.NewContextAsync(options).ConfigureAwait(false),
            _cfg);

    public IReadOnlyList<IBrowserContext> Contexts =>
        _inner.Contexts.Select(c => Humanize.Context(c, _cfg)).ToList();
}
