using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.Playwright;

namespace R0Browser;

/// <summary>Everything one launch asks for.</summary>
public sealed class LaunchOptions
{
    /// <summary>Start the kernel without a window.</summary>
    public bool Headless { get; set; } = true;

    /// <summary>The proxy of the browser.</summary>
    public string? Proxy { get; set; }

    public string ProxyUsername { get; set; } = string.Empty;

    public string ProxyPassword { get; set; } = string.Empty;

    /// <summary>The hop used to reach the proxy.</summary>
    public string? Preproxy { get; set; }

    public string PreproxyUsername { get; set; } = string.Empty;

    public string PreproxyPassword { get; set; } = string.Empty;

    /// <summary>A fingerprint configuration that was handed in as an object.</summary>
    public JsonObject? Fingerprint { get; set; }

    /// <summary>A fingerprint configuration that was handed in as the path of a JSON file.</summary>
    public string? FingerprintPath { get; set; }

    public string Timezone { get; set; } = string.Empty;

    /// <summary>A comma separated list such as <c>de-DE,de</c>.</summary>
    public string Language { get; set; } = string.Empty;

    /// <summary><c>windows</c>, <c>macos</c>, <c>linux</c> or <c>android</c>.</summary>
    public string? Platform { get; set; }

    /// <summary>Makes the fingerprint reproducible.</summary>
    public string? Seed { get; set; }

    /// <summary><c>latitude</c>, <c>longitude</c>, <c>ip</c> and <c>accuracy</c>.</summary>
    public JsonObject? Geo { get; set; }

    /// <summary><c>proxy</c> or <c>hide</c>.</summary>
    public string Webrtc { get; set; } = "proxy";

    public bool CdpAntiDetection { get; set; } = true;

    public JsonArray? Cookies { get; set; }

    /// <summary>Falls back to <c>R0_API_KEY</c>, then to the account.</summary>
    public string? ApiKey { get; set; }

    /// <summary>A cloud account from <see cref="CloudLogin"/> or <see cref="ManagerAccount"/>.</summary>
    public ICloudAccount? Account { get; set; }

    /// <summary>
    /// Read the account file of the desktop manager when no account was handed
    /// in and no key was found. The file is only ever read: this launcher never
    /// writes to it.
    /// </summary>
    public bool UseManagerAccount { get; set; } = true;

    /// <summary>The path of the kernel executable.</summary>
    public string? Kernel { get; set; }

    public string? KernelVersion { get; set; }

    /// <summary>Allow the shared CLI to install a missing kernel.</summary>
    public bool Download { get; set; } = true;

    /// <summary>Keep the profile in this directory.</summary>
    public string? UserDataDir { get; set; }

    public int WorkerId { get; set; } = 1;

    /// <summary>Extra kernel arguments.</summary>
    public List<string> Args { get; set; } = new List<string>();

    public bool Debug { get; set; }

    public bool NoSandbox { get; set; } = true;

    public bool Cloud { get; set; } = true;

    /// <summary>Legacy check of the selected service. Use R0_REGION for a temporary preference.</summary>
    public string? ApiBase { get; set; }

    /// <summary>The kernel binds the loopback interface whatever it is given.</summary>
    public string? CdpHost { get; set; }

    public int? CdpPort { get; set; }

    /// <summary>Connect to a kernel that is already running instead of starting one.</summary>
    public string? CdpUrl { get; set; }

    /// <summary>How long the kernel may take to open DevTools.</summary>
    public int TimeoutMs { get; set; } = Timings.CdpStartupTimeoutMs;

    /// <summary>Open tabs until one really shows the fingerprint.</summary>
    public bool Verify { get; set; } = true;

    public string? VerifyUrl { get; set; }

    public int FingerprintAttempts { get; set; } = Timings.FingerprintAttempts;

    public int FingerprintTimeoutMs { get; set; } = Timings.FingerprintTimeoutMs;

    /// <summary>Raise when the fingerprint never shows.</summary>
    public bool Strict { get; set; } = true;

    /// <summary>
    /// Route every input action of this browser through the humanized input layer:
    /// Bezier mouse strokes, a typing cadence with key holds and mistypes, wheel
    /// bursts, and DOM reads through a CDP isolated world. The layer is applied
    /// after the fingerprint check, so the check itself still reads the page the
    /// plain way.
    /// </summary>
    public bool Humanize { get; set; }

