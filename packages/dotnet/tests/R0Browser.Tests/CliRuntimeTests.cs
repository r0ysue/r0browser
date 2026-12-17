using System;
using System.IO;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Xunit;

namespace R0Browser.Tests;

public class CliRuntimeTests
{
    [Fact]
    public async Task ReusesSetupAndRepairsTheSharedCache()
    {
        string? zip = Environment.GetEnvironmentVariable("R0_TEST_CLI_ZIP");
        if (!OperatingSystem.IsWindows() || string.IsNullOrEmpty(zip)) return;
        string? previous = Environment.GetEnvironmentVariable("R0_CLI");
        string? local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        string? archive = Environment.GetEnvironmentVariable("R0_CLI_ARCHIVE");
        string root = Path.Combine(Path.GetTempPath(), "r0-net-" + Path.GetRandomFileName());
        Directory.CreateDirectory(root);
        try
        {
            Environment.SetEnvironmentVariable("R0_CLI", null);
            Environment.SetEnvironmentVariable("LOCALAPPDATA", root);
            Environment.SetEnvironmentVariable("R0_CLI_ARCHIVE", zip);
            using var pin = typeof(CliRuntime).Assembly.GetManifestResourceStream("windows-runtime.json")!;
            using var meta = await JsonDocument.ParseAsync(pin);
            string hash = meta.RootElement.GetProperty("sha256").GetString()!;
            string directory = Path.Combine(root, "R0Browser", "cli", hash[..32]);
            string cached = Path.Combine(directory, "r0browser.exe");
            Assert.Equal(cached, await CliRuntime.GetPathAsync(default));
            await File.WriteAllTextAsync(cached, "broken");
            Assert.Equal(cached, await CliRuntime.GetPathAsync(default));
            Environment.SetEnvironmentVariable("R0_CLI_ARCHIVE", Path.Combine(root, "missing.zip"));
            Assert.Equal(cached, await CliRuntime.GetPathAsync(default));
            string setup = Path.Combine(root, "Programs", "R0Browser CLI");
            Directory.CreateDirectory(Path.GetDirectoryName(setup)!);
            Directory.Move(directory, setup);
            Assert.Equal(Path.Combine(setup, "r0browser.exe"), await CliRuntime.GetPathAsync(default));
            await File.WriteAllTextAsync(Path.Combine(setup, "_internal", "VERSION"), "old");
            await Assert.ThrowsAsync<FileNotFoundException>(() => CliRuntime.GetPathAsync(default));
        }
        finally
        {
            Environment.SetEnvironmentVariable("R0_CLI", previous);
            Environment.SetEnvironmentVariable("LOCALAPPDATA", local);
            Environment.SetEnvironmentVariable("R0_CLI_ARCHIVE", archive);
            Directory.Delete(root, true);
        }
    }

    [Fact]
    public async Task RejectsRelativeExecutableOverride()
    {
        string? previous = Environment.GetEnvironmentVariable("R0_CLI");
        try
        {
            Environment.SetEnvironmentVariable("R0_CLI", "cli.exe");
            await Assert.ThrowsAsync<KernelNotFoundException>(
                () => CliRuntime.GetPathAsync(CancellationToken.None));
        }
        finally { Environment.SetEnvironmentVariable("R0_CLI", previous); }
    }

    [Fact]
    public async Task WindowsArchiveMustMatchTheBundledDigest()
    {
        if (!OperatingSystem.IsWindows()) return;
        string? previous = Environment.GetEnvironmentVariable("R0_CLI");
        string? local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        string? archive = Environment.GetEnvironmentVariable("R0_CLI_ARCHIVE");
        string empty = Path.GetTempFileName();
        try
        {
            Environment.SetEnvironmentVariable("R0_CLI", null);
            Environment.SetEnvironmentVariable("LOCALAPPDATA", empty + "-unused");
            Environment.SetEnvironmentVariable("R0_CLI_ARCHIVE", empty);
            var exception = await Assert.ThrowsAsync<KernelNotFoundException>(
                () => CliRuntime.GetPathAsync(CancellationToken.None));
            Assert.Contains("SHA-256", exception.Message);
        }
        finally
        {
            Environment.SetEnvironmentVariable("R0_CLI", previous);
            Environment.SetEnvironmentVariable("LOCALAPPDATA", local);
            Environment.SetEnvironmentVariable("R0_CLI_ARCHIVE", archive);
            File.Delete(empty);
        }
    }
}
