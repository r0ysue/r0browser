using System;
using System.Collections.Generic;
using System.IO;
using System.Globalization;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;

namespace R0Browser;

/// <summary>
/// 不依赖桌面客户端的 R0 云端账号。
///
/// 这里说的是桌面客户端用的同一批接口，所以一台从没跑过管理器的机器（服务器、容器）
/// 也能登录、取得默认 API Key、采样一个指纹。令牌默认只留在内存里；只有
/// <c>persistTokens</c> 为真时它们才会被写进这个账号自己的文件，管理器的文件永远
/// 不会被这个账号写。
/// </summary>
public sealed class CloudAccount : ICloudAccount
{
    /// <summary>本机服务。</summary>
    private const string LocalOrigin = "http://127.0.0.1:8088";

    /// <summary>线上服务。</summary>
    private const string ChinaOrigin = "https://api.r0browser.com";

    internal const string GlobalOrigin = "https://api.r0browser.dev";

    [DllImport("kernel32.dll")]
    private static extern ushort GetUserDefaultUILanguage();

    internal static bool RegionEligible(string zone, string language)
    {
        if (zone is not ("China Standard Time" or "Asia/Shanghai" or "PRC" or "Asia/Chongqing"
            or "Asia/Chungking" or "Asia/Harbin" or "Asia/Urumqi" or "Asia/Kashgar")) return false;
        string tag = language.Split('.')[0].Replace('_', '-').ToLowerInvariant();
        return tag is "zh-cn" or "zh-sg" or "zh-hans" || tag.StartsWith("zh-hans-", StringComparison.Ordinal);
    }

    private static bool SystemEligible()
    {
        try
        {
            if (OperatingSystem.IsWindows())
                return RegionEligible(TimeZoneInfo.Local.Id, CultureInfo.GetCultureInfo(GetUserDefaultUILanguage()).Name);
            string target = File.ResolveLinkTarget("/etc/localtime", true)?.FullName ?? "";
            string zone = target.Contains("/zoneinfo/") ? target.Split("/zoneinfo/")[^1]
                : File.ReadAllText("/etc/timezone").Trim();
            string language = CultureInfo.CurrentUICulture.Name;
            if (OperatingSystem.IsLinux())
            {
                foreach (string name in new[] { "LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG" })
                {
                    string? value = Environment.GetEnvironmentVariable(name);
                    if (string.IsNullOrWhiteSpace(value)) continue;
                    language = value.Split(':')[0];
                    break;
                }
            }
            return RegionEligible(zone, language);
        }
        catch (Exception) { return false; }
    }

    private static void RequireChinaRegion()
    {
        if (!SystemEligible()) throw new CloudException(
            "R0_REGION=cn requires a mainland China time zone and Simplified Chinese system language.");
    }

    internal static bool GlobalRegion(string? root = null)
    {
        string? region = Environment.GetEnvironmentVariable("R0_REGION")?.Trim().ToLowerInvariant();
        if (region == "global") return true;
        if (region == "cn") { RequireChinaRegion(); return false; }
        if (!string.IsNullOrEmpty(region)) throw new CloudException("R0_REGION must be cn or global");
        string file = Path.Combine(root ?? Paths.DataRoot(), "cloud-mode.json");
        try
        {
            return !File.Exists(file) || JsonNode.Parse(File.ReadAllText(file)) is not JsonObject settings
                || settings["mode"]?.ToString() is not ("cn" or "online") || !SystemEligible();
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or System.Text.Json.JsonException)
        {
            return true;
        }
    }

    internal static string ServiceOrigin(string? origin)
    {
        bool global = GlobalRegion();
        if (Uri.TryCreate(origin, UriKind.Absolute, out var uri)
            && uri.Host.TrimEnd('.') is "api.r0browser.com" or "api-global.r0browser.com") RequireChinaRegion();
        return string.IsNullOrWhiteSpace(origin) ? (global ? GlobalOrigin : ChinaOrigin) : origin!;
    }

    internal static string AccountFile(bool global) =>
        global ? Path.Combine("international", "cloud-account-global.json") : "cloud-account-cn.json";

    internal static string AccountForRead(string path) =>
        Path.GetFileName(path) == AccountFile(false) && !File.Exists(path)
            ? Path.Combine(Path.GetDirectoryName(path) ?? "", "cloud-account-online.json")
            : path;