    /// <summary>The behavior preset of the humanize layer.</summary>
    public Human.HumanPreset HumanPreset { get; set; } = Human.HumanPreset.Default;

    /// <summary>
    /// A ready configuration; wins over <see cref="HumanPreset"/> and
    /// <see cref="HumanConfigOverrides"/> and is used as it is handed in.
    /// </summary>
    public Human.HumanConfig? HumanConfig { get; set; }

    /// <summary>
    /// Overrides merged on top of the preset (PascalCase or snake_case keys).
    /// A key that names no property of this version is ignored.
    /// </summary>
    public IReadOnlyDictionary<string, object>? HumanConfigOverrides { get; set; }
}

/// <summary>What the command line of a kernel is built from.</summary>
public sealed class CommandOptions
{
    /// <summary>
    /// Not written to the command line: the key travels in the environment of
    /// the kernel (see <see cref="Session.ApplyApiKeyEnvironment"/>).
    /// </summary>
    public string ApiKey { get; set; } = string.Empty;

    public string? FingerprintConfigPath { get; set; }

    public int WorkerId { get; set; } = 1;

    public bool Headless { get; set; }

    public string Proxy { get; set; } = string.Empty;

    public bool NoSandbox { get; set; } = true;

    public bool Debug { get; set; }

    public List<string> ExtraArgs { get; set; } = new List<string>();

    /// <summary>Checks the selected service only. No URL is passed to the kernel.</summary>
    public string ApiBase { get; set; } = string.Empty;

    public string CdpHost { get; set; } = "127.0.0.1";
}

/// <summary>The page that shows the fingerprint, and how many tabs it took.</summary>
public sealed class FingerprintResult
{
    public FingerprintResult(IPage? page, int attempts, bool applied)
    {
        Page = page;
        Attempts = attempts;
        Applied = applied;
    }

    public IPage? Page { get; }

    public int Attempts { get; }

    public bool Applied { get; }
}

/// <summary>
/// Everything one launch owns: the kernel process, the local proxy chain, the
/// profile directory and the fingerprint that was written into it.
/// </summary>
public sealed class Session
{
    private static readonly HttpClient Probe = new HttpClient();

    private StreamWriter? _log;

    public Process? Process { get; internal set; }

    public ProxyChain? Chain { get; internal set; }

    public string? ProfileDir { get; internal set; }

    public bool OwnsProfileDir { get; internal set; }

    public string CdpUrl { get; internal set; } = string.Empty;

    public string KernelVersion { get; internal set; } = string.Empty;

    public string? FingerprintConfigPath { get; internal set; }

    public JsonObject? Fingerprint { get; internal set; }

    public string ApiKeySource { get; internal set; } = string.Empty;

    public string FingerprintSource { get; internal set; } = string.Empty;

    public string? LogPath { get; internal set; }

    /// <summary>Whether a page was found that actually shows the fingerprint.</summary>
    public bool FingerprintVerified { get; internal set; }

    /// <summary>How many tabs were opened before the fingerprint was in place.</summary>
    public int FingerprintAttempts { get; internal set; }

    [DllImport("libc", SetLastError = true)]
    private static extern int kill(int pid, int sig);

    private static void TrySignal(int pid, int sig)
    {
        try
        {
            kill(pid, sig);
        }
        catch
        {
            // A process that cannot be signalled is stopped the hard way below.
        }
    }

    /// <summary>Stop the kernel, the proxy chain and, when asked, the profile.</summary>
    public async Task CloseAsync(bool removeProfileDir = false)
    {
        Process? child = Process;
        Process = null;
        if (child != null)
        {
            try
            {
                if (!child.HasExited)
                {
                    if (OperatingSystem.IsWindows())
                    {
                        child.Kill(entireProcessTree: true);
                    }
                    else
                    {
                        TrySignal(child.Id, 15);
                    }
                }
            }
            catch
            {
                // The process is gone already.
            }

            try
            {
                using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
                await child.WaitForExitAsync(timeout.Token);
            }
            catch
            {
                // The wait ran out, so the process is stopped the hard way.
            }

            try
            {
                if (!child.HasExited) child.Kill(entireProcessTree: true);
            }
            catch
            {
                // Nothing left to stop.
            }

            try
            {
                child.Dispose();
            }
            catch
            {
                // A handle that cannot be released is not worth a failure.
            }
        }

        if (Chain != null)
        {
            try
            {
                await Chain.StopAsync();
            }
            catch
            {
                // The chain is closed either way.
            }
            Chain = null;
        }

        if (_log != null)
        {
            try
            {
                _log.Dispose();
            }
            catch
            {
                // The log is not needed any more.
            }
            _log = null;
        }

        if (removeProfileDir && OwnsProfileDir && !string.IsNullOrEmpty(ProfileDir))
        {
            try
            {
                Directory.Delete(ProfileDir!, true);
            }
            catch
            {
                // A profile that cannot be removed is left behind.
            }
        }
    }

