using System;
using System.Collections.Generic;
using System.Reflection;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.Playwright;
using Xunit;

namespace R0Browser.Tests;

public class SessionTests
{
    [Fact]
    public void TheCommandLineIsTheOneTheDesktopClientWrites()
    {
        List<string> command = Session.BuildCommand("/kernel/chrome", 9333, "/profile", new CommandOptions
        {
            ApiKey = "R0AK-secret",
            FingerprintConfigPath = "/profile/fingerprint_config.json",
            WorkerId = 2,
            Headless = true,
            Proxy = "http://127.0.0.1:1080",
            NoSandbox = true,
            Debug = false,
            ExtraArgs = new List<string> { "--window-size=1920,1080" },
            CdpHost = "127.0.0.1",
        });

        Assert.Equal(new List<string>
        {
            "/kernel/chrome",
            "--remote-debugging-port=9333",
            "--remote-debugging-address=127.0.0.1",
            "--no-sandbox",
            "--fingerprint-config=/profile/fingerprint_config.json",
            "--worker-id=2",
            "--headless=new",
            "--user-data-dir=/profile",
            "--no-first-run",
            "--no-default-browser-check",
            "--proxy-server=http://127.0.0.1:1080",
            "--window-size=1920,1080",
        }, command);
    }

    [Fact]
    public void TheKernelSelectsItsEndpointWithoutAUrlSwitch()
    {
        var options = new CommandOptions { ApiBase = CloudAccount.ServiceOrigin(null) };
        List<string> Build() => Session.BuildCommand("/kernel/chrome", 9333, "/profile", options);
        Assert.DoesNotContain(Build(), arg => arg.Contains("r0-api-base"));
        options.ApiBase = "https://example.test";
        Assert.Throws<ArgumentException>(() => Build());
        options.ApiBase = "";
        options.ExtraArgs.Add("--r0-api-base=https://example.test");
        Assert.Throws<ArgumentException>(() => Build());
    }

    [Fact]
    public void TheKeyTravelsInTheEnvironmentAndNeverOnTheCommandLine()
    {
        List<string> command = Session.BuildCommand("/kernel/chrome", 9333, "/profile", new CommandOptions
        {
            ApiKey = "R0AK-secret",
        });

        Assert.DoesNotContain(command, argument => argument.Contains("r0-api-key", StringComparison.Ordinal));
        Assert.DoesNotContain(command, argument => argument.Contains("R0AK-secret", StringComparison.Ordinal));

        var environment = new Dictionary<string, string?> { [EnvNames.ApiKey] = "inherited" };
        Session.ApplyApiKeyEnvironment(environment, "R0AK-secret");
        Assert.Equal("R0AK-secret", environment[EnvNames.ApiKey]);

        Session.ApplyApiKeyEnvironment(environment, string.Empty);
        Assert.False(environment.ContainsKey(EnvNames.ApiKey));
    }

    [Fact]
    public void ACommandLineWithoutTheOptionalSwitchesStaysShort()
    {
        List<string> command = Session.BuildCommand("/kernel/chrome", 9333, "/profile", new CommandOptions
        {
            ApiKey = string.Empty,
            FingerprintConfigPath = string.Empty,
            WorkerId = 0,
            Headless = false,
            Proxy = string.Empty,
            NoSandbox = false,
            Debug = false,
            ExtraArgs = new List<string>(),
        });

        Assert.Equal(new List<string>
        {
            "/kernel/chrome",
            "--remote-debugging-port=9333",
            "--remote-debugging-address=127.0.0.1",
            "--user-data-dir=/profile",
            "--no-first-run",
            "--no-default-browser-check",
        }, command);
    }

    [Fact]
    public async Task TheApiKeyComesFromTheArgumentThenTheEnvironmentThenTheAccount()
    {
        (string key, string source) = await Session.ResolveApiKeyAsync(new LaunchOptions
        {
            ApiKey = " from-argument ",
            UseManagerAccount = false,
        });
        Assert.Equal("from-argument", key);
        Assert.Equal("argument", source);

        Environment.SetEnvironmentVariable(EnvNames.ApiKey, "from-env");
        try
        {
            (string fromEnv, string envSource) = await Session.ResolveApiKeyAsync(new LaunchOptions
            {
                UseManagerAccount = false,
            });
            Assert.Equal("from-env", fromEnv);
            Assert.Equal($"env:{EnvNames.ApiKey}", envSource);
        }
        finally
        {
            Environment.SetEnvironmentVariable(EnvNames.ApiKey, null);
        }

        (string fromAccount, string accountSource) = await Session.ResolveApiKeyAsync(new LaunchOptions
        {
            Account = new FakeAccount("from-account"),
            UseManagerAccount = false,
        });
        Assert.Equal("from-account", fromAccount);
        Assert.Equal("account", accountSource);
    }

