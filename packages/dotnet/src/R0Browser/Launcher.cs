using System;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.Playwright;

namespace R0Browser;

/// <summary>
/// A Playwright browser that is connected to an R0Browser kernel.
///
/// Everything Playwright's browser offers is available through
/// <see cref="Browser"/>, and the few things a kernel launch adds are exposed
/// as properties.
/// </summary>
public sealed class R0BrowserInstance : IAsyncDisposable
{
    private readonly IPlaywright _playwright;
    private readonly IBrowser _browser;
    private readonly Session _session;
    private bool _closed;

    internal R0BrowserInstance(IPlaywright playwright, IBrowser browser, Session session)
    {
        _playwright = playwright;
        _browser = browser;
        _session = session;
    }

    /// <summary>The Playwright browser this object wraps.</summary>
    public IBrowser Browser => _browser;

    /// <summary>Whether <see cref="Browser"/> is routed through the humanize layer.</summary>
    public bool IsHumanized => _browser is Wrappers.HumanizedBrowser;

    /// <summary>The same launch, handing out <paramref name="browser"/> instead.</summary>
    internal R0BrowserInstance WithBrowser(IBrowser browser) =>
        new R0BrowserInstance(_playwright, browser, _session);

    /// <summary>What this launch owns: the kernel, the proxy chain and the profile.</summary>
    public Session Session => _session;

    public string CdpUrl => _session.CdpUrl;

    public int? Pid => _session.Process?.Id;

    public string? ProfileDir => _session.ProfileDir;

    public string KernelVersion => _session.KernelVersion;

    /// <summary>The fingerprint configuration the kernel was started with.</summary>
    public JsonObject? Fingerprint => _session.Fingerprint;

    public string? FingerprintConfigPath => _session.FingerprintConfigPath;

    public string ApiKeySource => _session.ApiKeySource;

    public string FingerprintSource => _session.FingerprintSource;

    public string? LogPath => _session.LogPath;

    /// <summary>Whether a page was found that actually shows the fingerprint.</summary>
    public bool FingerprintVerified => _session.FingerprintVerified;

    /// <summary>How many tabs were opened before the fingerprint was in place.</summary>
    public int FingerprintAttempts => _session.FingerprintAttempts;

    public bool IsConnected => _browser.IsConnected;

    public string Version => _browser.Version;

    /// <summary>Return the default context of the kernel, creating one when needed.</summary>
    public async Task<IBrowserContext> ContextAsync()
    {
        var contexts = _browser.Contexts;
        return contexts.Count > 0 ? contexts[0] : await _browser.NewContextAsync();
    }

    /// <summary>Open a page in the default context of the kernel.</summary>
    public async Task<IPage> NewPageAsync()
    {
        IBrowserContext context = await ContextAsync();
        return await context.NewPageAsync();
    }

    public Task<IBrowserContext> NewContextAsync(BrowserNewContextOptions? options = null) =>
        _browser.NewContextAsync(options);

    public async Task CloseAsync(bool removeProfileDir = false)
    {
        if (_closed) return;
        _closed = true;
        if (_session.Process is { } owned)
        {
            try
            {
                var cdp = await _browser.NewBrowserCDPSessionAsync();
                await cdp.SendAsync("Browser.close").WaitAsync(TimeSpan.FromSeconds(3));
                await owned.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(3));
            }
            catch
            {
                // The connection may disappear as the kernel shuts down.
            }
        }
        try
        {
            await _browser.CloseAsync();
        }
        catch
        {
            // The connection may be gone already; the kernel is stopped either way.
        }
        try
        {
            _playwright.Dispose();
        }
        catch
        {
            // The driver is gone either way.
        }
        await _session.CloseAsync(removeProfileDir);
    }

    public async ValueTask DisposeAsync() => await CloseAsync();

    public override string ToString() =>
        $"R0Browser cdp={CdpUrl} kernel={(KernelVersion.Length > 0 ? KernelVersion : "?")} " +
        $"fingerprint={(FingerprintSource.Length > 0 ? FingerprintSource : "none")}";
}

