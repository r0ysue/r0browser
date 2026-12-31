using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;
using Xunit;

namespace R0Browser.Tests;

/// <summary>
/// 云端账号的测试。全部用假的 HttpMessageHandler，不碰网络。
/// </summary>
public sealed class CloudTests : IDisposable
{
    private const string Origin = "https://cloud.test";
    private const string LoginPath = "/api/v1/auth/login";
    private const string MePath = "/api/v1/me";
    private const string RegisterPath = "/api/v1/client/register";
    private const string RefreshPath = "/api/v1/auth/refresh";
    private const string RevealPath = "/api/v1/me/api-keys/default/reveal";
    private const string PreviewPath = "/api/v1/client/fingerprints/generate-v3";
    private const string ReleasesPath = "/api/v1/public/releases";

    private readonly List<string> _directories = new List<string>();

    [Theory]
    [InlineData(0)]
    [InlineData(1)]
    public async Task LaunchKey_StoresOnlyDeviceAndChecksAvailableConnections(int active)
    {
        const string exchange = "/api/v1/auth/cli/key-exchange";
        var router = new Router()
            .On(exchange, HttpStatusCode.OK, "{\"scope\":\"browser\",\"access_token\":\"preview\"}")
            .On("/api/v1/me/entitlement", HttpStatusCode.OK,
                "{\"total_instances\":1,\"active_connections\":" + active + "}")
            .On(PreviewPath, HttpStatusCode.OK, "{\"fingerprint_config\":{}}");
        var handler = new FakeHandler(router.Respond);
        string directory = NewDirectory();
        // This fixture verifies the international storage layout regardless of the developer's saved choice.
        string? previous = Environment.GetEnvironmentVariable("R0_REGION");
        CloudAccount account;
        try
        {
            Environment.SetEnvironmentVariable("R0_REGION", "global");
            account = CloudAccount.ForApiKey("test-key", directory, new HttpClient(handler));
        }
        finally { Environment.SetEnvironmentVariable("R0_REGION", previous); }
        var task = account.FingerprintPreviewAsync(new CloudFingerprintRequest());
        if (active == 0)
        {
            Assert.NotNull((await task).FingerprintConfig);
            Assert.Equal("Bearer preview", Assert.Single(handler.Where(PreviewPath)).Authorization);
        }
        else
        {
            var failure = await Assert.ThrowsAsync<CloudException>(() => task);
            Assert.Contains("CONNECTION_LIMIT_REACHED", failure.Message);
            Assert.Empty(handler.Where(PreviewPath));
        }
        var body = JsonNode.Parse(Assert.Single(handler.Where(exchange)).Body!)!.AsObject();
        Assert.Equal("test-key", body["api_key"]!.GetValue<string>());
        string file = Assert.Single(Directory.GetFiles(Path.Combine(directory, "international")));
        Assert.Equal("sdk-installation.id", Path.GetFileName(file));
        Assert.Equal(body["installation_id"]!.GetValue<string>(), File.ReadAllText(file));
        Assert.False(account.Authenticated);
    }

    public void Dispose()
    {
        foreach (string directory in _directories)
        {
            try
            {
                Directory.Delete(directory, true);
            }
            catch
            {
                // 临时目录删不掉不影响测试结果。
            }
        }
        _directories.Clear();
    }

    // ----------------------------------------------------------------------- //
    // 登录
    // ----------------------------------------------------------------------- //

    [Fact]
    public async Task Login_WrongPassword_UsesTheMessageOfTheServiceAndTheStatus()
    {
        var router = new Router().On(LoginPath, HttpStatusCode.Unauthorized,
            "{\"error\":\"邮箱或密码不正确\"}");
        FakeHandler handler = new FakeHandler(router.Respond);
        string directory = NewDirectory();
        var account = new CloudAccount(directory, false, Origin, 5_000, new HttpClient(handler));

        CloudException failure = await Assert.ThrowsAsync<CloudException>(
            () => account.LoginAsync("user@example.com", "wrong"));

        Assert.Equal("邮箱或密码不正确", failure.Message);
        Assert.Equal(401, failure.Status);
        Assert.False(account.Authenticated);

        // 安装标识在发出任何请求之前就已经落盘。
        JsonObject saved = ReadAccountFile(directory);
        Assert.False(string.IsNullOrEmpty(saved["installation_id"]!.GetValue<string>()));
    }

