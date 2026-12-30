using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;

namespace R0Browser;

/// <summary>The local settings a launch applies to a fingerprint.</summary>
public sealed class FingerprintSettings
{
    public string Timezone { get; set; } = string.Empty;

    public string Language { get; set; } = string.Empty;

    /// <summary>The position of the environment: latitude, longitude, accuracy and the exit ip.</summary>
    public JsonObject? Geo { get; set; }

    public string Webrtc { get; set; } = "proxy";

    public bool CdpAntiDetection { get; set; } = true;

    public JsonArray? Cookies { get; set; }
}

/// <summary>Where a fingerprint came from, before the local post-processing.</summary>
public sealed class FingerprintSource
{
    public FingerprintSource(JsonObject raw, string source)
    {
        Raw = raw;
        Source = source;
    }

    public JsonObject Raw { get; }

    public string Source { get; }
}

/// <summary>What a launch asks a fingerprint for.</summary>
public sealed class FingerprintRequest
{
    /// <summary>A configuration that was handed in as an object.</summary>
    public JsonObject? Fingerprint { get; set; }

    /// <summary>A configuration that was handed in as the path of a JSON file.</summary>
    public string? FingerprintPath { get; set; }

    public string? Platform { get; set; }

    public string Timezone { get; set; } = string.Empty;

    public string Language { get; set; } = string.Empty;

    public string? Seed { get; set; }

    public string KernelVersion { get; set; } = string.Empty;

    public bool Cloud { get; set; } = true;

    public ICloudAccount? Account { get; set; }
}

/// <summary>The values a page has to show before the fingerprint counts as applied.</summary>
public sealed class FingerprintWanted
{
    public string Language { get; set; } = string.Empty;

    public string Timezone { get; set; } = string.Empty;

    public string UserAgent { get; set; } = string.Empty;

    /// <summary>
    /// Whether the configuration carries modules. Only a full set of modules
    /// replaces the user agent of the machine; a template snapshot does not.
    /// </summary>
    public bool Modules { get; set; }
}

/// <summary>
/// The fingerprint configuration the kernel reads.
///
/// This is the same post-processing the desktop client does before every launch:
/// the time zone, the languages, the position, the cookies, the WebRTC answer and
/// the CDP switch of the environment have to reach the kernel as modules,
/// because that is where it looks for them.
/// </summary>
public static class Fingerprint
{
    /// <summary>
    /// The modules a fingerprint has to carry before the kernel reads it as a set
    /// of modules instead of a template snapshot.
    /// </summary>
    public static readonly string[] CoreModules =
    {
        "canvas_fp",
        "webgl_fp",
        "gpu_fp",
        "audio_fp",
        "useragent_fp",
        "screen_fp",
        "webgpu_fp",
    };

    /// <summary>The sampled generator of the service builds desktop fingerprints only.</summary>
    public static readonly string[] SampledPlatforms = { "windows", "macos", "macos-arm64", "macos-intel" };

    public static readonly string[] Platforms = { "windows", "macos", "macos-arm64", "macos-intel", "linux", "android" };

    public static readonly string[] WebrtcModes = { "proxy", "hide" };

    public static bool IsPlainObject(JsonNode? value) => value is JsonObject;

    /// <summary>
    /// A copy that has no parent, so it can be attached somewhere else.
    /// <c>JsonNode.DeepClone</c> only exists from .NET 8 on, and a node that
    /// already has a parent cannot be attached a second time.
    /// </summary>
    private static JsonNode? Detach(JsonNode? node) =>
        node == null ? null : JsonNode.Parse(node.ToJsonString());

    /// <summary>Whether a node is the JSON null, as opposed to a node that is not there at all.</summary>
    private static bool IsJsonNull(JsonNode? node) =>
        node != null && node.ToJsonString() == "null";

    /// <summary>The text a node stands for, the way a script would read it as a string.</summary>
    public static string ToText(JsonNode? node)
    {
        if (node == null) return string.Empty;
        if (node is JsonValue value)
        {
            if (value.TryGetValue<string>(out string? text)) return text ?? string.Empty;
            if (value.TryGetValue<bool>(out bool flag)) return flag ? "true" : "false";
            if (value.TryGetValue<double>(out double number)) return number.ToString(CultureInfo.InvariantCulture);
        }
        return node.ToJsonString();
    }