    private const string TransportMessage = "无法连接云端服务，请检查网络后重试";
    private const string UnparsableMessage = "云端返回了无法解析的响应";
    private const string GenericFailureMessage = "云端请求失败";
    private const string NotSignedInMessage = "请先登录云端账号";
    private const string NoFingerprintMessage = "服务端未返回有效的浏览器指纹配置";

    private readonly string _dataDir;
    private readonly string _path;
    private readonly bool _persistTokens;
    private readonly string _origin;
    private readonly int _timeoutMs;
    private readonly HttpClient _http;
    private readonly bool _required;
    private static readonly HttpClient SdkHttp = new(new HttpClientHandler { AllowAutoRedirect = false });
    private string? _sdkKey;

    internal static CloudAccount ForApiKey(string key, string? directory = null, HttpClient? http = null) =>
        new CloudAccount(directory ?? Paths.DataRoot(), http: http ?? SdkHttp) { _sdkKey = key };

    // Publish only the installation UUID, shared with Python and Node.js.
    private string SdkInstallationId()
    {
        string file = Path.Combine(_dataDir, "sdk-installation.id");
        if (!File.Exists(file))
        {
            Directory.CreateDirectory(_dataDir);
            string id = Guid.NewGuid().ToString();
            string temp = Path.Combine(_dataDir, $"sdk-installation.{id}.tmp");
            File.WriteAllText(temp, id);
            try { File.Move(temp, file); }
            catch (IOException) when (File.Exists(file)) { }
            finally { File.Delete(temp); }
        }
        if (!Guid.TryParseExact(File.ReadAllText(file).Trim(), "D", out Guid installation))
            throw new CloudException("无效的 SDK 设备标识");
        return installation.ToString();
    }

    private async Task<string> ExchangeKeyAsync(string key, CancellationToken cancellationToken)
    {
        var body = RegisterBody(new JsonObject { ["installation_id"] = SdkInstallationId() });
        body["api_key"] = key;
        JsonObject grant = await ObjectAsync("auth/cli/key-exchange", body, null, cancellationToken)
            .ConfigureAwait(false);
        if (AsString(grant["scope"]) != "browser" || TokenValue(grant, "access_token") is not string token)
            throw new CloudException("云端未返回有效的浏览器授权");
        JsonObject seats = await ObjectAsync("me/entitlement", null, token, cancellationToken).ConfigureAwait(false);
        int? limit = AsInt(seats["total_instances"]);
        if (limit > 0 && AsInt(seats["active_connections"]) >= limit)
            throw new CloudException("CONNECTION_LIMIT_REACHED");
        return token;
    }

    /// <summary>只读账号永远不写自己的文件：它读的是桌面管理器的文件。</summary>
    private bool _readOnly;

    /// <summary>令牌只在内存里，除非 <see cref="Save"/> 或 <see cref="PersistTokens"/> 写盘。</summary>
    private JsonObject? _tokens;

    /// <summary>
    /// 打开一个云端账号。
    /// </summary>
    /// <param name="dataDir">这个账号放自己文件的目录。</param>
    /// <param name="persistTokens">是否把令牌也写进那个文件。</param>
    /// <param name="origin">覆盖服务地址（测试用）。</param>
    /// <param name="timeoutMs">一次请求最多用多久。</param>
    /// <param name="http">要用的 <see cref="HttpClient"/>，留空则自建一个。</param>
    public CloudAccount(string dataDir, bool persistTokens = false, string? origin = null,
                        int timeoutMs = 10_000, HttpClient? http = null)
    {
        if (string.IsNullOrWhiteSpace(dataDir)) throw new CloudException("云端账号需要一个数据目录");
        _origin = ServiceOrigin(origin);
        _dataDir = _origin == GlobalOrigin ? Path.Combine(dataDir, "international") : dataDir;
        _path = Path.Combine(dataDir, AccountFile(_origin == GlobalOrigin));
        _persistTokens = persistTokens;
        _readOnly = false;
        _timeoutMs = timeoutMs > 0 ? timeoutMs : 10_000;
        _http = http ?? new HttpClient();
        _required = ReadRequired();
        _tokens = null;
        JsonObject stored = ReadFile();
        if (persistTokens && stored["tokens"] is JsonObject saved) _tokens = CloneObject(saved);
    }