/// <summary>Start an R0Browser kernel and hand back a browser connected to it over CDP.</summary>
public static class Launcher
{
    /// <summary>
    /// Start a kernel and return a browser connected to it.
    ///
    /// When <see cref="LaunchOptions.CdpUrl"/> names a kernel that is already
    /// running, nothing is started and the browser is connected to that one.
    /// </summary>
    public static async Task<R0BrowserInstance> LaunchAsync(
        LaunchOptions? options = null,
        CancellationToken cancellationToken = default)
    {
        LaunchOptions settings = options ?? new LaunchOptions();
        string url = Session.ResolveCdpUrl(settings.CdpUrl);
        IPlaywright playwright = await Playwright.CreateAsync();

        if (url.Length > 0)
        {
            var external = new Session
            {
                CdpUrl = url,
                ApiKeySource = "external",
            };
            IBrowser attached;
            try
            {
                attached = await playwright.Chromium.ConnectOverCDPAsync(url);
            }
            catch (Exception exc)
            {
                playwright.Dispose();
                throw new LaunchException($"无法连接到 {url}：{exc.Message}");
            }
            if (settings.Humanize)
                attached = Wrappers.Humanize.Browser(attached, ResolveHumanConfig(settings));
            return new R0BrowserInstance(playwright, attached, external);
        }

        Session session;
        try { session = await Session.PrepareAsync(settings, cancellationToken); }
        catch
        {
            playwright.Dispose();
            throw;
        }
        IBrowser browser;
        try
        {
            browser = await playwright.Chromium.ConnectOverCDPAsync(session.CdpUrl);
        }
        catch (Exception exc)
        {
            playwright.Dispose();
            await session.CloseAsync(session.OwnsProfileDir);
            throw new LaunchException($"无法连接到内核的 DevTools 端点 {session.CdpUrl}：{exc.Message}");
        }

        var wrapped = new R0BrowserInstance(playwright, browser, session);
        if (settings.Verify && session.Fingerprint != null)
        {
            FingerprintWanted wanted = Session.VerificationPlan(session, settings.Timezone, settings.Language);
            var contexts = browser.Contexts;
            IBrowserContext context = contexts.Count > 0 ? contexts[0] : await browser.NewContextAsync();
            FingerprintResult result = await Session.EnsureFingerprintAsync(
                () => context.NewPageAsync(),
                wanted,
                string.IsNullOrWhiteSpace(settings.VerifyUrl) ? Markers.DefaultVerifyUrl : settings.VerifyUrl!,
                settings.FingerprintAttempts,
                settings.FingerprintTimeoutMs);
            session.FingerprintAttempts = result.Attempts;
            session.FingerprintVerified = result.Applied;
            if (!result.Applied && settings.Strict)
            {
                await wrapped.CloseAsync(session.OwnsProfileDir);
                throw Session.FingerprintNotApplied(session, result.Attempts);
            }
        }
        if (settings.Humanize)
            return wrapped.WithBrowser(Wrappers.Humanize.Browser(browser, ResolveHumanConfig(settings)));
        return wrapped;
    }

    /// <summary>
    /// The humanize configuration a launch asks for: a ready
    /// <see cref="LaunchOptions.HumanConfig"/> wins, otherwise the preset with the
    /// overrides merged on top of it.
    /// </summary>
    public static Human.HumanConfig ResolveHumanConfig(LaunchOptions settings)
    {
        if (settings == null) throw new ArgumentNullException(nameof(settings));
        if (settings.HumanConfig != null) return settings.HumanConfig;
        return Human.HumanConfigFactory.Resolve(settings.HumanPreset, settings.HumanConfigOverrides);
    }

    /// <summary>Connect to a kernel that is already running, without starting one.</summary>
    public static Task<R0BrowserInstance> ConnectAsync(
        string? cdpUrl = null,
        CancellationToken cancellationToken = default) =>
        LaunchAsync(new LaunchOptions { CdpUrl = cdpUrl }, cancellationToken);
}