    [Fact]
    public async Task Login_FailureWithoutBody_UsesTheGenericMessage()
    {
        var router = new Router().On(LoginPath, _ => new HttpResponseMessage(HttpStatusCode.BadGateway)
        {
            Content = new StringContent("不是 JSON", Encoding.UTF8, "text/plain"),
        });
        FakeHandler handler = new FakeHandler(router.Respond);
        var account = new CloudAccount(NewDirectory(), false, Origin, 5_000, new HttpClient(handler));

        CloudException failure = await Assert.ThrowsAsync<CloudException>(
            () => account.LoginAsync("user@example.com", "wrong"));

        Assert.Equal("云端请求失败", failure.Message);
        Assert.Equal(502, failure.Status);
    }

    [Fact]
    public async Task Login_RegistersTheDeviceAndKeepsTheSession()
    {
        var router = new Router()
            .On(LoginPath, HttpStatusCode.OK,
                "{\"access_token\":\"access-1\",\"refresh_token\":\"refresh-1\"}")
            .On(MePath, HttpStatusCode.OK,
                "{\"entitlement\":{\"active\":true},\"email\":\"user@example.com\"}")
            .On(RegisterPath, HttpStatusCode.OK,
                "{\"access_token\":\"device-access\",\"refresh_token\":\"device-refresh\"}");
        FakeHandler handler = new FakeHandler(router.Respond);
        string directory = NewDirectory();
        var account = new CloudAccount(directory, false, Origin, 5_000, new HttpClient(handler));

        JsonObject info = await account.LoginAsync("user@example.com", "secret");

        Assert.True(account.Authenticated);
        Assert.True(info["signed_in"]!.GetValue<bool>());
        RecordedRequest register = Assert.Single(handler.Where(RegisterPath));
        JsonObject body = JsonNode.Parse(register.Body!)!.AsObject();
        Assert.False(string.IsNullOrEmpty(body["installation_id"]!.GetValue<string>()));
        Assert.False(string.IsNullOrEmpty(body["name"]!.GetValue<string>()));
        Assert.Equal(Paths.KernelPlatformId(), body["platform"]!.GetValue<string>());
        Assert.Equal("Bearer access-1", register.Authorization);
        Assert.False(ReadAccountFile(directory)["needs_device_registration"]!.GetValue<bool>());
    }

    [Fact]
    public async Task Login_InactiveEntitlement_WaitsForADevice()
    {
        var router = new Router()
            .On(LoginPath, HttpStatusCode.OK,
                "{\"access_token\":\"access-1\",\"refresh_token\":\"refresh-1\"}")
            .On(MePath, HttpStatusCode.OK, "{\"entitlement\":{\"active\":false}}");
        FakeHandler handler = new FakeHandler(router.Respond);
        string directory = NewDirectory();
        var account = new CloudAccount(directory, false, Origin, 5_000, new HttpClient(handler));

        JsonObject info = await account.LoginAsync("user@example.com", "secret");

        Assert.True(account.Authenticated);
        Assert.Empty(handler.Where(RegisterPath));
        Assert.True(ReadAccountFile(directory)["needs_device_registration"]!.GetValue<bool>());
        Assert.NotNull(info);
    }

    // ----------------------------------------------------------------------- //
    // 刷新与 API Key
    // ----------------------------------------------------------------------- //

    [Fact]
    public async Task BrowserApiKey_RefreshesOnceOn401AndThenSucceeds()
    {
        int revealCalls = 0;
        var router = new Router()
            .On(RevealPath, _ =>
            {
                revealCalls += 1;
                return revealCalls == 1
                    ? Json(HttpStatusCode.Unauthorized, "{\"error\":\"令牌已过期\"}")
                    : Json(HttpStatusCode.OK, "{\"api_key\":\"KEY-FROM-SERVICE\"}");
            })
            .On(RefreshPath, HttpStatusCode.OK,
                "{\"access_token\":\"access-2\",\"refresh_token\":\"refresh-2\"}");
        FakeHandler handler = new FakeHandler(router.Respond);
        CloudAccount account = AccountWithTokens(NewDirectory(), handler);

        string key = await account.BrowserApiKeyAsync();

        Assert.Equal("KEY-FROM-SERVICE", key);
        Assert.Single(handler.Where(RefreshPath));
        List<RecordedRequest> reveals = handler.Where(RevealPath);
        Assert.Equal(2, reveals.Count);
        Assert.Equal("Bearer access-1", reveals[0].Authorization);
        Assert.Equal("Bearer access-2", reveals[1].Authorization);
        Assert.Equal("application/json", reveals[1].ContentType);
        Assert.Equal("desktop", reveals[1].Client);
        Assert.Equal("POST", reveals[1].Method);
    }