    /// <summary>
    /// 只读账号：令牌来自桌面管理器的文件，这个账号永远不会写回那个文件，
    /// 连刷新出来的令牌也只留在内存里。只由 <see cref="ManagerAccount"/> 使用。
    /// </summary>
    internal CloudAccount(string dataDir, JsonObject tokens, bool global)
        : this(dataDir, false, global ? GlobalOrigin : ChinaOrigin, 10_000, null)
    {
        _readOnly = true;
        _tokens = tokens;
    }

    /// <summary>这个账号是否持有会话。</summary>
    public bool Authenticated => _tokens != null;

    /// <summary>云端是否必须：环境变量 <c>R0_CLOUD_REQUIRED</c> 不是 <c>false</c> 时为真。</summary>
    public bool Required => _required;

    /// <summary>这个账号说话的服务地址。</summary>
    public string Origin => _origin;

    /// <summary>只读账号永远不写文件。</summary>
    internal bool IsReadOnly => _readOnly;

    /// <summary>返回本机的账号文件内容；读不到时返回只有安装标识的对象。</summary>
    public JsonObject Load() => ReadFile();

    /// <summary>
    /// 写回账号文件。令牌与 <c>secret</c> 永远不落盘，除非 <c>persistTokens</c> 为真，
    /// 这时写的是这个账号自己文件里的令牌。只读账号什么都不做。
    /// </summary>
    public void Save(JsonObject data)
    {
        // 只读账号读的是桌面管理器的文件：那个文件不是这个账号的，绝不能写。
        if (_readOnly) return;
        Write(data, _persistTokens);
    }

    /// <summary>
    /// 把内存里的令牌写进这个账号自己的文件。只读账号什么都不做。
    /// </summary>
    public void PersistTokens()
    {
        // 管理器的文件不能被写，即使调用方要求保存令牌。
        if (_readOnly) return;
        Write(ReadFile(), true);
    }

    /// <summary>用邮箱和密码登录，并注册这台机器。</summary>
    public async Task<JsonObject> LoginAsync(string email, string password,
                                             CancellationToken cancellationToken = default)
    {
        JsonObject data = ReadFile();
        // 即使注册被拒绝，安装标识也要先落盘。
        Save(data);
        JsonObject tokens = await ObjectAsync(
            "auth/login",
            new JsonObject { ["email"] = email ?? string.Empty, ["password"] = password ?? string.Empty },
            null,
            cancellationToken).ConfigureAwait(false);

        JsonObject device;
        try
        {
            string? access = TokenValue(tokens, "access_token");
            JsonNode? account = await SendAsync("me", null, access, cancellationToken).ConfigureAwait(false);
            bool active = account is JsonObject accountObject
                && accountObject["entitlement"] is JsonObject entitlement
                && IsTruthy(entitlement["active"]);
            if (!active)
            {
                _tokens = tokens;
                data["needs_device_registration"] = true;
                Save(data);
                return await InfoAsync(cancellationToken).ConfigureAwait(false);
            }
            device = await ObjectAsync(
                "client/register",
                RegisterBody(data),
                access,
                cancellationToken).ConfigureAwait(false);
        }
        catch (Exception)
        {
            try
            {
                await SendAsync("auth/logout", RefreshBody(tokens), TokenValue(tokens, "access_token"),
                    cancellationToken).ConfigureAwait(false);
            }
            catch
            {
                // 会话反正都要丢掉。
            }
            throw;
        }

        data["needs_device_registration"] = false;
        _tokens = device;
        Save(data);
        return await InfoAsync(cancellationToken).ConfigureAwait(false);
    }

    /// <summary>账号还在等设备时注册这台机器。</summary>
    public async Task EnsureDeviceAsync(CancellationToken cancellationToken = default)
    {
        JsonObject data = ReadFile();
        if (!IsTruthy(data["needs_device_registration"])) return;
        JsonObject device = RequireObject(
            await AuthenticatedAsync("client/register", RegisterBody(data), cancellationToken)
                .ConfigureAwait(false));
        JsonObject fresh = ReadFile();
        fresh["needs_device_registration"] = false;
        _tokens = device;
        Save(fresh);
    }

