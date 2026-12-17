using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using Xunit;

namespace R0Browser.Tests;

public class KernelTests : IDisposable
{
    private readonly string _root;
    private readonly string? _previousRoot;
    private readonly string? _previousData;
    private readonly string _older;
    private readonly string _newer;

    public KernelTests()
    {
        _root = Path.Combine(Path.GetTempPath(), "r0-kernels-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(_root);
        _previousRoot = Environment.GetEnvironmentVariable(EnvNames.KernelsDir);
        _previousData = Environment.GetEnvironmentVariable(EnvNames.ManagerData);
        Environment.SetEnvironmentVariable(EnvNames.KernelsDir, _root);
        Environment.SetEnvironmentVariable(EnvNames.ManagerData, Path.Combine(_root, "data"));

        _older = Install("chrome_153", "153.0.7000.0");
        _newer = Install("chrome_154", "154.0.8033.0");
        Install("chrome_154", "not-a-version");
        Directory.CreateDirectory(Path.Combine(_root, "unrelated"));
    }

    public void Dispose()
    {
        Environment.SetEnvironmentVariable(EnvNames.KernelsDir, _previousRoot);
        Environment.SetEnvironmentVariable(EnvNames.ManagerData, _previousData);
        try
        {
            Directory.Delete(_root, true);
        }
        catch
        {
            // A directory that cannot be removed is left behind.
        }
    }

    private string Install(string channel, string version)
    {
        string directory = Path.Combine(_root, channel, version);
        Directory.CreateDirectory(directory);
        string executable = Path.Combine(directory, Paths.KernelExecutableRelative());
        string? parent = Path.GetDirectoryName(executable);
        if (!string.IsNullOrEmpty(parent)) Directory.CreateDirectory(parent);
        File.WriteAllText(executable, "kernel");
        return executable;
    }

    [Fact]
    public void TheInstalledKernelsAreFoundWithTheirVersions()
    {
        List<KernelEntry> found = Kernel.InstalledKernels();
        List<string> versions = found.Select((item) => item.Version).OrderBy((item) => item, StringComparer.Ordinal).ToList();
        Assert.Equal(new List<string> { "153.0.7000.0", "154.0.8033.0" }, versions);
        Assert.Equal(_newer, found.Find((item) => item.Version == "154.0.8033.0")!.Executable);
    }

    [Fact]
    public void TheNewestInstalledKernelIsTheOneThatIsStarted()
    {
        KernelEntry entry = Kernel.Resolve();
        Assert.Equal("154.0.8033.0", entry.Version);
        Assert.Equal(_newer, entry.Executable);
    }

    private string PreferOlder(string? path = null, string? platform = null, string sha = "")
    {
        const string version = "153.0.7000.0";
        string directory = Path.Combine(Paths.DataRoot(), "kernels");
        Directory.CreateDirectory(directory);
        string registry = Path.Combine(directory, "index.json");
        var entry = new {
            version,
            platform = platform ?? Paths.KernelPlatformId(),
            path = path ?? Path.GetRelativePath(_root, _older),
            sha256 = sha,
            external = false,
        };
        File.WriteAllText(registry, JsonSerializer.Serialize(new {
            current_version = version,
            installed = new Dictionary<string, object> { [version] = entry },
        }));
        return registry;
    }

    [Fact]
    public void ManagerSelectionIsReadOnlyAndExplicitOptionsWin()
    {
        string index = PreferOlder();
        string content = File.ReadAllText(index);
        Assert.Equal(_older, Kernel.Resolve().Executable);
        Assert.Equal(_newer, Kernel.Resolve(version: "154.0.8033.0").Executable);
        Assert.Equal(_newer, Kernel.Resolve(kernel: _newer).Executable);
        Assert.Throws<KernelNotFoundException>(() => Kernel.Resolve(version: "151.0.0.0"));
        Assert.Equal(content, File.ReadAllText(index));
        File.Delete(_older);
        Assert.Equal(_newer, Kernel.Resolve().Executable);
    }

    [Fact]
    public void UntrustedIndexCannotRedirectTheLauncher()
    {
        PreferOlder("../external.exe");
        Assert.Equal(_newer, Kernel.Resolve().Executable);
        PreferOlder(platform: "wrong-arch");
        Assert.Equal(_newer, Kernel.Resolve().Executable);
        string index = PreferOlder();
        foreach (string malformed in new[] { "{", "[]", "null", "{\"current_version\":\"153.0.7000.0\"}" })
        {
            File.WriteAllText(index, malformed);
            Assert.Equal(_newer, Kernel.Resolve().Executable);
        }
    }

    [Fact]
    public void ArchiveDigestAndExecutableSizeBindTheSelection()
    {
        string directory = Path.Combine(_root, "chrome_153", "153.0.7000.0");
        string marker = Path.Combine(directory, ".r0-kernel.json");
        string relative = Paths.KernelExecutableRelative().Replace('\\', '/');
        File.WriteAllText(marker, JsonSerializer.Serialize(new {
            version = "153.0.7000.0",
            sha256 = new string('a', 64),
            files = new Dictionary<string, int> { [relative] = 6 },
        }));
        PreferOlder(sha: new string('b', 64));
        Assert.Equal(_newer, Kernel.Resolve().Executable);
        PreferOlder(sha: new string('a', 64));
        Assert.Equal(_older, Kernel.Resolve().Executable);
        File.WriteAllText(_older, "damaged");
        Assert.Equal(_newer, Kernel.Resolve().Executable);
        Assert.Throws<KernelNotFoundException>(() => Kernel.Resolve(version: "153.0.7000.0"));
    }

    [Fact]
    public void BrokenManifestOrMismatchedChannelIsNotAnInstallation()
    {
        Install("chrome_154", "199.0.0.0");
        string directory = Path.Combine(_root, "chrome_154", "154.0.8033.0");
        File.WriteAllText(Path.Combine(directory, ".r0-kernel.json"), "{");
        Assert.Equal(_older, Kernel.Resolve().Executable);
    }

    [Fact]
    public void ANamedVersionIsTheOneThatIsStarted()
    {
        KernelEntry entry = Kernel.Resolve(null, "153.0.7000.0");
        Assert.Equal("153.0.7000.0", entry.Version);
        Assert.Equal(_older, entry.Executable);
        Assert.Throws<KernelNotFoundException>(() => Kernel.Resolve(null, "152.0.0.0"));
    }

    [Fact]
    public void AnExplicitKernelWinsAndTakesItsVersionFromItsFolder()
    {
        KernelEntry older = Kernel.Resolve(_older);
        Assert.Equal("153.0.7000.0", older.Version);
        Assert.Equal(_older, older.Executable);

        KernelEntry named = Kernel.Resolve(_newer, "9.9.9.9");
        Assert.Equal("9.9.9.9", named.Version);
        Assert.Equal(_newer, named.Executable);

        Assert.Throws<KernelNotFoundException>(() =>
            Kernel.Resolve(Path.Combine(_root, "missing", "chrome")));
    }

    [Fact]
    public void AMachineWithoutThatKernelIsToldWhereOneComesFrom()
    {
        string empty = Path.Combine(Path.GetTempPath(), "r0-empty-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(empty);
        Assert.Empty(Kernel.InstalledKernels(empty));
        Exception failure = Assert.Throws<KernelNotFoundException>(() => Kernel.Resolve(null, "1.2.3.4"));
        Assert.Contains("管理器", failure.Message);
        Directory.Delete(empty, true);
    }

    [Fact]
    public void AVersionIsFourNumbers()
    {
        Assert.True(Kernel.IsVersion("154.0.8033.0"));
        Assert.False(Kernel.IsVersion("154.0.8033"));
        Assert.False(Kernel.IsVersion("154.0.8033.0.1"));
        Assert.False(Kernel.IsVersion("not-a-version"));
    }

    [Fact]
    public void TheScanSurvivesADirectoryItCannotRead()
    {
        Assert.Empty(Kernel.InstalledKernels(Path.Combine(_root, "does-not-exist")));
    }
}