    [Fact]
    public async Task BrowserApiKey_RefreshRefusedWith401_DropsTheTokens()
    {
        var router = new Router()
            .On(RevealPath, HttpStatusCode.Unauthorized, "{\"error\":\"令牌已过期\"}")
            .On(RefreshPath, HttpStatusCode.Unauthorized, "{\"error\":\"刷新令牌已失效\"}");
        FakeHandler handler = new FakeHandler(router.Respond);
        string directory = NewDirectory();
        CloudAccount account = AccountWithTokens(directory, handler);
        string path = Path.Combine(directory, "cloud-account-cn.json");

        CloudException failure = await Assert.ThrowsAsync<CloudException>(() => account.BrowserApiKeyAsync());

        Assert.Equal("刷新令牌已失效", failure.Message);
        Assert.Equal(401, failure.Status);
        Assert.False(account.Authenticated);
        Assert.False(ReadAccountFile(directory).ContainsKey("tokens"));
        Assert.True(File.Exists(path));
    }

    [Fact]
    public async Task BrowserApiKey_EmptyKey_Raises()
    {
        var router = new Router().On(RevealPath, HttpStatusCode.OK, "{\"api_key\":\"   \"}");
        FakeHandler handler = new FakeHandler(router.Respond);
        CloudAccount account = AccountWithTokens(NewDirectory(), handler);

        CloudException failure = await Assert.ThrowsAsync<CloudException>(() => account.BrowserApiKeyAsync());

        Assert.Equal("当前账号没有可用的默认 API Key", failure.Message);
        Assert.Null(failure.Status);
    }

    [Fact]
    public async Task Authenticated_WithoutTokens_Raises()
    {
        var router = new Router();
        FakeHandler handler = new FakeHandler(router.Respond);
        var account = new CloudAccount(NewDirectory(), false, Origin, 5_000, new HttpClient(handler));

        CloudException failure = await Assert.ThrowsAsync<CloudException>(() => account.BrowserApiKeyAsync());

        Assert.Equal("请先登录云端账号", failure.Message);
        Assert.Empty(handler.Requests);
    }

    // ----------------------------------------------------------------------- //
    // 指纹采样
    // ----------------------------------------------------------------------- //

    [Fact]
    public async Task FingerprintPreview_BuildsTheExpectedBodyAndMapsTheAnswer()
    {
        var router = new Router().On(PreviewPath, HttpStatusCode.OK,
            "{\"config_schema\":3,\"generator_version\":\"gen-1\",\"catalog_version\":\"cat-1\"," +
            "\"master_seed\":\"seed-1\",\"fingerprint_template_id\":\"tpl-1\"," +
            "\"fingerprint_config\":{\"navigator\":{\"userAgent\":\"UA/1\"}}}");
        FakeHandler handler = new FakeHandler(router.Respond);
        CloudAccount account = AccountWithTokens(NewDirectory(), handler);

        CloudFingerprintPreview preview = await account.FingerprintPreviewAsync(new CloudFingerprintRequest
        {
            Platform = " macos ",
            KernelVersion = " 1.2.3 ",
            Fingerprint = " seed-1 ",
            Timezone = " Asia/Shanghai ",
            Language = "zh-CN, en-US , ",
            FingerprintTemplateId = " tpl-1 ",
        });

        RecordedRequest request = Assert.Single(handler.Where(PreviewPath));
        Assert.Equal("POST", request.Method);
        JsonObject body = JsonNode.Parse(request.Body!)!.AsObject();
        Assert.Equal("macos", body["platform"]!.GetValue<string>());
        Assert.Equal("1.2.3", body["kernel_version"]!.GetValue<string>());
        Assert.Equal("seed-1", body["master_seed"]!.GetValue<string>());
        Assert.Equal("Asia/Shanghai", body["timezone"]!.GetValue<string>());
        Assert.Equal("tpl-1", body["fingerprint_template_id"]!.GetValue<string>());
        JsonArray languages = body["languages"]!.AsArray();
        Assert.Equal(2, languages.Count);
        Assert.Equal("zh-CN", languages[0]!.GetValue<string>());
        Assert.Equal("en-US", languages[1]!.GetValue<string>());

        Assert.Equal(3, preview.ConfigSchema);
        Assert.Equal("gen-1", preview.GeneratorVersion);
        Assert.Equal("cat-1", preview.CatalogVersion);
        Assert.Equal("seed-1", preview.MasterSeed);
        Assert.Equal("tpl-1", preview.FingerprintTemplateId);
        Assert.NotNull(preview.FingerprintConfig);
        Assert.Equal("UA/1",
            preview.FingerprintConfig!["navigator"]!.AsObject()["userAgent"]!.GetValue<string>());
    }