    /// <summary>账号状态：是否已登录、是否必须云端、服务地址，以及已登录时的用户信息。</summary>
    public async Task<JsonObject> InfoAsync(CancellationToken cancellationToken = default)
    {
        bool signedIn = _tokens != null;
        var result = new JsonObject
        {
            ["signed_in"] = signedIn,
            ["required"] = _required,
            ["mode"] = _origin == GlobalOrigin ? "global" : "cn",
            ["origin"] = _origin,
            ["switchable"] = false,
        };
        if (signedIn)
        {
            try
            {
                JsonNode? user = await AuthenticatedAsync("me", null, cancellationToken).ConfigureAwait(false);
                if (user != null) result["user"] = user;
            }
            catch (CloudException exception)
            {
                result["error"] = exception.Message;
                result["signed_in"] = _tokens != null;
            }
        }
        return result;
    }

    /// <summary>账号的默认 API Key：内核加载模块要用的就是它。</summary>
    public async Task<string> BrowserApiKeyAsync(CancellationToken cancellationToken = default)
    {
        if (!_required) throw new CloudException("离线开发模式启动浏览器需设置 R0_API_KEY");
        await EnsureDeviceAsync(cancellationToken).ConfigureAwait(false);
        JsonObject result = RequireObject(
            await AuthenticatedAsync("me/api-keys/default/reveal", new JsonObject(), cancellationToken)
                .ConfigureAwait(false));
        string value = (AsString(result["api_key"]) ?? string.Empty).Trim();
        if (value.Length == 0) throw new CloudException("当前账号没有可用的默认 API Key");
        return value;
    }

    /// <summary>服务是否还允许这个账号启动浏览器。</summary>
    public async Task CheckLaunchAsync(CancellationToken cancellationToken = default)
    {
        if (!_required) return;
        await EnsureDeviceAsync(cancellationToken).ConfigureAwait(false);
        await AuthenticatedAsync("client/launch-check", new JsonObject(), cancellationToken)
            .ConfigureAwait(false);
    }

    /// <summary>
    /// 采样一个指纹，不占用任何东西。
    ///
    /// 请求里没有环境，所以什么都不预留，账号的额度也不动。返回的正是同一个种子下
    /// 一次预留会给出的指纹。
    /// </summary>
    public async Task<CloudFingerprintPreview> FingerprintPreviewAsync(CloudFingerprintRequest request,
                                                                       CancellationToken cancellationToken = default)
    {
        if (!_required)
        {
            throw new CloudException("离线开发模式不支持云端指纹采样，请传入 fingerprint=<指纹配置>");
        }
        string? access = null;
        if (_sdkKey != null) access = await ExchangeKeyAsync(_sdkKey, cancellationToken).ConfigureAwait(false);
        else await EnsureDeviceAsync(cancellationToken).ConfigureAwait(false);

        JsonArray languages = SplitLanguages(request.Language);
        var body = new JsonObject
        {
            ["platform"] = TrimmedOr(request.Platform, "windows"),
            ["kernel_version"] = Trimmed(request.KernelVersion),
            ["master_seed"] = NullWhenEmpty(Trimmed(request.Fingerprint)),
            ["timezone"] = NullWhenEmpty(Trimmed(request.Timezone)),
            ["languages"] = languages.Count > 0 ? (JsonNode)languages : null,
        };
        string template = Trimmed(request.FingerprintTemplateId);
        if (template.Length > 0) body["fingerprint_template_id"] = template;

        const string endpoint = "client/fingerprints/generate-v3";
        JsonObject result = access != null
            ? await ObjectAsync(endpoint, body, access, cancellationToken).ConfigureAwait(false)
            : RequireObject(await AuthenticatedAsync(endpoint, body, cancellationToken).ConfigureAwait(false));
        if (result["fingerprint_config"] is not JsonObject config) throw new CloudException(NoFingerprintMessage);

        int? schema = AsInt(result["config_schema"]);
        return new CloudFingerprintPreview
        {
            ConfigSchema = schema.HasValue && schema.Value != 0 ? schema.Value : 2,
            GeneratorVersion = AsString(result["generator_version"]) ?? string.Empty,
            CatalogVersion = AsString(result["catalog_version"]) ?? string.Empty,
            MasterSeed = NonEmpty(AsString(result["master_seed"])) ?? (request.Fingerprint ?? string.Empty),
            FingerprintTemplateId = NonEmpty(AsString(result["fingerprint_template_id"]))
                ?? (request.FingerprintTemplateId ?? string.Empty),
            FingerprintConfig = CloneObject(config),
        };
    }

