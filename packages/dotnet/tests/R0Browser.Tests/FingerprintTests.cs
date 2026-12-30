using System;
using System.Collections.Generic;
using System.IO;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;
using Xunit;

namespace R0Browser.Tests;

public class FingerprintTests
{
    private const string ModulesJson = @"{
      ""canvas_fp"": { ""enabled"": true },
      ""webgl_fp"": { ""enabled"": true },
      ""gpu_fp"": { ""enabled"": true },
      ""audio_fp"": { ""enabled"": true },
      ""useragent_fp"": {
        ""enabled"": true,
        ""user_agent"": ""Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36""
      },
      ""screen_fp"": { ""enabled"": true },
      ""webgpu_fp"": { ""enabled"": true },
      ""timezone_fp"": { ""enabled"": true, ""timezone"": ""Asia/Shanghai"" },
      ""voices_fp"": {
        ""voices"": [
          { ""name"": ""English"", ""lang"": ""en-US"", ""default"": true },
          { ""name"": ""Deutsch"", ""lang"": ""de-DE"", ""default"": false }
        ]
      }
    }";

    private const string TemplateJson = @"{
      ""platform"": ""linux"",
      ""timezone"": { ""mode"": ""manual"", ""value"": ""Europe/Berlin"" },
      ""languages"": { ""mode"": ""manual"", ""value"": [""de-DE"", ""de""] }
    }";

    private static JsonObject Modules() => JsonNode.Parse(ModulesJson)!.AsObject();

    private static JsonObject Template() => JsonNode.Parse(TemplateJson)!.AsObject();

    private static string Text(JsonNode? node) => Fingerprint.ToText(node);

    private static string TempDirectory(string prefix)
    {
        string path = Path.Combine(Path.GetTempPath(), prefix + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(path);
        return path;
    }

    [Fact]
    public void AFullSetOfModulesIsNotATemplateSnapshot()
    {
        Assert.Null(Fingerprint.Policy(Modules()));
        JsonObject template = Template();
        Assert.Same(template, Fingerprint.Policy(template));
        Assert.Null(Fingerprint.Policy(JsonNode.Parse(@"{ ""canvas_fp"": {} }")));
        Assert.Null(Fingerprint.Policy(JsonValue.Create("nope")));
        Assert.Null(Fingerprint.Policy(new JsonObject()));
    }

    [Fact]
    public void ATemplateSnapshotBecomesTheModulesTheKernelReads()
    {
        JsonObject modules = Fingerprint.ModulesFromPolicy(Template());
        Assert.Equal("Europe/Berlin", Text(modules["timezone_fp"]?["timezone"]));
        Assert.Equal("de-DE,de", Text(modules["language_fp"]?["accept_language"]));
        Assert.Equal(2, modules["language_fp"]?["languages"]?.AsArray().Count);

        Assert.Empty(Fingerprint.ModulesFromPolicy(JsonNode.Parse(@"{ ""platform"": ""linux"" }")!.AsObject()));
        Assert.Empty(Fingerprint.ModulesFromPolicy(null));
    }

    [Fact]
    public void TheDefaultVoiceSpeaksTheLanguageOfTheBrowser()
    {
        JsonObject fingerprint = Modules();
        Fingerprint.AlignVoiceLanguage(fingerprint, new List<string> { "de-DE", "de" });
        JsonArray voices = fingerprint["voices_fp"]!["voices"]!.AsArray();
        Assert.False(voices[0]!["default"]!.GetValue<bool>());
        Assert.True(voices[1]!["default"]!.GetValue<bool>());
    }

    [Fact]
    public void EnglishLaunchesLocalizeOnlyTheMacLabelsOnACopy()
    {
        JsonObject raw = Modules();
        raw["platform_fp"] = new JsonObject { ["platform"] = "MacIntel" };
        raw["language_fp"] = JsonNode.Parse(@"{ ""languages"": [""zh-CN"", ""en""] }");
        raw["voices_fp"]!["voices"] = JsonNode.Parse(@"[
            {""name"": ""Flo (英语（美国）)"", ""lang"": ""en-US"", ""localService"": true},
            {""name"": ""Flo (English (United States))"", ""lang"": ""en-US""},
            {""name"": ""Eddy (日语（日本）)"", ""lang"": ""ja-JP""},
            {""name"": ""婷婷"", ""lang"": ""zh-CN"", ""default"": true},
            {""name"": ""Google 日本語"", ""lang"": ""ja-JP""},
            ""Samantha""
        ]");
        string before = raw.ToJsonString();
        JsonObject config = Fingerprint.BuildConfig(raw, new FingerprintSettings { Language = "EN-us,en,zh" });
        JsonArray voices = config["voices_fp"]!["voices"]!.AsArray();
        Assert.Equal(5, voices.Count);
        Assert.Equal("Flo (English (United States))", Text(voices[0]!["name"]));
        Assert.True(voices[0]!["default"]!.GetValue<bool>());
        Assert.True(voices[0]!["localService"]!.GetValue<bool>());
        Assert.Equal("Eddy (Japanese (Japan))", Text(voices[1]!["name"]));
        Assert.Equal("ja-JP", Text(voices[1]!["lang"]));
        Assert.Equal("婷婷", Text(voices[2]!["name"]));
        Assert.False(voices[2]!["default"]!.GetValue<bool>());
        Assert.Equal("Google 日本語", Text(voices[3]!["name"]));
        Assert.Equal("Samantha", Text(voices[4]));
        Assert.Equal(before, raw.ToJsonString());
        Assert.Equal(raw["voices_fp"]!.ToJsonString(),
            Fingerprint.BuildConfig(raw, new FingerprintSettings())["voices_fp"]!.ToJsonString());
        raw["platform_fp"]!["platform"] = "Win32";
        Fingerprint.AlignVoiceLanguage(raw, new List<string> { "en" });
        Assert.Equal(6, raw["voices_fp"]!["voices"]!.AsArray().Count);
    }

    [Fact]
    public void SavedEnglishLocaleKeepsTheDefaultWhenTheSecondAliasWasSelected()
    {
        JsonObject raw = Modules();
        raw["language_fp"] = JsonNode.Parse(@"{ ""languages"": [""en-GB""] }");
        raw["voices_fp"]!["voices"] = JsonNode.Parse(@"[
            {""name"": ""Fred"", ""lang"": ""en-GB"", ""default"": false},
            {""name"": ""Flo (English (United States))"", ""lang"": ""en-US""},
            {""name"": ""Flo (英语（美国）)"", ""lang"": ""en-US"", ""default"": true}
        ]");
        JsonObject config = Fingerprint.BuildConfig(raw, new FingerprintSettings());
        JsonArray voices = config["voices_fp"]!["voices"]!.AsArray();
        Assert.Equal(2, voices.Count);
        Assert.True(voices[1]!["default"]!.GetValue<bool>());
        Assert.Equal("Flo (English (United States))", Text(voices[1]!["name"]));
        Assert.Equal(config["voices_fp"]!.ToJsonString(),
            Fingerprint.BuildConfig(config, new FingerprintSettings())["voices_fp"]!.ToJsonString());
        Assert.Equal(raw["voices_fp"]!.ToJsonString(),
            Fingerprint.BuildConfig(raw, new FingerprintSettings { Language = "fr-FR,en" })["voices_fp"]!.ToJsonString());
    }

    [Fact]
    public void ALanguageWithoutARegionMatchesNoVoiceThatCarriesOne()
    {
        // The desktop client compares the whole language of a voice with the
        // wanted language, so `de` finds no voice named `de-DE`. The port keeps
        // that.
        JsonObject fingerprint = Modules();
        Fingerprint.AlignVoiceLanguage(fingerprint, new List<string> { "de" });
        JsonArray voices = fingerprint["voices_fp"]!["voices"]!.AsArray();
        Assert.True(voices[0]!["default"]!.GetValue<bool>());
        Assert.False(voices[1]!["default"]!.GetValue<bool>());
    }

    [Fact]
    public void AnUnknownLanguageLeavesTheVoicesAlone()
    {
        JsonObject fingerprint = Modules();
        Fingerprint.AlignVoiceLanguage(fingerprint, new List<string> { "ja-JP" });
        JsonArray voices = fingerprint["voices_fp"]!["voices"]!.AsArray();
        Assert.True(voices[0]!["default"]!.GetValue<bool>());
        Assert.False(voices[1]!["default"]!.GetValue<bool>());
    }

    [Fact]
    public void TheLocalSettingsReachTheKernelAsModules()
    {
        JsonObject raw = Modules();
        JsonObject config = Fingerprint.BuildConfig(raw, new FingerprintSettings
        {
            Timezone = "Europe/Berlin",
            Language = "de-DE,de",
            Geo = JsonNode.Parse(@"{ ""latitude"": 52.52, ""longitude"": 13.4, ""ip"": ""203.0.113.7"" }")!.AsObject(),
            Cookies = JsonNode.Parse(@"[{ ""name"": ""a"", ""value"": ""b"" }]")!.AsArray(),
        });

        Assert.True(config["cdp_fp"]!["enabled"]!.GetValue<bool>());
        Assert.Equal("Europe/Berlin", Text(config["timezone_fp"]?["timezone"]));
        Assert.Equal(2, config["language_fp"]!["languages"]!.AsArray().Count);
        Assert.Equal("de-DE,de", Text(config["language_fp"]?["accept_language"]));
        Assert.True(config["voices_fp"]!["voices"]!.AsArray()[1]!["default"]!.GetValue<bool>());

        JsonObject geolocation = config["geolocation_fp"]!.AsObject();
        Assert.True(geolocation["enabled"]!.GetValue<bool>());
        Assert.Equal("custom", Text(geolocation["mode"]));
        Assert.Equal(52.52, geolocation["latitude"]!.GetValue<double>());
        Assert.Equal(13.4, geolocation["longitude"]!.GetValue<double>());
        Assert.Equal(50, geolocation["accuracy"]!.GetValue<int>());

        Assert.True(config["cookie_fp"]!["enabled"]!.GetValue<bool>());
        Assert.Equal("a", Text(config["cookie_fp"]!["cookies"]!.AsArray()[0]!["name"]));

        Assert.Equal("mask", Text(config["webrtc_fp"]?["mode"]));
        Assert.Equal("203.0.113.7", Text(config["webrtc_fp"]?["ip"]));

        // The configuration that was handed in is left alone.
        Assert.Equal("Asia/Shanghai", Text(raw["timezone_fp"]?["timezone"]));
    }

    [Fact]
    public void TheCdpSwitchTheCookiesAndTheWebrtcAnswerFollowTheCaller()
    {
        JsonObject config = Fingerprint.BuildConfig(Modules(), new FingerprintSettings
        {
            CdpAntiDetection = false,
            Webrtc = "hide",
            Cookies = new JsonArray(),
        });
        Assert.False(config["cdp_fp"]!["enabled"]!.GetValue<bool>());
        Assert.Null(config["cookie_fp"]);
        Assert.Equal("block", Text(config["webrtc_fp"]?["mode"]));
        Assert.Equal(string.Empty, Text(config["webrtc_fp"]?["ip"]));
    }

    [Fact]
    public void ATemplateSnapshotGainsItsModulesAndKeepsItsOwnValues()
    {
        JsonObject config = Fingerprint.BuildConfig(Template(), new FingerprintSettings
        {
            Language = "de-DE,de",
        });
        Assert.Equal("linux", Text(config["platform"]));
        Assert.Equal("Europe/Berlin", Text(config["timezone_fp"]?["timezone"]));
        Assert.Equal(2, config["language_fp"]!["languages"]!.AsArray().Count);
    }

    [Fact]
    public void ATimeZoneIsOnlyWrittenOverAModuleThatExists()
    {
        JsonObject config = Fingerprint.BuildConfig(
            JsonNode.Parse(@"{ ""canvas_fp"": {} }")!.AsObject(),
            new FingerprintSettings { Timezone = "Europe/Berlin" });
        Assert.Null(config["timezone_fp"]);
    }

    [Fact]
    public void TheMarkersOfAPageThatHasToShowTheFingerprint()
    {
        FingerprintWanted wanted = Fingerprint.Markers("Europe/Berlin", "de-DE,de", Modules());
        Assert.Equal("de-DE", wanted.Language);
        Assert.Equal("Europe/Berlin", wanted.Timezone);
        Assert.True(wanted.Modules);
        // A sampled configuration carries `useragent_fp`, which describes the
        // user agent in brands and versions instead of a string, so no user
        // agent is asked for. The kernel is checked by the headless name.
        Assert.Equal(string.Empty, wanted.UserAgent);

        JsonObject withString = Modules();
        withString["user_agent_fp"] = JsonNode.Parse(@"{ ""user_agent"": ""Mozilla/5.0 Chrome/154.0.0.0"" }")!.AsObject();
        FingerprintWanted asked = Fingerprint.Markers(string.Empty, string.Empty, withString);
        Assert.Equal("Mozilla/5.0 Chrome/154.0.0.0", asked.UserAgent);

        FingerprintWanted snapshot = Fingerprint.Markers(string.Empty, string.Empty, Template());
        Assert.False(snapshot.Modules);
        Assert.Equal(string.Empty, snapshot.UserAgent);
    }

    [Fact]
    public void APageShowsTheFingerprintOnlyWhenEveryMarkerHolds()
    {
        FingerprintWanted wanted = Fingerprint.Markers("Europe/Berlin", "de-DE,de", Modules());
        var good = new PageMarkers
        {
            Language = "de-DE",
            Timezone = "Europe/Berlin",
            UserAgent = "Mozilla/5.0 Chrome/154.0.0.0",
        };
        Assert.True(Fingerprint.InPlace(wanted, good));
        Assert.False(Fingerprint.InPlace(wanted, null));
        Assert.False(Fingerprint.InPlace(wanted, new PageMarkers
        {
            Language = good.Language,
            Timezone = "Asia/Shanghai",
            UserAgent = good.UserAgent,
        }));
        Assert.False(Fingerprint.InPlace(wanted, new PageMarkers
        {
            Language = "en-US",
            Timezone = good.Timezone,
            UserAgent = good.UserAgent,
        }));
        Assert.False(Fingerprint.InPlace(wanted, new PageMarkers
        {
            Language = good.Language,
            Timezone = good.Timezone,
            UserAgent = "HeadlessChrome/154",
        }));
        // A language that starts with the wanted one is the same language.
        Assert.True(Fingerprint.InPlace(wanted, new PageMarkers
        {
            Language = "de",
            Timezone = good.Timezone,
            UserAgent = good.UserAgent,
        }));
    }

    [Fact]
    public void AHeadlessUserAgentIsRefusedOnlyForASetOfModules()
    {
        FingerprintWanted wanted = Fingerprint.Markers(string.Empty, string.Empty, Template());
        Assert.True(Fingerprint.InPlace(wanted, new PageMarkers { UserAgent = "HeadlessChrome/154" }));
    }

    [Fact]
    public async Task AConfigurationComesFromTheArgumentTheFileOrTheEnvironment()
    {
        string directory = TempDirectory("r0-fp-");
        string file = Path.Combine(directory, "fingerprint.json");
        File.WriteAllText(file, ModulesJson);

        FingerprintSource fromArgument = await Fingerprint.ResolveAsync(new FingerprintRequest
        {
            Fingerprint = Modules(),
        });
        Assert.Equal("argument", fromArgument.Source);

        FingerprintSource fromFile = await Fingerprint.ResolveAsync(new FingerprintRequest
        {
            FingerprintPath = file,
        });
        Assert.Equal($"file:{file}", fromFile.Source);
        Assert.Equal("Asia/Shanghai", Text(fromFile.Raw["timezone_fp"]?["timezone"]));

        Environment.SetEnvironmentVariable(EnvNames.Fingerprint, file);
        try
        {
            FingerprintSource fromEnv = await Fingerprint.ResolveAsync(new FingerprintRequest());
            Assert.Equal($"env:{EnvNames.Fingerprint}", fromEnv.Source);
        }
        finally
        {
            Environment.SetEnvironmentVariable(EnvNames.Fingerprint, null);
        }

        await Assert.ThrowsAsync<FingerprintException>(() => Fingerprint.ResolveAsync(new FingerprintRequest
        {
            FingerprintPath = Path.Combine(directory, "no.json"),
        }));
        Directory.Delete(directory, true);
    }

    [Fact]
    public async Task APlatformWithoutAGeneratorTakesTheSnapshotOfItsOwnTemplate()
    {
        FingerprintSource source = await Fingerprint.ResolveAsync(new FingerprintRequest
        {
            Platform = "linux",
            Timezone = "Europe/Berlin",
            Language = "de-DE,de",
            Seed = "abc",
        });
        Assert.Equal("template:linux", source.Source);
        Assert.Equal("linux", Text(source.Raw["platform"]));
        Assert.Equal("Europe/Berlin", Text(source.Raw["timezone"]?["value"]));
        Assert.Equal(2, source.Raw["languages"]!["value"]!.AsArray().Count);
        Assert.Equal("abc", Text(source.Raw["seed"]));
    }

    [Fact]
    public async Task ASampledFingerprintNeedsASession()
    {
        await Assert.ThrowsAsync<FingerprintException>(() =>
            Fingerprint.ResolveAsync(new FingerprintRequest { Platform = "windows" }));
        await Assert.ThrowsAsync<FingerprintException>(() =>
            Fingerprint.ResolveAsync(new FingerprintRequest { Platform = "windows", Cloud = false }));
        await Assert.ThrowsAsync<FingerprintException>(() =>
            Fingerprint.ResolveAsync(new FingerprintRequest { Platform = "plan9" }));
    }

    [Fact]
    public async Task ASampledFingerprintIsTakenFromTheAccount()
    {
        var account = new FakeAccount();
        FingerprintSource source = await Fingerprint.ResolveAsync(new FingerprintRequest
        {
            Platform = "windows",
            Timezone = "Europe/Berlin",
            Language = "de-DE,de",
            Seed = "seed-1",
            KernelVersion = "154.0.8033.0",
            Account = account,
        });
        Assert.Equal("cloud:chromium-fingerprint-sampled-v2", source.Source);
        Assert.Equal("Asia/Shanghai", Text(source.Raw["timezone_fp"]?["timezone"]));

        CloudFingerprintRequest call = Assert.Single(account.Calls);
        Assert.Equal("windows", call.Platform);
        Assert.Equal("154.0.8033.0", call.KernelVersion);
        Assert.Equal("seed-1", call.Fingerprint);
        Assert.Equal("Europe/Berlin", call.Timezone);
        Assert.Equal("de-DE,de", call.Language);
    }

    [Fact]
    public void TheDefaultPlatformIsTheOneTheCloudCanSample()
    {
        string platform = Fingerprint.DefaultFingerprintPlatform();
        Assert.Contains(platform, Fingerprint.SampledPlatforms);
        Assert.Equal(Paths.IsWindows ? "windows" : "macos", platform);
        Assert.Equal("windows", Fingerprint.DefaultFingerprintPlatformFor(isWindows: true, isMacOS: false));
        Assert.Equal("macos", Fingerprint.DefaultFingerprintPlatformFor(isWindows: false, isMacOS: true));
        Assert.Equal("macos", Fingerprint.DefaultFingerprintPlatformFor(isWindows: false, isMacOS: false));
        Assert.Equal("macos-arm64", Fingerprint.CloudSampledPlatformFor("macos", isMacOS: false, System.Runtime.InteropServices.Architecture.X64));
        Assert.Equal("macos-arm64", Fingerprint.CloudSampledPlatformFor("macos", isMacOS: true, System.Runtime.InteropServices.Architecture.Arm64));
        Assert.Equal("macos-intel", Fingerprint.CloudSampledPlatformFor("macos", isMacOS: true, System.Runtime.InteropServices.Architecture.X64));
        Assert.Equal("windows", Fingerprint.CloudSampledPlatformFor("windows", isMacOS: false, System.Runtime.InteropServices.Architecture.X64));
        Assert.Equal("macos-intel", Fingerprint.CloudSampledPlatformFor("macos-intel", isMacOS: false, System.Runtime.InteropServices.Architecture.X64));
    }

    [Fact]
    public void TheLanguageOfTheEnvironmentIsWrittenIntoTheProfile()
    {
        string profile = TempDirectory("r0-profile-");
        string? written = Fingerprint.WriteProfileLanguage(profile, "de-DE,de");
        Assert.Equal(Path.Combine(profile, "Default", "Preferences"), written);
        JsonObject settings = JsonNode.Parse(File.ReadAllText(written!))!.AsObject();
        Assert.Equal("de-DE,de", Text(settings["intl"]?["accept_languages"]));
        Assert.Equal("de-DE,de", Text(settings["intl"]?["selected_languages"]));
        Assert.Null(Fingerprint.WriteProfileLanguage(profile, string.Empty));
        Directory.Delete(profile, true);
    }

    [Fact]
    public void AnExistingProfileKeepsItsOtherSettings()
    {
        string profile = TempDirectory("r0-profile-");
        string file = Path.Combine(profile, "Default", "Preferences");
        Directory.CreateDirectory(Path.GetDirectoryName(file)!);
        File.WriteAllText(file, @"{ ""intl"": { ""other"": 1 }, ""keep"": true }");

        Fingerprint.WriteProfileLanguage(profile, "fr-FR");
        JsonObject settings = JsonNode.Parse(File.ReadAllText(file))!.AsObject();
        Assert.True(settings["keep"]!.GetValue<bool>());
        Assert.Equal(1, settings["intl"]!["other"]!.GetValue<int>());
        Assert.Equal("fr-FR", Text(settings["intl"]?["accept_languages"]));
        Directory.Delete(profile, true);
    }

    [Fact]
    public void AFingerprintFileHasToBeAnObject()
    {
        string directory = TempDirectory("r0-fp-");
        string file = Path.Combine(directory, "list.json");
        File.WriteAllText(file, "[1, 2]");
        Assert.Throws<FingerprintException>(() => Fingerprint.LoadFile(file));
        Directory.Delete(directory, true);
    }

    [Fact]
    public void ATemplateSnapshotKeepsTheSeedOnlyWhenOneIsGiven()
    {
        Assert.Equal("seed", Text(Fingerprint.TemplatePolicy("linux", string.Empty, new List<string>(), "seed")["seed"]));
        JsonObject withoutSeed = Fingerprint.TemplatePolicy("linux", string.Empty, new List<string>(), string.Empty);
        Assert.Null(withoutSeed["seed"]);
        Assert.Equal("Asia/Shanghai", Text(withoutSeed["timezone"]?["value"]));
    }

    private sealed class FakeAccount : ICloudAccount
    {
        public List<CloudFingerprintRequest> Calls { get; } = new List<CloudFingerprintRequest>();

        public bool Authenticated => true;

        public Task<string> BrowserApiKeyAsync(CancellationToken cancellationToken = default) =>
            Task.FromResult("R0AK-test");

        public Task<CloudFingerprintPreview> FingerprintPreviewAsync(
            CloudFingerprintRequest request,
            CancellationToken cancellationToken = default)
        {
            Calls.Add(request);
            return Task.FromResult(new CloudFingerprintPreview
            {
                GeneratorVersion = "chromium-fingerprint-sampled-v2",
                FingerprintConfig = Modules(),
            });
        }
    }
}