    [Fact]
    public async Task FingerprintPreview_WithoutSeedAndTemplate_SendsNullsAndFallsBack()
    {
        var router = new Router().On(PreviewPath, HttpStatusCode.OK,
            "{\"fingerprint_config\":{\"navigator\":{}}}");
        FakeHandler handler = new FakeHandler(router.Respond);
        CloudAccount account = AccountWithTokens(NewDirectory(), handler);

        CloudFingerprintPreview preview = await account.FingerprintPreviewAsync(new CloudFingerprintRequest
        {
            Platform = "   ",
            Fingerprint = "  ",
            Timezone = "",
            Language = " , ",
        });

        RecordedRequest request = Assert.Single(handler.Where(PreviewPath));
        JsonObject body = JsonNode.Parse(request.Body!)!.AsObject();
        Assert.Equal("windows", body["platform"]!.GetValue<string>());
        Assert.Equal(string.Empty, body["kernel_version"]!.GetValue<string>());
        Assert.True(body.ContainsKey("master_seed"));
        Assert.Null(body["master_seed"]);
        Assert.True(body.ContainsKey("timezone"));
        Assert.Null(body["timezone"]);
        Assert.True(body.ContainsKey("languages"));
        Assert.Null(body["languages"]);
        Assert.False(body.ContainsKey("fingerprint_template_id"));

        Assert.Equal(2, preview.ConfigSchema);
        Assert.Equal(string.Empty, preview.GeneratorVersion);
        Assert.Equal(string.Empty, preview.CatalogVersion);
        // 与 JS 一致：服务端没给种子时退回请求里的原值，而不是修剪过的值。
        Assert.Equal("  ", preview.MasterSeed);
        Assert.Equal(string.Empty, preview.FingerprintTemplateId);
        Assert.NotNull(preview.FingerprintConfig);
    }

    [Fact]
    public async Task FingerprintPreview_MissingFingerprintConfig_Raises()
    {
        var router = new Router().On(PreviewPath, HttpStatusCode.OK,
            "{\"config_schema\":2,\"fingerprint_config\":\"不是对象\"}");
        FakeHandler handler = new FakeHandler(router.Respond);
        CloudAccount account = AccountWithTokens(NewDirectory(), handler);

        CloudException failure = await Assert.ThrowsAsync<CloudException>(
            () => account.FingerprintPreviewAsync(new CloudFingerprintRequest()));

        Assert.Equal("服务端未返回有效的浏览器指纹配置", failure.Message);
    }

    // ----------------------------------------------------------------------- //
    // 不需要会话的接口与传输层
    // ----------------------------------------------------------------------- //

    [Fact]
    public async Task Releases_NeedsNoSession()
    {
        var router = new Router().On(ReleasesPath, HttpStatusCode.OK,
            "{\"releases\":[{\"version\":\"1.0.0.1\"}]}");
        FakeHandler handler = new FakeHandler(router.Respond);
        var account = new CloudAccount(NewDirectory(), false, Origin, 5_000, new HttpClient(handler));

        Assert.False(account.Authenticated);
        JsonObject? releases = await account.ReleasesAsync();

        Assert.NotNull(releases);
        Assert.Single(releases!["releases"]!.AsArray());
        RecordedRequest request = Assert.Single(handler.Requests);
        Assert.Equal("GET", request.Method);
        Assert.Equal(ReleasesPath, request.Path);
        Assert.Null(request.Authorization);
        Assert.Equal("desktop", request.Client);
    }