    /// <summary>服务端的指纹模板列表。</summary>
    public async Task<JsonObject?> FingerprintTemplatesAsync(CancellationToken cancellationToken = default)
    {
        await EnsureDeviceAsync(cancellationToken).ConfigureAwait(false);
        JsonNode? result = await AuthenticatedAsync("client/fingerprint-templates", null, cancellationToken)
            .ConfigureAwait(false);
        return result as JsonObject;
    }

    /// <summary>发布目录。这个接口不需要会话。</summary>
    public async Task<JsonObject?> ReleasesAsync(CancellationToken cancellationToken = default)
    {
        JsonNode? result = await SendAsync("public/releases", null, null, cancellationToken)
            .ConfigureAwait(false);
        return result as JsonObject;
    }

    // ----------------------------------------------------------------------- //
    // 账号文件
    // ----------------------------------------------------------------------- //

    private JsonObject ReadFile()
    {
        JsonObject? data = null;
        try
        {
            data = JsonNode.Parse(File.ReadAllText(AccountForRead(_path))) as JsonObject;
        }
        catch
        {
            data = null;
        }
        data ??= new JsonObject();
        if (!IsTruthy(data["installation_id"])) data["installation_id"] = Guid.NewGuid().ToString();
        return data;
    }

    private void Write(JsonObject data, bool withTokens)
    {
        var disk = new JsonObject();
        foreach (KeyValuePair<string, JsonNode?> pair in data)
        {
            if (pair.Key == "tokens" || pair.Key == "secret") continue;
            disk[pair.Key] = Clone(pair.Value);
        }
        if (withTokens && _tokens != null) disk["tokens"] = Clone(_tokens);

        Directory.CreateDirectory(_dataDir);
        string temp = _path + ".tmp";
        File.WriteAllText(temp, disk.ToJsonString(), new UTF8Encoding(false));
        PosixPermissions.TrySetOwnerOnly(temp);
        File.Move(temp, _path, true);
    }

    // ----------------------------------------------------------------------- //
    // 请求
    // ----------------------------------------------------------------------- //

    /// <summary>带访问令牌调用一个接口，遇到 401 刷新一次后再试一遍。</summary>
    private async Task<JsonNode?> AuthenticatedAsync(string apiPath, JsonObject? body,
                                                      CancellationToken cancellationToken)
    {
        JsonObject? tokens = _tokens;
        if (tokens == null) throw new CloudException(NotSignedInMessage);
        string? access = TokenValue(tokens, "access_token");
        try
        {
            return await SendAsync(apiPath, body, access, cancellationToken).ConfigureAwait(false);
        }
        catch (CloudException exception)
        {
            if (exception.Status != 401) throw;
        }

        JsonObject fresh;
        try
        {
            fresh = await ObjectAsync("auth/refresh", RefreshBody(tokens), null, cancellationToken)
                .ConfigureAwait(false);
        }
        catch (CloudException exception)
        {
            if (exception.Status == 401)
            {
                _tokens = null;
                JsonObject data = ReadFile();
                data.Remove("tokens");
                Save(data);
            }
            throw;
        }

        _tokens = fresh;
        Save(ReadFile());
        return await SendAsync(apiPath, body, TokenValue(fresh, "access_token"), cancellationToken)
            .ConfigureAwait(false);
    }

    private async Task<JsonObject> ObjectAsync(string apiPath, JsonObject? body, string? token,
                                               CancellationToken cancellationToken)
    {
        return RequireObject(await SendAsync(apiPath, body, token, cancellationToken).ConfigureAwait(false));
    }

    private async Task<JsonNode?> SendAsync(string apiPath, JsonObject? body, string? token,
                                            CancellationToken cancellationToken)
    {
        bool sendsBody = body != null;
        using var request = new HttpRequestMessage(
            sendsBody ? HttpMethod.Post : HttpMethod.Get,
            _origin + "/api/v1/" + apiPath);

        HttpContent content;
        if (sendsBody)
        {
            content = new StringContent(body!.ToJsonString(), Encoding.UTF8);
        }
        else
        {
            // 没有请求体的请求也带着 Content-Type，与桌面客户端发出的请求一致。
            content = new ByteArrayContent(Array.Empty<byte>());
        }
        content.Headers.ContentType = new MediaTypeHeaderValue("application/json");
        request.Content = content;
        request.Headers.TryAddWithoutValidation("X-R0-Client", "desktop");
        if (!string.IsNullOrEmpty(token))
        {
            request.Headers.TryAddWithoutValidation("Authorization", "Bearer " + token);
        }

        using var timeout = new CancellationTokenSource(_timeoutMs);
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken, timeout.Token);