    internal void AttachLog(StreamWriter writer) => _log = writer;

    /// <summary>Return the key and where it came from; without a key the kernel loads no fingerprint.</summary>
    public static async Task<(string Key, string Source)> ResolveApiKeyAsync(
        LaunchOptions options,
        CancellationToken cancellationToken = default)
    {
        if (!string.IsNullOrWhiteSpace(options.ApiKey))
        {
            return (options.ApiKey!.Trim(), "argument");
        }
        string fromEnv = (Environment.GetEnvironmentVariable(EnvNames.ApiKey) ?? string.Empty).Trim();
        if (fromEnv.Length > 0) return (fromEnv, $"env:{EnvNames.ApiKey}");

        ICloudAccount? account = options.Account;
        if (account == null && options.Cloud && options.UseManagerAccount) account = ManagerAccount.TryLoad();
        if (account == null)
        {
            if (!options.Cloud)
            {
                throw new ApiKeyException(
                    $"未提供 API Key（参数 ApiKey 或环境变量 {EnvNames.ApiKey}），且已关闭云端（Cloud = false）。" +
                    "没有 Key 内核不会加载任何指纹模块。");
            }
            throw new ApiKeyException(
                $"未提供 API Key（参数 ApiKey 或环境变量 {EnvNames.ApiKey}），也没有可用的云端账号。" +
                $"请设置 {EnvNames.ApiKey}，或把 CloudLogin 的返回值作为 Account 传入。");
        }

        string key;
        try
        {
            key = await account.BrowserApiKeyAsync(cancellationToken);
        }
        catch (Exception exc)
        {
            throw new ApiKeyException(
                $"无法从云端账号取得 API Key：{exc.Message}。" +
                $"请在 R0Browser 管理器里登录云端账号，或设置环境变量 {EnvNames.ApiKey}。");
        }
        if (string.IsNullOrWhiteSpace(key)) throw new ApiKeyException("云端账号没有可用的默认 API Key");
        return (key, "account");
    }

    private static int FreePort()
    {
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        try
        {
            return ((IPEndPoint)listener.LocalEndpoint).Port;
        }
        finally
        {
            listener.Stop();
        }
    }

    /// <summary>What the DevTools endpoint of a kernel answers, or null when it answers nothing.</summary>
    public static async Task<JsonObject?> CdpVersionAsync(
        int port,
        int timeoutMs = 1000,
        CancellationToken cancellationToken = default)
    {
        try
        {
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(timeoutMs);
            using HttpResponseMessage response = await Probe.GetAsync(
                $"http://127.0.0.1:{port}/json/version",
                timeout.Token);
            if (!response.IsSuccessStatusCode) return null;
            string body = await response.Content.ReadAsStringAsync();
            return JsonNode.Parse(body) as JsonObject;
        }
        catch
        {
            return null;
        }
    }

    private static async Task<bool> WaitForCdpAsync(
        int port,
        Process? child,
        int timeoutMs,
        CancellationToken cancellationToken)
    {
        DateTime deadline = DateTime.UtcNow.AddMilliseconds(timeoutMs);
        while (DateTime.UtcNow < deadline)
        {
            if (child != null && child.HasExited) return false;
            if (await CdpVersionAsync(port, 1000, cancellationToken) != null) return true;
            await Task.Delay(250, cancellationToken);
        }
        return false;
    }

    private static string NormalizeProxy(string? proxy)
    {
        string text = (proxy ?? string.Empty).Trim();
        if (text.Length == 0) return string.Empty;
        if (!text.Contains("://", StringComparison.Ordinal)) return $"http://{text}";
        return text;
    }