    [Fact]
    public async Task TransportFailure_RaisesTheNetworkMessage()
    {
        var handler = new FakeHandler(_ => throw new HttpRequestException("connection refused"));
        CloudAccount account = AccountWithTokens(NewDirectory(), handler);

        CloudException failure = await Assert.ThrowsAsync<CloudException>(() => account.BrowserApiKeyAsync());

        Assert.Equal("无法连接云端服务，请检查网络后重试", failure.Message);
        Assert.Null(failure.Status);
    }

    [Fact]
    public async Task UnparsableAnswer_Raises()
    {
        var router = new Router().On(ReleasesPath, _ => new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = new StringContent("<html>不是 JSON</html>", Encoding.UTF8, "text/html"),
        });
        FakeHandler handler = new FakeHandler(router.Respond);
        var account = new CloudAccount(NewDirectory(), false, Origin, 5_000, new HttpClient(handler));

        CloudException failure = await Assert.ThrowsAsync<CloudException>(() => account.ReleasesAsync());

        Assert.Equal("云端返回了无法解析的响应", failure.Message);
    }

    // ----------------------------------------------------------------------- //
    // 管理器的账号文件
    // ----------------------------------------------------------------------- //

    [WindowsFact]
    public void ManagerAccount_ReadsTheDpapiSecretOfTheManager()
    {
        string root = NewDirectory();
        byte[] plain = Encoding.UTF8.GetBytes(
            "{\"access_token\":\"manager-access\",\"refresh_token\":\"manager-refresh\"}");
#pragma warning disable CA1416
        string secret = Convert.ToBase64String(
            ProtectedData.Protect(plain, null, DataProtectionScope.CurrentUser));
#pragma warning restore CA1416
        WriteManagerFile(root, "{\"installation_id\":\"abc\",\"needs_device_registration\":false," +
            "\"secret\":\"" + secret + "\"}");

        CloudAccount? account = ManagerAccount.TryLoad(root);

        Assert.NotNull(account);
        Assert.True(account!.Authenticated);
    }

    [PosixFact]
    public void ManagerAccount_ReadsTheAesGcmSecretOfTheManager()
    {
        string root = NewDirectory();
        byte[] key = new byte[32];
        RandomNumberGenerator.Fill(key);
        File.WriteAllBytes(Path.Combine(root, "secret.key"), key);
        string secret = EncryptPortable(key,
            "{\"access_token\":\"manager-access\",\"refresh_token\":\"manager-refresh\"}");
        WriteManagerFile(root, "{\"installation_id\":\"abc\",\"needs_device_registration\":false," +
            "\"secret\":\"" + secret + "\"}");

        CloudAccount? account = ManagerAccount.TryLoad(root);

        Assert.NotNull(account);
        Assert.True(account!.Authenticated);
    }

    [Fact]
    public void ManagerAccount_UsesAPlainTokensObjectAsItIs()
    {
        string root = NewDirectory();
        WriteManagerFile(root, "{\"installation_id\":\"abc\"," +
            "\"tokens\":{\"access_token\":\"manager-access\",\"refresh_token\":\"manager-refresh\"}," +
            "\"secret\":\"这不是一个能解开的密文\"}");

        CloudAccount? account = ManagerAccount.TryLoad(root);

        Assert.NotNull(account);
        Assert.True(account!.Authenticated);
    }

    [Fact]
    public void ManagerAccount_NeverWritesTheFileOfTheManager()
    {
        string root = NewDirectory();
        Directory.CreateDirectory(Path.Combine(root, "international"));
        string path = Path.Combine(root, CloudAccount.AccountFile(true));
        File.WriteAllText(path,
            "{\"installation_id\":\"abc\",\"needs_device_registration\":false," +
            "\"tokens\":{\"access_token\":\"manager-access\",\"refresh_token\":\"manager-refresh\"}}",
            new UTF8Encoding(false));
        byte[] before = File.ReadAllBytes(path);
        string[] filesBefore = Directory.GetFiles(root);

        CloudAccount? account = ManagerAccount.TryLoad(root);
        Assert.NotNull(account);
        Assert.True(account!.Authenticated);

        // 任何会写盘的调用都不能碰管理器的文件。
        account.Save(new JsonObject
        {
            ["installation_id"] = "changed",
            ["needs_device_registration"] = true,
        });
        account.PersistTokens();
        Assert.Equal("abc", account.Load()["installation_id"]!.GetValue<string>());

        Assert.Equal(before, File.ReadAllBytes(path));
        Assert.Equal(filesBefore, Directory.GetFiles(root));
    }

    [Fact]
    public void ManagerAccount_MissingFile_ReturnsNull()
    {
        Assert.Null(ManagerAccount.TryLoad(NewDirectory()));
    }

    [Fact]
    public void ManagerAccount_UnreadableSecret_ReturnsNull()
    {
        string root = NewDirectory();
        WriteManagerFile(root, "{\"installation_id\":\"abc\",\"secret\":\"这不是密文\"}");

        Assert.Null(ManagerAccount.TryLoad(root));
    }

    [Fact]
    public void ManagerAccount_WithoutUsableTokens_ReturnsNull()
    {
        string root = NewDirectory();
        WriteManagerFile(root, "{\"installation_id\":\"abc\",\"tokens\":{\"refresh_token\":\"only-refresh\"}}");

        Assert.Null(ManagerAccount.TryLoad(root));
    }

    // ----------------------------------------------------------------------- //
    // 帮手
    // ----------------------------------------------------------------------- //

    [Theory]
    [InlineData("China Standard Time", "zh-CN", true)]
    [InlineData("Asia/Shanghai", "zh_Hans_CN", true)]
    [InlineData("Asia/Shanghai", "en-US", false)]
    [InlineData("Asia/Shanghai", "zh-Hant", false)]
    [InlineData("Asia/Singapore", "zh-CN", false)]
    [InlineData("Asia/Taipei", "zh-CN", false)]
    [InlineData("Etc/GMT-8", "zh-CN", false)]
    public void BothSystemSettingsAreRequired(string zone, string language, bool eligible)
        => Assert.Equal(eligible, CloudAccount.RegionEligible(zone, language));

    [Fact]
    public async Task LegacyChinaAccountReadsOldFileButWritesCn()
    {
        string root = NewDirectory();
        File.WriteAllText(Path.Combine(root, "cloud-account-online.json"), "{\"installation_id\":\"old\"}");
        var account = new CloudAccount(root, origin: Origin);
        Assert.Equal("cn", (await account.InfoAsync())["mode"]?.ToString());
        Assert.Equal("old", account.Load()["installation_id"]?.ToString());
        account.Save(new JsonObject { ["installation_id"] = "new" });
        Assert.True(File.Exists(Path.Combine(root, "cloud-account-cn.json")));
        Assert.Equal("new", account.Load()["installation_id"]?.ToString());
    }

    [Fact]
    public void GlobalRegionUsesSeparateManagerFile()
    {
        string root = NewDirectory();
        Assert.True(CloudAccount.GlobalRegion(root));
        File.WriteAllText(Path.Combine(root, "cloud-mode.json"), "{\"mode\":\"global\"}");
        Assert.True(CloudAccount.GlobalRegion(root));
        Assert.Equal(Path.Combine("international", "cloud-account-global.json"), CloudAccount.AccountFile(true));
        Assert.Equal("cloud-account-cn.json", CloudAccount.AccountFile(false));
    }

    private string NewDirectory()
    {
        string directory = Path.Combine(Path.GetTempPath(), "r0browser-tests-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(directory);
        _directories.Add(directory);
        return directory;
    }

    private static void WriteManagerFile(string root, string json)
    {
        Directory.CreateDirectory(Path.Combine(root, "international"));
        File.WriteAllText(Path.Combine(root, CloudAccount.AccountFile(true)), json, new UTF8Encoding(false));
    }

    private static JsonObject ReadAccountFile(string directory)
    {
        return JsonNode.Parse(File.ReadAllText(Path.Combine(directory, "cloud-account-cn.json")))!
            .AsObject();
    }

    private CloudAccount AccountWithTokens(string directory, FakeHandler handler)
    {
        File.WriteAllText(Path.Combine(directory, "cloud-account-cn.json"),
            "{\"installation_id\":\"11111111-2222-3333-4444-555555555555\"," +
            "\"needs_device_registration\":false," +
            "\"tokens\":{\"access_token\":\"access-1\",\"refresh_token\":\"refresh-1\"}}",
            new UTF8Encoding(false));
        return new CloudAccount(directory, true, Origin, 5_000, new HttpClient(handler));
    }

    private static string EncryptPortable(byte[] key, string plain)
    {
        var nonce = new byte[12];
        RandomNumberGenerator.Fill(nonce);
        byte[] data = Encoding.UTF8.GetBytes(plain);
        var cipher = new byte[data.Length];
        var tag = new byte[16];
#if NET8_0_OR_GREATER
        using (var gcm = new AesGcm(key, 16))
        {
            gcm.Encrypt(nonce, data, cipher, tag, null);
        }
#else
        using (var gcm = new AesGcm(key))
        {
            gcm.Encrypt(nonce, data, cipher, tag, null);
        }
#endif
        var blob = new byte[nonce.Length + cipher.Length + tag.Length];
        Buffer.BlockCopy(nonce, 0, blob, 0, nonce.Length);
        Buffer.BlockCopy(cipher, 0, blob, nonce.Length, cipher.Length);
        Buffer.BlockCopy(tag, 0, blob, nonce.Length + cipher.Length, tag.Length);
        return Convert.ToBase64String(blob);
    }

    private static HttpResponseMessage Json(HttpStatusCode status, string body)
    {
        return new HttpResponseMessage(status)
        {
            Content = new StringContent(body, Encoding.UTF8, "application/json"),
        };
    }

    /// <summary>只在 Windows 上跑的测试：其它平台上被跳过，并说明原因。</summary>
    private sealed class WindowsFactAttribute : FactAttribute
    {
        public WindowsFactAttribute()
        {
            if (!Paths.IsWindows) Skip = "当前不是 Windows：DPAPI 分支只能在 Windows 上验证。";
        }
    }

    /// <summary>只在 POSIX 上跑的测试：Windows 上被跳过，并说明原因。</summary>
    private sealed class PosixFactAttribute : FactAttribute
    {
        public PosixFactAttribute()
        {
            if (Paths.IsWindows) Skip = "当前是 Windows：AES-256-GCM 分支只能在 POSIX 上验证。";
        }
    }

    private sealed class RecordedRequest
    {
        public string Method { get; set; } = string.Empty;

        public string Path { get; set; } = string.Empty;

        public string? Body { get; set; }

        public string? Authorization { get; set; }

        public string? ContentType { get; set; }

        public string? Client { get; set; }
    }

    private sealed class Router
    {
        private readonly Dictionary<string, Func<RecordedRequest, HttpResponseMessage>> _routes =
            new Dictionary<string, Func<RecordedRequest, HttpResponseMessage>>();

        public Router On(string path, HttpStatusCode status, string body)
        {
            return On(path, _ => Json(status, body));
        }

        public Router On(string path, Func<RecordedRequest, HttpResponseMessage> respond)
        {
            _routes[path] = respond;
            return this;
        }

        public HttpResponseMessage Respond(RecordedRequest request)
        {
            Func<RecordedRequest, HttpResponseMessage>? respond;
            if (_routes.TryGetValue(request.Path, out respond)) return respond(request);
            return Json(HttpStatusCode.NotFound, "{\"error\":\"测试里没有这个接口\"}");
        }
    }

    private sealed class FakeHandler : HttpMessageHandler
    {
        private readonly Func<RecordedRequest, HttpResponseMessage> _respond;
        private readonly List<RecordedRequest> _requests = new List<RecordedRequest>();

        public FakeHandler(Func<RecordedRequest, HttpResponseMessage> respond)
        {
            _respond = respond;
        }

        public List<RecordedRequest> Requests => _requests;

        public List<RecordedRequest> Where(string path)
        {
            return _requests.FindAll((item) => item.Path == path);
        }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,
                                                                     CancellationToken cancellationToken)
        {
            string? body = request.Content == null
                ? null
                : await request.Content.ReadAsStringAsync(cancellationToken).ConfigureAwait(false);
            var record = new RecordedRequest
            {
                Method = request.Method.Method,
                Path = request.RequestUri == null ? string.Empty : request.RequestUri.AbsolutePath,
                Body = body,
                Authorization = FirstHeader(request.Headers, "Authorization"),
                Client = FirstHeader(request.Headers, "X-R0-Client"),
                ContentType = request.Content == null
                    ? null
                    : FirstHeader(request.Content.Headers, "Content-Type"),
            };
            _requests.Add(record);
            return _respond(record);
        }

        private static string? FirstHeader(HttpHeaders headers, string name)
        {
            IEnumerable<string>? values;
            if (!headers.TryGetValues(name, out values) || values == null) return null;
            return values.FirstOrDefault();
        }
    }
}
