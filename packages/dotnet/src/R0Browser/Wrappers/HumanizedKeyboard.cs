// Ported from CloakBrowser (dotnet/src/CloakBrowser/Wrappers/HumanizedKeyboard.cs).
// CloakBrowser is MIT licensed: Copyright (c) 2026 CloakHQ.
// Adapted to R0Browser: namespace, explicit delegation (no source generator), C# 10.

#nullable disable

using System.Threading.Tasks;
using Microsoft.Playwright;
using R0Browser.Human;

namespace R0Browser.Wrappers;

/// <summary>
/// Transparent humanizing decorator over Playwright's <see cref="IKeyboard"/>.
///
/// Intercepted (humanized): <c>TypeAsync</c> (per-key timing, safe mistypes, Shift for
/// uppercase and symbols). <c>PressAsync</c>, <c>InsertTextAsync</c>, <c>DownAsync</c> and
/// <c>UpAsync</c> are deliberate primitives and are delegated unchanged by the generated half
/// of this class.
/// </summary>
public sealed partial class HumanizedKeyboard : IKeyboard
{
    private readonly IKeyboard _inner;
    private readonly HumanCursor _cursor;
    private readonly HumanConfig _cfg;

    internal HumanizedKeyboard(IKeyboard inner, HumanCursor cursor, HumanConfig cfg)
    {
        _inner = inner;
        _cursor = cursor;
        _cfg = cfg;
    }

    /// <summary>The original, un-humanized Playwright keyboard (escape hatch for raw speed).</summary>
    public IKeyboard Original => _inner;

    /// <summary>Alias of <see cref="Original"/>.</summary>
    public IKeyboard Inner => _inner;

    public Task TypeAsync(string text, KeyboardTypeOptions options = null) =>
        _cursor.EngineFor(_cfg).KeyboardTypeAsync(text, options?.Delay);
}