    [Fact]
    public async Task WithoutAKeyAndWithoutAnAccountTheLaunchIsRefused()
    {
        Exception missing = await Assert.ThrowsAsync<ApiKeyException>(() =>
            Session.ResolveApiKeyAsync(new LaunchOptions { UseManagerAccount = false }));
        Assert.Contains(EnvNames.ApiKey, missing.Message);

        Exception offline = await Assert.ThrowsAsync<ApiKeyException>(() =>
            Session.ResolveApiKeyAsync(new LaunchOptions { Cloud = false, UseManagerAccount = false }));
        Assert.Contains("Cloud", offline.Message);

        await Assert.ThrowsAsync<ApiKeyException>(() =>
            Session.ResolveApiKeyAsync(new LaunchOptions
            {
                Account = new FakeAccount(null, new Exception("请重新登录")),
                UseManagerAccount = false,
            }));

        await Assert.ThrowsAsync<ApiKeyException>(() =>
            Session.ResolveApiKeyAsync(new LaunchOptions
            {
                Account = new FakeAccount(string.Empty),
                UseManagerAccount = false,
            }));
    }

    [Fact]
    public void TheAddressOfARunningKernelIsReadFromTheArgumentOrTheEnvironment()
    {
        Assert.Equal("http://127.0.0.1:9333", Session.ResolveCdpUrl("9333"));
        Assert.Equal("http://127.0.0.1:9333", Session.ResolveCdpUrl("http://127.0.0.1:9333/"));
        Assert.Equal(string.Empty, Session.ResolveCdpUrl(string.Empty));

        Environment.SetEnvironmentVariable(EnvNames.CdpUrl, "9444");
        try
        {
            Assert.Equal("http://127.0.0.1:9444", Session.ResolveCdpUrl(null));
        }
        finally
        {
            Environment.SetEnvironmentVariable(EnvNames.CdpUrl, null);
        }
    }

    private static readonly FingerprintWanted Wanted = new FingerprintWanted
    {
        Timezone = "Europe/Berlin",
        Language = "de-DE",
        Modules = true,
    };

    private static readonly PageMarkers Good = new PageMarkers
    {
        Language = "de-DE",
        Timezone = "Europe/Berlin",
        UserAgent = "Mozilla/5.0 Chrome/154.0.0.0",
    };

    private static readonly PageMarkers Machine = new PageMarkers
    {
        Language = "en-US",
        Timezone = "Asia/Shanghai",
        UserAgent = "Mozilla/5.0 Chrome/154.0.0.0",
    };

    [Fact]
    public async Task ANewTabIsOpenedUntilTheFingerprintIsInPlace()
    {
        var pages = new Queue<FakePage>();
        pages.Enqueue(FakePage.Create(Machine));
        pages.Enqueue(FakePage.Create(Good));

        FingerprintResult result = await Session.EnsureFingerprintAsync(
            () => Task.FromResult(pages.Dequeue().Page),
            Wanted,
            "data:text/html,x",
            6,
            5000,
            0);

        Assert.True(result.Applied);
        Assert.Equal(2, result.Attempts);
        Assert.NotNull(result.Page);
    }

    [Fact]
    public async Task ALaunchThatNeverShowsItsFingerprintSaysHowManyTabsWereTried()
    {
        var opened = new List<FakePage>();
        FingerprintResult result = await Session.EnsureFingerprintAsync(
            () =>
            {
                FakePage page = FakePage.Create(Machine);
                opened.Add(page);
                return Task.FromResult(page.Page);
            },
            Wanted,
            "data:text/html,x",
            3,
            5000,
            0);

        Assert.False(result.Applied);
        Assert.Equal(3, result.Attempts);
        int closed = 0;
        foreach (FakePage page in opened)
        {
            if (page.Closed) closed += 1;
        }
        Assert.Equal(2, closed);
    }

    [Fact]
    public async Task ABrowserThatCannotOpenATabEndsTheSearch()
    {
        FingerprintResult result = await Session.EnsureFingerprintAsync(
            () => throw new InvalidOperationException("no tab"),
            Wanted,
            "data:text/html,x",
            3,
            5000,
            0);

        Assert.False(result.Applied);
        Assert.Equal(0, result.Attempts);
        Assert.Null(result.Page);
    }

    [Fact]
    public async Task APageThatCannotBeReadIsNotAPageOfTheEnvironment()
    {
        FakePage page = FakePage.Create(Good, gotoFails: true);
        FingerprintResult result = await Session.EnsureFingerprintAsync(
            () => Task.FromResult(page.Page),
            Wanted,
            "data:text/html,x",
            2,
            5000,
            0);

        Assert.False(result.Applied);
        Assert.Equal(2, result.Attempts);
    }

    [Fact]
    public async Task ClosingASessionThatNeverStartedIsHarmless()
    {
        var session = new Session();
        await session.CloseAsync(true);
        Assert.Null(session.Process);
    }