    private static JsonNode? CopyInto(JsonObject target, string key, JsonNode? value)
    {
        JsonNode? copy = Detach(value);
        target[key] = copy;
        return copy;
    }

    public static List<string> SplitLanguages(string? value)
    {
        var result = new List<string>();
        foreach (string part in (value ?? string.Empty).Split(','))
        {
            string trimmed = part.Trim();
            if (trimmed.Length > 0) result.Add(trimmed);
        }
        return result;
    }

    private static bool HasCoreModules(JsonObject value)
    {
        foreach (string name in CoreModules)
        {
            if (!value.ContainsKey(name)) return false;
        }
        return true;
    }

    /// <summary>Return the template snapshot of a configuration, if it is one.</summary>
    public static JsonObject? Policy(JsonNode? value)
    {
        if (value is not JsonObject obj) return null;
        if (HasCoreModules(obj)) return null;
        JsonNode? platform = obj["platform"];
        if (platform == null) return null;
        if (platform is JsonValue jsonValue &&
            jsonValue.TryGetValue<string>(out string? text) &&
            string.IsNullOrEmpty(text))
        {
            return null;
        }
        return obj;
    }

    /// <summary>Turn a template snapshot into the modules the kernel reads.</summary>
    public static JsonObject ModulesFromPolicy(JsonObject? policy)
    {
        var modules = new JsonObject();
        if (policy == null) return modules;

        if (policy["timezone"] is JsonObject timezone && timezone["value"] is JsonNode timezoneValue &&
            ToText(timezoneValue).Length > 0)
        {
            modules["timezone_fp"] = new JsonObject
            {
                ["enabled"] = true,
                ["timezone"] = ToText(timezoneValue),
            };
        }

        if (policy["languages"] is JsonObject languages && languages["value"] is JsonArray items)
        {
            var values = new List<string>();
            foreach (JsonNode? item in items)
            {
                string text = ToText(item).Trim();
                if (text.Length > 0) values.Add(text);
            }
            if (values.Count > 0)
            {
                var array = new JsonArray();
                foreach (string value in values) array.Add(JsonValue.Create(value));
                modules["language_fp"] = new JsonObject
                {
                    ["enabled"] = true,
                    ["languages"] = array,
                    ["accept_language"] = string.Join(",", values),
                };
            }
        }
        return modules;
    }

    private static readonly Dictionary<string, string[]> MacosVoiceLabels = LoadMacosVoiceLabels();

    private static Dictionary<string, string[]> LoadMacosVoiceLabels()
    {
        using Stream resource = typeof(Fingerprint).Assembly.GetManifestResourceStream("macos-voice-labels.json")!;
        return JsonSerializer.Deserialize<Dictionary<string, string[]>>(resource)!;
    }

    private static void EnglishVoiceNames(JsonObject fingerprint, JsonArray items)
    {
        if (fingerprint["platform_fp"] is JsonObject platform &&
            ToText(platform["platform"]) is not ("" or "MacIntel")) return;
        var seen = new Dictionary<(string, string), JsonObject>();
        for (int i = 0; i < items.Count; i++)
        {
            if (items[i] is not JsonObject voice) continue;
            string lang = ToText(voice["lang"]).Trim().ToLowerInvariant();
            if (!MacosVoiceLabels.TryGetValue(lang, out var labels)) continue;
            string name = ToText(voice["name"]);
            if (name.EndsWith(labels[0], StringComparison.Ordinal))
            {
                name = name[..^labels[0].Length] + labels[1];
                voice["name"] = name;
            }
            else if (!name.EndsWith(labels[1], StringComparison.Ordinal)) continue;

            if (seen.TryGetValue((name, lang), out var first))
            {
                if (voice["default"] is JsonValue value && value.TryGetValue<bool>(out bool flag) && flag)
                    first["default"] = true;
                items.RemoveAt(i--);
            }
            else seen[(name, lang)] = voice;
        }
    }