    /// <summary>
    /// The environment of a kernel: the key travels as <c>R0_API_KEY</c> and
    /// never on the command line, because a command line is readable by every
    /// other process on the machine and ends up in process listings, crash
    /// dumps and support logs. A launch without a key removes the variable, so
    /// a key that happens to be in the environment of this process is not
    /// handed to the kernel.
    /// </summary>
    public static void ApplyApiKeyEnvironment(IDictionary<string, string?> environment, string apiKey)
    {
        if (apiKey.Length > 0) environment[EnvNames.ApiKey] = apiKey;
        else environment.Remove(EnvNames.ApiKey);
    }

    /// <summary>The command line of a kernel: the one the desktop client writes.</summary>
    public static List<string> BuildCommand(string executable, int port, string profileDir, CommandOptions options)
    {
        var command = new List<string>
        {
            executable,
            $"--remote-debugging-port={port}",
            $"--remote-debugging-address={(options.CdpHost.Length > 0 ? options.CdpHost : "127.0.0.1")}",
        };
        if (options.NoSandbox) command.Add("--no-sandbox");
        if (options.Debug) command.AddRange(new[] { "--enable-logging=stderr", "--log-level=0", "--v=1" });
        if (!string.IsNullOrEmpty(options.ApiBase) && options.ApiBase.TrimEnd('/') != CloudAccount.ServiceOrigin(null))
            throw new ArgumentException("ApiBase cannot override the kernel region. Set R0_REGION instead.");
        if (!string.IsNullOrEmpty(options.FingerprintConfigPath))
        {
            command.Add($"--fingerprint-config={options.FingerprintConfigPath}");
        }
        if (options.WorkerId != 0) command.Add($"--worker-id={options.WorkerId}");
        if (options.Headless) command.Add("--headless=new");
        command.Add($"--user-data-dir={profileDir}");
        command.Add("--no-first-run");
        command.Add("--no-default-browser-check");
        if (options.Proxy.Length > 0) command.Add($"--proxy-server={options.Proxy}");
        foreach (string argument in options.ExtraArgs)
        {
            if (argument.Split('=')[0].Trim().TrimStart('-', '/').Equals("r0-api-base", StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("The kernel selects its own API endpoint. Remove --r0-api-base.");
            command.Add(argument);
        }
        return command;
    }

    /// <summary>Resolve the kernel, the key and the fingerprint, and start the kernel.</summary>
    public static async Task<Session> PrepareAsync(LaunchOptions options, CancellationToken cancellationToken = default)
    {
        KernelEntry kernel;
        try { kernel = Kernel.Resolve(options.Kernel, options.KernelVersion); }
        catch (KernelNotFoundException) when (options.Cloud && options.Download &&
            string.IsNullOrWhiteSpace(options.Kernel) && (string.IsNullOrEmpty(options.KernelVersion) ||
            Kernel.IsVersion(options.KernelVersion)))
        {
            await CliRuntime.InstallAsync(options.KernelVersion, cancellationToken);
            kernel = Kernel.Resolve(options.Kernel, options.KernelVersion);
        }

        ICloudAccount? account = options.Account;
        if (account == null && options.Cloud && options.UseManagerAccount &&
            string.IsNullOrWhiteSpace(options.ApiKey) &&
            string.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable(EnvNames.ApiKey)))
        {
            account = ManagerAccount.TryLoad();
        }

        (string key, string keySource) = await ResolveApiKeyAsync(
            new LaunchOptions
            {
                ApiKey = options.ApiKey,
                Cloud = options.Cloud,
                Account = account,
                UseManagerAccount = options.UseManagerAccount,
            },
            cancellationToken);

        if (account == null && options.Cloud) account = CloudAccount.ForApiKey(key);
        FingerprintSource source = await global::R0Browser.Fingerprint.ResolveAsync(
            new FingerprintRequest
            {
                Fingerprint = options.Fingerprint,
                FingerprintPath = options.FingerprintPath,
                Platform = options.Platform,
                Timezone = options.Timezone,
                Language = options.Language,
                Seed = options.Seed,
                KernelVersion = kernel.Version,
                Cloud = options.Cloud,
                Account = account,
            },
            cancellationToken);

        JsonObject config = global::R0Browser.Fingerprint.BuildConfig(
            source.Raw,
            new FingerprintSettings
            {
                Timezone = options.Timezone,
                Language = options.Language,
                Geo = options.Geo,
                Webrtc = options.Webrtc,
                CdpAntiDetection = options.CdpAntiDetection,
                Cookies = options.Cookies,
            });

        var session = new Session
        {
            KernelVersion = kernel.Version,
            ApiKeySource = keySource,
            FingerprintSource = source.Source,
            Fingerprint = config,
        };

        string profileDir;
        if (!string.IsNullOrWhiteSpace(options.UserDataDir))
        {
            profileDir = Path.GetFullPath(options.UserDataDir!);
            Directory.CreateDirectory(profileDir);
        }
        else
        {
            profileDir = Path.Combine(Path.GetTempPath(), "r0browser-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(profileDir);
            session.OwnsProfileDir = true;
        }
        session.ProfileDir = profileDir;

        string configPath = Path.Combine(profileDir, "fingerprint_config.json");
        File.WriteAllText(configPath, config.ToJsonString(new System.Text.Json.JsonSerializerOptions
        {
            WriteIndented = true,
        }));
        session.FingerprintConfigPath = configPath;
        global::R0Browser.Fingerprint.WriteProfileLanguage(profileDir, options.Language);

        string kernelProxy = NormalizeProxy(options.Proxy);
        if (kernelProxy.Length > 0 &&
            (options.ProxyUsername.Length > 0 ||
             options.ProxyPassword.Length > 0 ||
             !string.IsNullOrWhiteSpace(options.Preproxy)))
        {
            var chain = new ProxyChain(
                kernelProxy,
                options.ProxyUsername,
                options.ProxyPassword,
                options.Preproxy ?? string.Empty,
                options.PreproxyUsername,
                options.PreproxyPassword);
            session.Chain = chain;
            kernelProxy = await chain.StartAsync(cancellationToken);
        }

        int wantedPort = options.CdpPort ?? 0;
        if (wantedPort == 0)
        {
            string fromEnv = (Environment.GetEnvironmentVariable(EnvNames.CdpPort) ?? string.Empty).Trim();
            if (fromEnv.Length > 0 && int.TryParse(fromEnv, out int envPort)) wantedPort = envPort;
        }
        int port = wantedPort != 0 ? wantedPort : FreePort();

        string cdpHost = (options.CdpHost ?? Environment.GetEnvironmentVariable(EnvNames.CdpHost) ?? string.Empty).Trim();
        if (cdpHost.Length == 0) cdpHost = "127.0.0.1";

        List<string> command = BuildCommand(
            kernel.Executable,
            port,
            profileDir,
            new CommandOptions
            {
                FingerprintConfigPath = configPath,
                WorkerId = options.WorkerId,
                Headless = options.Headless,
                Proxy = kernelProxy,
                NoSandbox = options.NoSandbox,
                Debug = options.Debug,
                ExtraArgs = options.Args,
                ApiBase = options.ApiBase ?? string.Empty,
                CdpHost = cdpHost,
            });

        string logPath = Path.Combine(profileDir, "kernel.log");
        session.LogPath = logPath;

        var startInfo = new ProcessStartInfo
        {
            FileName = command[0],
            UseShellExecute = false,
            CreateNoWindow = true,
            WorkingDirectory = profileDir,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        foreach (string argument in command.Skip(1)) startInfo.ArgumentList.Add(argument);
        // The key travels in the environment only: it never shows up on the
        // command line of the process, which every process on the machine can
        // read.
        ApplyApiKeyEnvironment(startInfo.Environment, key);

        Process child;
        try
        {
            child = Process.Start(startInfo) ?? throw new LaunchException("内核进程没有启动");
        }
        catch (Exception exc) when (!(exc is LaunchException))
        {
            await session.CloseAsync(session.OwnsProfileDir);
            throw new LaunchException($"内核没有启动：{exc.Message}");
        }

        var writer = new StreamWriter(
            new FileStream(logPath, FileMode.Create, FileAccess.Write, FileShare.ReadWrite))
        {
            AutoFlush = true,
        };
        child.OutputDataReceived += (_, args) =>
        {
            if (args.Data == null) return;
            lock (writer) writer.WriteLine(args.Data);
        };
        child.ErrorDataReceived += (_, args) =>
        {
            if (args.Data == null) return;
            lock (writer) writer.WriteLine(args.Data);
        };
        child.BeginOutputReadLine();
        child.BeginErrorReadLine();
        session.AttachLog(writer);
        session.Process = child;
        session.CdpUrl = $"http://127.0.0.1:{port}";

        int timeout = options.TimeoutMs > 0 ? options.TimeoutMs : Timings.CdpStartupTimeoutMs;
        if (!await WaitForCdpAsync(port, child, timeout, cancellationToken))
        {
            string tail = string.Empty;
            try
            {
                string text = File.ReadAllText(logPath);
                tail = text.Length > 2000 ? text.Substring(text.Length - 2000) : text;
            }
            catch
            {
                // No log to show.
            }
            await session.CloseAsync(session.OwnsProfileDir);
            throw new LaunchException(
                $"内核没有在 {timeout / 1000} 秒内打开 DevTools 端口。内核日志：{logPath}\n{tail}");
        }
        return session;
    }

    /// <summary>The address of a kernel that is already running, if one was named.</summary>
    public static string ResolveCdpUrl(string? cdpUrl)
    {
        string url = (cdpUrl ?? Environment.GetEnvironmentVariable(EnvNames.CdpUrl) ?? string.Empty).Trim();
        if (url.Length == 0) return string.Empty;
        if (url.All(char.IsDigit)) return $"http://127.0.0.1:{url}";
        return url.TrimEnd('/');
    }

    private static async Task ClosePagesAsync(IEnumerable<IPage> pages)
    {
        foreach (IPage page in pages)
        {
            try
            {
                await page.CloseAsync();
            }
            catch
            {
                // A page that cannot be closed is left to the browser.
            }
        }
    }

    /// <summary>Open a new tab until the fingerprint holds.</summary>
    public static async Task<FingerprintResult> EnsureFingerprintAsync(
        Func<Task<IPage>> openPage,
        FingerprintWanted wanted,
        string url,
        int attempts = Timings.FingerprintAttempts,
        int timeoutMs = Timings.FingerprintTimeoutMs,
        int settleMs = Timings.FingerprintSettleMs)
    {
        DateTime deadline = DateTime.UtcNow.AddMilliseconds(timeoutMs);
        var pages = new List<IPage>();
        for (int attempt = 1; attempt <= Math.Max(1, attempts); attempt += 1)
        {
            IPage page;
            try
            {
                page = await openPage();
            }
            catch
            {
                break;
            }
            pages.Add(page);
            try
            {
                await page.GotoAsync(url, new PageGotoOptions
                {
                    WaitUntil = WaitUntilState.DOMContentLoaded,
                    Timeout = 20_000,
                });
                PageMarkers? seen = Markers.FromJson(await page.EvaluateAsync(Markers.Script));
                if (global::R0Browser.Fingerprint.InPlace(wanted, seen))
                {
                    await Task.Delay(settleMs);
                    PageMarkers? again = Markers.FromJson(await page.EvaluateAsync(Markers.Script));
                    if (global::R0Browser.Fingerprint.InPlace(wanted, again))
                    {
                        await ClosePagesAsync(pages.Take(pages.Count - 1));
                        return new FingerprintResult(page, attempt, true);
                    }
                }
            }
            catch
            {
                // A page that could not be read says nothing, so the next tab is tried.
            }
            if (DateTime.UtcNow >= deadline) break;
            if (attempt < attempts && settleMs > 0)
                await Task.Delay(Math.Clamp((int)(deadline - DateTime.UtcNow).TotalMilliseconds, 0, settleMs));
        }
        await ClosePagesAsync(pages.Take(Math.Max(0, pages.Count - 1)));
        return new FingerprintResult(
            pages.Count > 0 ? pages[pages.Count - 1] : null,
            pages.Count,
            false);
    }

    /// <summary>The values a page has to show.</summary>
    public static FingerprintWanted VerificationPlan(Session session, string timezone, string language) =>
        global::R0Browser.Fingerprint.Markers(timezone, language, session.Fingerprint);

    /// <summary>The failure a strict launch raises.</summary>
    public static FingerprintException FingerprintNotApplied(Session session, int used) =>
        new FingerprintException(
            $"内核已启动，但试了 {used} 个标签页都没有显示出配置的指纹。" +
            $"最常见的原因是 API Key 无效或已过期（来源：{session.ApiKeySource}）。" +
            "可传入 Strict = false 跳过这项检查。");
}
