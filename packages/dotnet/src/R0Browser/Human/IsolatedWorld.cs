// Ported from CloakBrowser (dotnet/src/CloakBrowser/Human/IsolatedWorld.cs).
// CloakBrowser is MIT licensed: Copyright (c) 2026 CloakHQ.
// Adapted to R0Browser: namespace, C# 10 / net6.0 only, no implicit usings.

using System;
using System.Collections.Generic;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.Playwright;

namespace R0Browser.Human;

/// <summary>
/// A CDP isolated execution context for DOM reads.
///
/// It produces clean <c>Error.stack</c> traces (no <c>eval at evaluate</c> frames) and is
/// invisible to <c>querySelector</c> monkey-patches in the main world. The context id is
/// invalidated on navigation and re-created on the next call.
/// </summary>
public sealed class IsolatedWorld
{
    private readonly IPage _page;
    private ICDPSession? _cdp;
    private int? _contextId;

    public IsolatedWorld(IPage page)
    {
        _page = page;
    }

    private async Task<ICDPSession> EnsureCdpAsync()
    {
        if (_cdp == null)
            _cdp = await _page.Context.NewCDPSessionAsync(_page).ConfigureAwait(false);
        return _cdp;
    }

    private async Task<int> CreateWorldAsync()
    {
        ICDPSession cdp = await EnsureCdpAsync().ConfigureAwait(false);
        JsonElement? tree = await cdp.SendAsync("Page.getFrameTree").ConfigureAwait(false);
        string frameId = tree!.Value
            .GetProperty("frameTree")
            .GetProperty("frame")
            .GetProperty("id")
            .GetString()!;
        JsonElement? result = await cdp.SendAsync("Page.createIsolatedWorld", new Dictionary<string, object>
        {
            ["frameId"] = frameId,
            ["worldName"] = string.Empty,
            ["grantUniveralAccess"] = true, // (intentional typo preserved from CDP)
        }).ConfigureAwait(false);
        _contextId = result!.Value.GetProperty("executionContextId").GetInt32();
        return _contextId.Value;
    }

    /// <summary>Evaluate JS in the isolated world. Re-creates a stale context once.
    /// Returns null on failure.</summary>
    public async Task<JsonElement?> EvaluateAsync(string expression)
    {
        if (_contextId == null)
            await CreateWorldAsync().ConfigureAwait(false);

        for (int attempt = 0; attempt < 2; attempt++)
        {
            try
            {
                JsonElement? result = await _cdp!.SendAsync("Runtime.evaluate", new Dictionary<string, object>
                {
                    ["expression"] = expression,
                    ["contextId"] = _contextId!.Value,
                    ["returnByValue"] = true,
                }).ConfigureAwait(false);

                if (result!.Value.TryGetProperty("exceptionDetails", out _))
                {
                    if (attempt == 0)
                    {
                        await CreateWorldAsync().ConfigureAwait(false);
                        continue;
                    }
                    return null;
                }

                if (result.Value.TryGetProperty("result", out JsonElement r) &&
                    r.TryGetProperty("value", out JsonElement v))
                {
                    return v;
                }
                return null;
            }
            catch (Exception)
            {
                if (attempt == 0)
                {
                    _contextId = null;
                    try { await CreateWorldAsync().ConfigureAwait(false); }
                    catch (Exception) { return null; }
                    continue;
                }
                return null;
            }
        }
        return null;
    }

    /// <summary>Evaluate and coerce the result to a bool (false on null/failure).</summary>
    public async Task<bool> EvaluateBoolAsync(string expression)
    {
        JsonElement? v = await EvaluateAsync(expression).ConfigureAwait(false);
        if (v == null) return false;
        return v.Value.ValueKind switch
        {
            JsonValueKind.True => true,
            JsonValueKind.False => false,
            JsonValueKind.Number => v.Value.GetDouble() != 0,
            JsonValueKind.String => !string.IsNullOrEmpty(v.Value.GetString()),
            _ => false,
        };
    }

    /// <summary>Mark the context as stale - call after a navigation.</summary>
    public void Invalidate() => _contextId = null;

    /// <summary>The underlying CDP session (reused for <c>Input.dispatchKeyEvent</c>).</summary>
    public Task<ICDPSession> GetCdpSessionAsync() => EnsureCdpAsync();

    /// <summary>JSON-encode a string for safe embedding in a JS expression.</summary>
    public static string JsonEncode(string s) => JsonSerializer.Serialize(s);
}