    /// <summary>Localize the launch copy and apply the existing default selection for explicit languages.</summary>
    public static void AlignVoiceLanguage(JsonObject fingerprint, List<string> languages)
    {
        if (fingerprint["voices_fp"] is not JsonObject voices) return;
        if (voices["voices"] is not JsonArray items || items.Count == 0) return;

        var wanted = new List<string>();
        foreach (string value in languages)
        {
            string text = value.Trim().ToLowerInvariant();
            if (text.Length > 0) wanted.Add(text);
        }
        string primary = wanted.Count > 0 ? wanted[0] : string.Empty;
        if (wanted.Count == 0 && fingerprint["language_fp"] is JsonObject module &&
            module["languages"] is JsonArray saved && saved.Count > 0)
            primary = ToText(saved[0]).Trim().ToLowerInvariant();
        if (primary == "en" || primary.StartsWith("en-", StringComparison.Ordinal))
            EnglishVoiceNames(fingerprint, items);
        if (wanted.Count == 0) return;

        JsonObject? chosen = null;
        foreach (JsonNode? node in items)
        {
            if (node is not JsonObject voice) continue;
            if (ToText(voice["lang"]).Trim().ToLowerInvariant() == wanted[0])
            {
                chosen = voice;
                break;
            }
        }

        // The fallback compares the whole language of a voice with the primary
        // subtag of a wanted language, so a voice that carries a region never
        // matches here. That is what the desktop client does, and it stays.
        if (chosen == null)
        {
            foreach (JsonNode? node in items)
            {
                if (node is not JsonObject voice) continue;
                string lang = ToText(voice["lang"]).Trim().ToLowerInvariant();
                if (lang.Length == 0) continue;
                bool matches = false;
                foreach (string value in wanted)
                {
                    if (lang == value.Split('-')[0])
                    {
                        matches = true;
                        break;
                    }
                }
                if (matches)
                {
                    chosen = voice;
                    break;
                }
            }
        }

        if (chosen == null) return;
        foreach (JsonNode? node in items)
        {
            if (node is JsonObject voice) voice["default"] = ReferenceEquals(voice, chosen);
        }
    }