        HttpResponseMessage response;
        try
        {
            response = await _http.SendAsync(request, linked.Token).ConfigureAwait(false);
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        {
            throw new CloudException(TransportMessage);
        }
        catch (HttpRequestException)
        {
            throw new CloudException(TransportMessage);
        }
        catch (IOException)
        {
            throw new CloudException(TransportMessage);
        }

        using (response)
        {
            string text;
            try
            {
                text = await response.Content.ReadAsStringAsync(linked.Token).ConfigureAwait(false);
            }
            catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
            {
                throw new CloudException(TransportMessage);
            }
            catch (HttpRequestException)
            {
                throw new CloudException(TransportMessage);
            }
            catch (IOException)
            {
                throw new CloudException(TransportMessage);
            }

            if (!response.IsSuccessStatusCode) throw BuildFailure(text, (int)response.StatusCode);
            try
            {
                return JsonNode.Parse(text);
            }
            catch (JsonException)
            {
                throw new CloudException(UnparsableMessage);
            }
        }
    }

    private static CloudException BuildFailure(string text, int status)
    {
        string message = GenericFailureMessage;
        try
        {
            if (JsonNode.Parse(text) is JsonObject payload
                && payload.TryGetPropertyValue("error", out JsonNode? error)
                && error != null)
            {
                string value = AsString(error) ?? error.ToJsonString();
                if (!string.IsNullOrEmpty(value)) message = value;
            }
        }
        catch
        {
            // 没有请求体的失败保留通用消息。
        }
        return new CloudException(message, status);
    }

    // ----------------------------------------------------------------------- //
    // 取值
    // ----------------------------------------------------------------------- //

    private JsonObject RegisterBody(JsonObject data)
    {
        return new JsonObject
        {
            ["installation_id"] = AsString(data["installation_id"]) ?? string.Empty,
            ["name"] = DeviceName(),
            ["platform"] = Paths.KernelPlatformId(),
        };
    }

    private static JsonObject RefreshBody(JsonObject tokens)
    {
        var body = new JsonObject();
        string? refresh = TokenValue(tokens, "refresh_token");
        if (refresh != null) body["refresh_token"] = refresh;
        return body;
    }

    private static string DeviceName()
    {
        string node = Environment.MachineName ?? string.Empty;
        if (node.Length > 100) node = node.Substring(0, 100);
        if (node.Length > 0) return node;
        if (Paths.IsWindows) return "Windows PC";
        if (Paths.IsMacOS) return "Mac";
        if (Paths.IsLinux) return "Linux PC";
        return "Unknown Device";
    }

    private static bool ReadRequired()
    {
        string? value = Environment.GetEnvironmentVariable(EnvNames.CloudRequired);
        if (string.IsNullOrEmpty(value)) return true;
        return !string.Equals(value.ToLowerInvariant(), "false", StringComparison.Ordinal);
    }

    private static JsonArray SplitLanguages(string? value)
    {
        var languages = new JsonArray();
        foreach (string item in (value ?? string.Empty).Split(','))
        {
            string trimmed = item.Trim();
            if (trimmed.Length == 0) continue;
            JsonNode? language = trimmed;
            languages.Add(language);
        }
        return languages;
    }

    private static string Trimmed(string? value) => (value ?? string.Empty).Trim();

    private static string TrimmedOr(string? value, string fallback)
    {
        string trimmed = Trimmed(value);
        return trimmed.Length > 0 ? trimmed : fallback;
    }

    private static JsonNode? NullWhenEmpty(string value)
    {
        if (value.Length == 0) return null;
        JsonNode? node = value;
        return node;
    }

    private static string? NonEmpty(string? value) => string.IsNullOrEmpty(value) ? null : value;

    private static JsonObject RequireObject(JsonNode? node)
    {
        if (node is JsonObject result) return result;
        throw new CloudException(UnparsableMessage);
    }

    private static string? TokenValue(JsonObject tokens, string name)
    {
        string? value = AsString(tokens[name]);
        return string.IsNullOrEmpty(value) ? null : value;
    }