    [Fact]
    public void TheMarkersOfAPageAreReadByName()
    {
        JsonElement answer = JsonSerializer.Deserialize<JsonElement>(
            @"{ ""language"": ""de-DE"", ""timezone"": ""Europe/Berlin"", ""user_agent"": ""Mozilla/5.0 Chrome/154"" }");
        PageMarkers? markers = Markers.FromJson(answer);
        Assert.NotNull(markers);
        Assert.Equal("de-DE", markers!.Language);
        Assert.Equal("Europe/Berlin", markers.Timezone);
        Assert.Equal("Mozilla/5.0 Chrome/154", markers.UserAgent);

        // A page that answered nothing, or something that is not an object,
        // says nothing about the environment.
        Assert.Null(Markers.FromJson(null));
        Assert.Null(Markers.FromJson(JsonSerializer.Deserialize<JsonElement>("null")));
        Assert.Null(Markers.FromJson(JsonSerializer.Deserialize<JsonElement>("42")));
    }

    [Fact]
    public void TheFailureAStrictLaunchRaisesNamesTheKey()
    {
        var session = new Session { ApiKeySource = "argument" };
        FingerprintException failure = Session.FingerprintNotApplied(session, 6);
        Assert.Contains("6 个标签页", failure.Message);
        Assert.Contains("argument", failure.Message);
        Assert.Contains("Strict", failure.Message);
    }

    private sealed class FakeAccount : ICloudAccount
    {
        private readonly string? _key;
        private readonly Exception? _failure;

        public FakeAccount(string? key, Exception? failure = null)
        {
            _key = key;
            _failure = failure;
        }

        public bool Authenticated => true;

        public Task<string> BrowserApiKeyAsync(CancellationToken cancellationToken = default)
        {
            if (_failure != null) return Task.FromException<string>(_failure);
            return Task.FromResult(_key ?? string.Empty);
        }

        public Task<CloudFingerprintPreview> FingerprintPreviewAsync(
            CloudFingerprintRequest request,
            CancellationToken cancellationToken = default) =>
            Task.FromResult(new CloudFingerprintPreview());
    }

    /// <summary>
    /// A page that answers the three calls the fingerprint check makes. The
    /// interface of Playwright is far too wide to implement by hand, so the
    /// calls are intercepted.
    /// </summary>
    public class FakePage : DispatchProxy
    {
        public PageMarkers? Marker { get; set; }

        public bool GotoFails { get; set; }

        public bool Closed { get; private set; }

        public IPage Page { get; private set; } = null!;

        public static FakePage Create(PageMarkers? marker, bool gotoFails = false)
        {
            IPage page = DispatchProxy.Create<IPage, FakePage>();
            var state = (FakePage)(object)page;
            state.Marker = marker;
            state.GotoFails = gotoFails;
            state.Page = page;
            return state;
        }

        protected override object? Invoke(MethodInfo? targetMethod, object?[]? args)
        {
            string name = targetMethod?.Name ?? string.Empty;
            Type returnType = targetMethod?.ReturnType ?? typeof(Task);
            switch (name)
            {
                case "GotoAsync":
                    if (GotoFails) throw new InvalidOperationException("navigation failed");
                    return Completed(returnType, null);
                case "EvaluateAsync":
                {
                    // The launcher asks for the markers without a type, so the
                    // answer is the raw json of the page.
                    Type resultType = returnType.IsGenericType
                        ? returnType.GetGenericArguments()[0]
                        : typeof(object);
                    Type bare = Nullable.GetUnderlyingType(resultType) ?? resultType;
                    object? value = bare == typeof(JsonElement) ? MarkerJson(Marker) : Marker;
                    return Completed(returnType, value);
                }
                case "CloseAsync":
                    Closed = true;
                    return Completed(returnType, null);
                default:
                    throw new NotSupportedException($"测试页面不实现 {name}");
            }
        }

        private static JsonElement MarkerJson(PageMarkers? marker)
        {
            string json = marker == null ? "null" : JsonSerializer.Serialize(marker);
            return JsonSerializer.Deserialize<JsonElement>(json);
        }

        private static readonly MethodInfo FromNullableMethod =
            typeof(FakePage).GetMethod(nameof(FromNullable), BindingFlags.NonPublic | BindingFlags.Static)!;

        private static Task<T?> FromNullable<T>(object? value)
            where T : struct =>
            Task.FromResult<T?>((T?)value);

        private static object Completed(Type returnType, object? value)
        {
            if (returnType == typeof(Task)) return Task.CompletedTask;
            Type resultType = returnType.GetGenericArguments()[0];
            // `Task<T>` and `Task<T?>` are two different types at run time when
            // T is a struct, so a nullable answer gets a task of its own.
            Type? underlying = Nullable.GetUnderlyingType(resultType);
            if (underlying != null)
            {
                return FromNullableMethod.MakeGenericMethod(underlying).Invoke(null, new[] { value })!;
            }
            MethodInfo fromResult = typeof(Task)
                .GetMethod(nameof(Task.FromResult))!
                .MakeGenericMethod(resultType);
            return fromResult.Invoke(null, new[] { value })!;
        }
    }
}