    /// <summary>Return the configuration the kernel reads, with the local settings applied.</summary>
    public static JsonObject BuildConfig(JsonNode? raw, FingerprintSettings settings)
    {
        if (raw is not JsonObject source) throw new FingerprintException("指纹配置必须是对象");
        JsonObject fingerprint = (JsonObject)Detach(source)!;

        if (Policy(fingerprint) != null)
        {
            JsonObject modules = ModulesFromPolicy(fingerprint);
            foreach (KeyValuePair<string, JsonNode?> pair in modules)
            {
                CopyInto(fingerprint, pair.Key, pair.Value);
            }
        }

        JsonObject cdp;
        if (fingerprint["cdp_fp"] is JsonObject existingCdp)
        {
            cdp = existingCdp;
        }
        else
        {
            cdp = new JsonObject();
            fingerprint["cdp_fp"] = cdp;
        }
        cdp["enabled"] = settings.CdpAntiDetection;

        string wantedTimezone = (settings.Timezone ?? string.Empty).Trim();
        if (wantedTimezone.Length > 0 && fingerprint["timezone_fp"] is JsonObject timezoneModule)
        {
            var merged = new JsonObject();
            foreach (KeyValuePair<string, JsonNode?> pair in timezoneModule)
            {
                CopyInto(merged, pair.Key, pair.Value);
            }
            merged["enabled"] = true;
            merged["timezone"] = wantedTimezone;
            fingerprint["timezone_fp"] = merged;
        }

        List<string> languages = SplitLanguages(settings.Language);
        if (languages.Count > 0)
        {
            var module = new JsonObject();
            if (fingerprint["language_fp"] is JsonObject existingLanguage)
            {
                foreach (KeyValuePair<string, JsonNode?> pair in existingLanguage)
                {
                    CopyInto(module, pair.Key, pair.Value);
                }
            }
            var array = new JsonArray();
            foreach (string value in languages) array.Add(JsonValue.Create(value));
            module["enabled"] = true;
            module["languages"] = array;
            module["accept_language"] = string.Join(",", languages);
            fingerprint["language_fp"] = module;
        }
        AlignVoiceLanguage(fingerprint, languages);

        if (settings.Geo is JsonObject geo &&
            geo["latitude"] is JsonNode latitude &&
            !IsJsonNull(latitude))
        {
            var geolocation = new JsonObject
            {
                ["enabled"] = true,
                ["mode"] = "custom",
            };
            CopyInto(geolocation, "latitude", latitude);
            CopyInto(geolocation, "longitude", geo["longitude"]);
            if (geo["accuracy"] != null)
            {
                CopyInto(geolocation, "accuracy", geo["accuracy"]);
            }
            else
            {
                geolocation["accuracy"] = 50;
            }
            fingerprint["geolocation_fp"] = geolocation;
        }

        if (settings.Cookies is JsonArray cookies && cookies.Count > 0)
        {
            fingerprint["cookie_fp"] = new JsonObject
            {
                ["enabled"] = true,
                ["cookies"] = Detach(cookies),
            };
        }

        var webrtcModule = new JsonObject();
        if (fingerprint["webrtc_fp"] is JsonObject existingWebrtc)
        {
            foreach (KeyValuePair<string, JsonNode?> pair in existingWebrtc)
            {
                CopyInto(webrtcModule, pair.Key, pair.Value);
            }
        }
        string exitIp = settings.Geo == null ? string.Empty : ToText(settings.Geo["ip"]).Trim();
        string mode = (settings.Webrtc ?? "proxy").Trim();
        if (mode == "hide")
        {
            webrtcModule["enabled"] = true;
            webrtcModule["mode"] = "block";
            webrtcModule["ip"] = string.Empty;
        }
        else if (exitIp.Length > 0)
        {
            webrtcModule["enabled"] = true;
            webrtcModule["mode"] = "mask";
            webrtcModule["ip"] = exitIp;
        }
        else
        {
            webrtcModule["enabled"] = true;
            webrtcModule["mode"] = "block";
            webrtcModule["ip"] = string.Empty;
        }
        fingerprint["webrtc_fp"] = webrtcModule;
        return fingerprint;
    }

    /// <summary>Read a fingerprint configuration from a JSON file.</summary>
    public static JsonObject LoadFile(string file)
    {
        JsonNode? value;
        try
        {
            value = JsonNode.Parse(File.ReadAllText(file));
        }
        catch (Exception exc)
        {
            throw new FingerprintException($"无法读取指纹配置文件 {file}：{exc.Message}");
        }
        if (value is not JsonObject obj)
        {
            throw new FingerprintException($"指纹配置文件 {file} 不是对象");
        }
        return obj;
    }

    /// <summary>The snapshot the kernel derives a fingerprint from on platforms without a generator.</summary>
    public static JsonObject TemplatePolicy(string platform, string timezone, List<string> languages, string? seed)
    {
        var values = new JsonArray();
        foreach (string value in languages) values.Add(JsonValue.Create(value));
        var policy = new JsonObject
        {
            ["platform"] = platform,
            ["timezone"] = new JsonObject
            {
                ["mode"] = "manual",
                ["value"] = string.IsNullOrEmpty(timezone) ? "Asia/Shanghai" : timezone,
            },
            ["languages"] = new JsonObject
            {
                ["mode"] = "manual",
                ["value"] = values,
            },
        };
        if (!string.IsNullOrEmpty(seed)) policy["seed"] = seed;
        return policy;
    }

    /// <summary>
    /// The platform a launch asks the cloud for when the caller names none.
    ///
    /// The service samples fingerprints for Windows and macOS only, and the
    /// kernel reads modules and nothing else: it derives no fingerprint from a
    /// template snapshot. Windows and macOS hosts use their own platform
    /// fingerprint; a Linux host takes the sampled macOS fingerprint. Pass an
    /// explicit platform to get what the manager gives a Linux environment.
    /// </summary>
    public static string DefaultFingerprintPlatform() =>
        DefaultFingerprintPlatformFor(Paths.IsWindows, Paths.IsMacOS);