    private static string? AsString(JsonNode? node)
    {
        if (node is JsonValue value && value.TryGetValue<string>(out string? text)) return text;
        return null;
    }

    private static int? AsInt(JsonNode? node)
    {
        if (node is JsonValue value && value.TryGetValue<int>(out int number)) return number;
        return null;
    }

    private static bool IsTruthy(JsonNode? node)
    {
        if (node == null) return false;
        if (node is JsonObject || node is JsonArray) return true;
        if (node is JsonValue value)
        {
            if (value.TryGetValue<bool>(out bool flag)) return flag;
            if (value.TryGetValue<string>(out string? text)) return !string.IsNullOrEmpty(text);
            if (value.TryGetValue<double>(out double number)) return number != 0;
        }
        return true;
    }

    private static JsonNode? Clone(JsonNode? node)
    {
        return node == null ? null : JsonNode.Parse(node.ToJsonString());
    }

    private static JsonObject? CloneObject(JsonObject node)
    {
        return JsonNode.Parse(node.ToJsonString()) as JsonObject;
    }
}

/// <summary>
/// 为这个进程登录云端。
/// </summary>
public static class CloudLogin
{
    /// <summary>
    /// 登录云端并返回账号。
    ///
    /// 一台从没跑过桌面客户端的机器没有账号：它的令牌在一个只有那台机器能读的文件里，
    /// 所以服务器或容器既读不到也写不了它。这里用客户端的同一批接口登录，并把令牌留在
    /// 自己的目录里，于是同一台机器上的管理器既不会被登出，也不会被这里登录。
    ///
    /// 令牌默认只留在内存里；<c>persistTokens</c> 为真时它们会被写进
    /// <paramref name="accountDir"/>，并且在有 POSIX 权限的平台上只有属主能读。
    /// </summary>
    public static async Task<CloudAccount> LoginAsync(string email, string password, string? accountDir = null,
                                                      bool persistTokens = false, int timeoutMs = 10_000,
                                                      HttpClient? http = null,
                                                      CancellationToken cancellationToken = default)
    {
        string? rawEmail = email;
        string? rawPassword = password;
        string usedEmail = (rawEmail ?? Environment.GetEnvironmentVariable(EnvNames.Email) ?? string.Empty).Trim();
        string usedPassword = rawPassword ?? Environment.GetEnvironmentVariable(EnvNames.Password) ?? string.Empty;
        if (usedEmail.Length == 0 || usedPassword.Length == 0)
        {
            throw new ApiKeyException(
                "登录云端需要邮箱和密码（参数 email/password 或环境变量 R0_EMAIL、R0_PASSWORD）。" +
                "已有 API Key 时，设置 R0_API_KEY 并直接调用 Launcher.LaunchAsync()。");
        }

        string directory = string.IsNullOrWhiteSpace(accountDir)
            ? Path.Combine(Path.GetTempPath(), "r0browser-account-" + Guid.NewGuid().ToString("N"))
            : Path.GetFullPath(accountDir!);
        Directory.CreateDirectory(directory);

        var account = new CloudAccount(directory, persistTokens, null, timeoutMs, http);
        try
        {
            await account.LoginAsync(usedEmail, usedPassword, cancellationToken).ConfigureAwait(false);
        }
        catch (Exception exception)
        {
            throw new ApiKeyException($"云端登录失败：{exception.Message}");
        }
        return account;
    }
}

/// <summary>
/// 读桌面管理器写下的账号文件。
///
/// 管理器不保存明文令牌，它保存 <c>secret</c>：一个不透明的字符串。Windows 上它是
/// 没有附加熵的 DPAPI 密文；其它平台上它是 AES-256-GCM 的
/// <c>nonce（12 字节）|| 密文 || tag（16 字节）</c>，密钥是
/// <c>secret.key</c> 里的 32 个原始字节，没有附加数据。
/// </summary>
public static class ManagerAccount
{

    private const int NonceSize = 12;
    private const int TagSize = 16;
    private const int KeySize = 32;

