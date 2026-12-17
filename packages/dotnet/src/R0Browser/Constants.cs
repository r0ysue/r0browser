using System.Text.Json;
using System.Text.Json.Serialization;

namespace R0Browser;

/// <summary>The names this launcher reads from the environment.</summary>
public static class EnvNames
{
    public const string ApiKey = "R0_API_KEY";
    public const string CdpUrl = "R0BROWSER_CDP_URL";
    public const string Fingerprint = "R0BROWSER_FINGERPRINT_CONFIG";
    public const string Platform = "R0BROWSER_PLATFORM";
    public const string Email = "R0_EMAIL";
    public const string Password = "R0_PASSWORD";
    public const string CdpHost = "R0BROWSER_CDP_HOST";
    public const string CdpPort = "R0BROWSER_CDP_PORT";
    public const string CloudRequired = "R0_CLOUD_REQUIRED";
    public const string ManagerData = "CLEARCOTE_MANAGER_DATA";
    public const string KernelsDir = "R0_BROWSER_KERNELS_DIR";
}

/// <summary>The timings that decide how long the launcher waits.</summary>
public static class Timings
{
    /// <summary>How long the kernel may take to open its DevTools endpoint.</summary>
    public const int CdpStartupTimeoutMs = 90_000;

    /// <summary>
    /// The kernel hands its configuration to a renderer when that renderer is
    /// created, and the first document of a window can be rendered before the
    /// kernel had a say in it. Such a page keeps showing the values of the
    /// machine, and loading it again does not help: it is the same renderer. A
    /// new tab is a new renderer, so the page is opened in a new tab until the
    /// fingerprint is in place. The licence can take a while to arrive, so the
    /// tries are generous.
    /// </summary>
    public const int FingerprintAttempts = 6;

    public const int FingerprintTimeoutMs = 30_000;

    /// <summary>
    /// A page can show the fingerprint for a moment and fall back to the values
    /// of the machine afterwards, so the values are read a second time before a
    /// page is taken for a page of the environment.
    /// </summary>
    public const int FingerprintSettleMs = 400;
}

/// <summary>What a page is asked for, to decide whether the fingerprint is in place.</summary>
public static class Markers
{
    /// <summary>
    /// The page the fingerprint is read from. The kernel puts its configuration
    /// into a document when that document is committed, so <c>about:blank</c>
    /// never shows it: such a page keeps the values of the machine even in a
    /// browser that is fully configured. A <c>data:</c> document is a real
    /// document and needs no network, which keeps the check independent of the
    /// proxy and of the internet.
    /// </summary>
    public const string DefaultVerifyUrl =
        "data:text/html;charset=utf-8,<title>r0browser</title><h1>r0browser</h1>";

    /// <summary>
    /// The expression a page is asked to evaluate.
    ///
    /// It is an expression that already calls the function it wraps: the .NET
    /// client of Playwright evaluates a string as an expression and hands back
    /// what that expression produces, so a string that is only an arrow
    /// function would answer <c>undefined</c>.
    /// </summary>
    public const string Script =
        "(() => ({ language: navigator.language, timezone: (() => { try { " +
        "return Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { return ''; } })(), " +
        "user_agent: navigator.userAgent }))()";

    /// <summary>
    /// Read the markers out of what a page answered.
    ///
    /// The answer is read by name instead of being deserialized into
    /// <see cref="PageMarkers"/>: the client of Playwright hands the answer to
    /// its own serializer, and a name that carries an underscore
    /// (<c>user_agent</c>) does not reach a property of that class there. A
    /// page that answered nothing, or something that is not an object, says
    /// nothing about the environment, so it reads as <c>null</c>.
    /// </summary>
    public static PageMarkers? FromJson(JsonElement? element)
    {
        if (element == null) return null;
        JsonElement value = element.Value;
        if (value.ValueKind != JsonValueKind.Object) return null;
        return new PageMarkers
        {
            Language = Text(value, "language"),
            Timezone = Text(value, "timezone"),
            UserAgent = Text(value, "user_agent"),
        };
    }

    private static string Text(JsonElement value, string name) =>
        value.TryGetProperty(name, out JsonElement item) && item.ValueKind == JsonValueKind.String
            ? item.GetString() ?? string.Empty
            : string.Empty;
}

/// <summary>The values a page showed when it was asked for its markers.</summary>
public sealed class PageMarkers
{
    [JsonPropertyName("language")]
    public string Language { get; set; } = string.Empty;

    [JsonPropertyName("timezone")]
    public string Timezone { get; set; } = string.Empty;

    [JsonPropertyName("user_agent")]
    public string UserAgent { get; set; } = string.Empty;
}