    internal static string DefaultFingerprintPlatformFor(bool isWindows, bool isMacOS)
    {
        if (isWindows) return "windows";
        if (isMacOS) return "macos";
        return "macos";
    }

    internal static string CloudSampledPlatform(string platform) =>
        CloudSampledPlatformFor(platform, Paths.IsMacOS, RuntimeInformation.OSArchitecture);

    internal static string CloudSampledPlatformFor(string platform, bool isMacOS, Architecture arch)
    {
        if (platform != "macos") return platform;
        if (isMacOS && arch != Architecture.Arm64) return "macos-intel";
        return "macos-arm64";
    }

    private static string RandomSeed()
    {
        var bytes = new byte[12];
        RandomNumberGenerator.Fill(bytes);
        return Convert.ToHexString(bytes).ToLowerInvariant();
    }

    /// <summary>
    /// The fingerprint of a launch, before the local post-processing.
    ///
    /// An object or a file wins, then <c>R0BROWSER_FINGERPRINT_CONFIG</c>, and
    /// when all of them are empty a fingerprint is built: the cloud samples one
    /// for Windows and macOS, and the other platforms take the snapshot of their
    /// own template.
    /// </summary>
    public static async Task<FingerprintSource> ResolveAsync(
        FingerprintRequest request,
        CancellationToken cancellationToken = default)
    {
        if (request.Fingerprint != null)
        {
            return new FingerprintSource((JsonObject)Detach(request.Fingerprint)!, "argument");
        }
        if (!string.IsNullOrWhiteSpace(request.FingerprintPath))
        {
            string file = request.FingerprintPath!;
            return new FingerprintSource(LoadFile(file), $"file:{file}");
        }
        string fromEnv = (Environment.GetEnvironmentVariable(EnvNames.Fingerprint) ?? string.Empty).Trim();
        if (fromEnv.Length > 0)
        {
            return new FingerprintSource(LoadFile(fromEnv), $"env:{EnvNames.Fingerprint}");
        }

        string target = (request.Platform ?? Environment.GetEnvironmentVariable(EnvNames.Platform) ?? string.Empty)
            .Trim()
            .ToLowerInvariant();
        if (target.Length == 0) target = DefaultFingerprintPlatform();
        if (Array.IndexOf(Platforms, target) < 0)
        {
            throw new FingerprintException(
                $"platform 必须是 {string.Join("、", Platforms)} 之一，收到 {JsonSerializer.Serialize(target)}");
        }

        string usedSeed = string.IsNullOrWhiteSpace(request.Seed) ? RandomSeed() : request.Seed!.Trim();
        List<string> languages = SplitLanguages(request.Language);

        if (Array.IndexOf(SampledPlatforms, target) < 0)
        {
            return new FingerprintSource(
                TemplatePolicy(target, request.Timezone, languages, usedSeed),
                $"template:{target}");
        }

        if (!request.Cloud)
        {
            throw new FingerprintException(
                "Windows 与 macOS 的指纹由云端采样生成，已关闭云端（cloud: false）。" +
                "请传入 fingerprint=<指纹配置 JSON 路径或对象>，或设置 " +
                $"{EnvNames.Fingerprint}。");
        }
        if (request.Account == null)
        {
            throw new FingerprintException(
                "云端采样需要已登录的账号会话：请把 CloudLogin 的返回值（或 ManagerAccount.TryLoad() 的返回值）" +
                "作为 Account 传入，或传入 fingerprint=<指纹配置 JSON 路径或对象>，或设置 " +
                $"{EnvNames.Fingerprint}。");
        }

        CloudFingerprintPreview preview;
        try
        {
            preview = await request.Account.FingerprintPreviewAsync(
                new CloudFingerprintRequest
                {
                    Platform = CloudSampledPlatform(target),
                    KernelVersion = request.KernelVersion,
                    Fingerprint = usedSeed,
                    Timezone = request.Timezone,
                    Language = request.Language,
                },
                cancellationToken);
        }
        catch (Exception exc)
        {
            throw new FingerprintException(
                $"云端未能生成指纹：{exc.Message}。" +
                "请检查 R0_API_KEY 或登录账号的授权。" +
                $"可改用 fingerprint=<指纹配置 JSON 路径或对象>，或设置 {EnvNames.Fingerprint}。");
        }

        if (preview?.FingerprintConfig is not JsonObject raw)
        {
            throw new FingerprintException("云端未返回有效的指纹配置");
        }
        string generator = string.IsNullOrEmpty(preview.GeneratorVersion) ? "sampled" : preview.GeneratorVersion;
        return new FingerprintSource(raw, $"cloud:{generator}");
    }