    /// <summary>
    /// 读管理器的账号文件并返回一个已经带着令牌的账号；文件缺失、读不了或者没有可用的
    /// 令牌时返回 <c>null</c>。返回的账号对管理器的文件是只读的：它永远不会写那个文件，
    /// 连刷新出来的令牌也只留在内存里。
    /// </summary>
    public static CloudAccount? TryLoad(string? dataRoot = null)
    {
        string root = string.IsNullOrWhiteSpace(dataRoot) ? Paths.DataRoot() : dataRoot!;
        bool global = CloudAccount.GlobalRegion(root);
        string path = CloudAccount.AccountForRead(Path.Combine(root, CloudAccount.AccountFile(global)));

        JsonObject? file = null;
        try
        {
            file = JsonNode.Parse(File.ReadAllText(path)) as JsonObject;
        }
        catch
        {
            return null;
        }
        if (file == null) return null;

        JsonObject? tokens = file["tokens"] as JsonObject;
        if (tokens == null)
        {
            string? secret = AsString(file["secret"]);
            if (string.IsNullOrEmpty(secret)) return null;
            tokens = DecryptTokens(root, secret!);
        }
        if (tokens == null) return null;

        string? access = AsString(tokens["access_token"]);
        if (string.IsNullOrEmpty(access)) return null;

        // 令牌要离开这个文件的对象，所以先复制一份。
        JsonObject copy = JsonNode.Parse(tokens.ToJsonString()) as JsonObject ?? new JsonObject();
        return new CloudAccount(root, copy, global);
    }

    private static JsonObject? DecryptTokens(string root, string secret)
    {
        try
        {
            byte[] blob = Convert.FromBase64String(secret);
            string text = Paths.IsWindows ? UnprotectWindows(blob) : UnprotectPortable(root, blob);
            return JsonNode.Parse(text) as JsonObject;
        }
        catch
        {
            // 这个密文是用另一把密钥写的（另一个用户、另一台机器、恢复回来的数据目录），
            // 再也读不出来了，就当作没有会话。
            return null;
        }
    }

    // 这个方法只在 Paths.IsWindows 为真时被调用，分析器看不到这个自定义判断，所以在这里关掉提示。
#pragma warning disable CA1416
    private static string UnprotectWindows(byte[] blob)
    {
        byte[] plain = ProtectedData.Unprotect(blob, null, DataProtectionScope.CurrentUser);
        return Encoding.UTF8.GetString(plain);
    }
#pragma warning restore CA1416

    private static string UnprotectPortable(string root, byte[] blob)
    {
        if (blob.Length < NonceSize + TagSize) throw new CryptographicException("密文长度不足");
        byte[] key = File.ReadAllBytes(Path.Combine(root, "secret.key"));
        if (key.Length != KeySize) throw new CryptographicException("主密钥长度不正确");

        var nonce = new byte[NonceSize];
        var tag = new byte[TagSize];
        int cipherLength = blob.Length - NonceSize - TagSize;
        var ciphertext = new byte[cipherLength];
        var plain = new byte[cipherLength];
        Buffer.BlockCopy(blob, 0, nonce, 0, NonceSize);
        Buffer.BlockCopy(blob, NonceSize, ciphertext, 0, cipherLength);
        Buffer.BlockCopy(blob, blob.Length - TagSize, tag, 0, TagSize);

#if NET8_0_OR_GREATER
        using (var gcm = new AesGcm(key, TagSize))
        {
            gcm.Decrypt(nonce, ciphertext, tag, plain, null);
        }
#else
        using (var gcm = new AesGcm(key))
        {
            gcm.Decrypt(nonce, ciphertext, tag, plain, null);
        }
#endif
        return Encoding.UTF8.GetString(plain);
    }

    private static string? AsString(JsonNode? node)
    {
        if (node is JsonValue value && value.TryGetValue<string>(out string? text)) return text;
        return null;
    }
}

/// <summary>
/// POSIX 权限。net6.0 没有 <c>File.SetUnixFileMode</c>，只能直接调用 libc 的 <c>chmod</c>。
/// </summary>
internal static class PosixPermissions
{
#if !NET7_0_OR_GREATER
    [DllImport("libc", EntryPoint = "chmod", SetLastError = true)]
    private static extern int Chmod(string path, uint mode);
#endif

    /// <summary>把文件设成只有属主能读写；没有 POSIX 权限的文件系统不是启动失败的理由。</summary>
    internal static void TrySetOwnerOnly(string path)
    {
        if (OperatingSystem.IsWindows()) return;
        try
        {
#if NET7_0_OR_GREATER
            File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite);
#else
            Chmod(path, 0x180); // 0600
#endif
        }
        catch
        {
            // 没有 POSIX 权限的文件系统不是启动失败的理由。
        }
    }
}