    /// <summary>
    /// Write the language of the environment into the settings of the profile.
    ///
    /// The browser asks for the document of a page itself, before the kernel has
    /// a say in it, so the language of the machine would go out with that request.
    /// </summary>
    public static string? WriteProfileLanguage(string profileDir, string? language)
    {
        List<string> languages = SplitLanguages(language);
        if (languages.Count == 0) return null;
        string file = Path.Combine(profileDir, "Default", "Preferences");
        JsonObject settings;
        try
        {
            settings = JsonNode.Parse(File.ReadAllText(file)) as JsonObject ?? new JsonObject();
        }
        catch
        {
            settings = new JsonObject();
        }

        string value = string.Join(",", languages);
        if (settings["intl"] is JsonObject section)
        {
            section["accept_languages"] = value;
            section["selected_languages"] = value;
        }
        else
        {
            settings["intl"] = new JsonObject
            {
                ["accept_languages"] = value,
                ["selected_languages"] = value,
            };
        }

        try
        {
            string? parent = Path.GetDirectoryName(file);
            if (!string.IsNullOrEmpty(parent)) Directory.CreateDirectory(parent);
            File.WriteAllText(file, settings.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
        }
        catch
        {
            return null;
        }
        return file;
    }

    /// <summary>The values a page has to show before the fingerprint counts as applied.</summary>
    public static FingerprintWanted Markers(string timezone, string language, JsonNode? fingerprint)
    {
        var wanted = new FingerprintWanted();
        List<string> languages = SplitLanguages(language);
        if (languages.Count > 0) wanted.Language = languages[0];
        string wantedTimezone = (timezone ?? string.Empty).Trim();
        if (wantedTimezone.Length > 0) wanted.Timezone = wantedTimezone;
        if (fingerprint is JsonObject obj && obj["user_agent_fp"] is JsonObject agent)
        {
            string userAgent = ToText(agent["user_agent"]).Trim();
            if (userAgent.Length > 0) wanted.UserAgent = userAgent;
        }
        // Only a full set of modules replaces the user agent of the machine. A
        // template snapshot does not: the kernel reads modules and nothing else,
        // so a snapshot leaves the browser looking like the machine it runs on.
        wanted.Modules = fingerprint is JsonObject full && Policy(full) == null;
        return wanted;
    }

    /// <summary>
    /// Whether a page shows the fingerprint of the environment.
    ///
    /// A page that could not be read says nothing, so it is not a page of the
    /// environment. A kernel that never loaded its modules answers with the
    /// headless name of the browser, so that name is never accepted when the
    /// configuration carries modules.
    /// </summary>
    public static bool InPlace(FingerprintWanted wanted, PageMarkers? seen)
    {
        if (seen == null) return false;
        string agent = seen.UserAgent ?? string.Empty;
        if (wanted.Modules && agent.Contains("HeadlessChrome", StringComparison.Ordinal)) return false;

        if (wanted.Language.Length > 0)
        {
            string actual = seen.Language ?? string.Empty;
            string primary = wanted.Language.Split('-')[0].ToLowerInvariant();
            if (!actual.ToLowerInvariant().StartsWith(primary, StringComparison.Ordinal)) return false;
        }

        if (wanted.Timezone.Length > 0 && (seen.Timezone ?? string.Empty) != wanted.Timezone) return false;
        if (wanted.UserAgent.Length > 0 && agent != wanted.UserAgent) return false;
        return true;
    }
}
