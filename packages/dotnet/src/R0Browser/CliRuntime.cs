using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace R0Browser;

/// <summary>Share the pinned Windows runtime and kernel installer with the Node SDK.</summary>
internal static class CliRuntime
{
    private static readonly HttpClient Http = new(new HttpClientHandler { AllowAutoRedirect = false })
    {
        Timeout = TimeSpan.FromMinutes(3),
        MaxResponseContentBufferSize = 128 * 1024 * 1024,
    };

    private static async Task<bool> MatchesRuntimeAsync(string directory, JsonElement checks, CancellationToken token)
    {
        using var sha = SHA256.Create();
        foreach (JsonProperty check in checks.EnumerateObject())
        {
            string path = Path.Combine(directory, check.Name);
            if (!File.Exists(path)) return false;
            try
            {
                await using var stream = File.OpenRead(path);
                string digest = Convert.ToHexString(await sha.ComputeHashAsync(stream, token));
                if (!string.Equals(digest, check.Value.GetString(), StringComparison.OrdinalIgnoreCase))
                    return false;
            }
            catch (Exception ex) when (ex is FileNotFoundException or DirectoryNotFoundException)
            {
                return false;
            }
        }
        return true;
    }

    private static Uri ArchiveUrl(string file)
    {
        string? url = Environment.GetEnvironmentVariable("R0_CLI_BASE_URL");
        if (string.IsNullOrEmpty(url)) url = CloudAccount.GlobalRegion()
            ? "https://download.r0browser.dev/cli-packages/"
            : "https://www.r0browser.com/cli-packages/";
        if (!Uri.TryCreate(url.TrimEnd('/') + "/", UriKind.Absolute, out Uri? origin) ||
            !(origin.Scheme == Uri.UriSchemeHttps ||
              (origin.Scheme == Uri.UriSchemeHttp && origin.IsLoopback)) ||
            origin.UserInfo.Length != 0 || origin.Query.Length != 0 || origin.Fragment.Length != 0)
            throw new KernelNotFoundException("R0_CLI_BASE_URL must be an HTTPS directory or local HTTP directory.");
        return new Uri(origin, file);
    }

    internal static async Task<string> GetPathAsync(CancellationToken token)
    {
        string? cli = Environment.GetEnvironmentVariable("R0_CLI");
        if (!string.IsNullOrEmpty(cli))
        {
            if (!Path.IsPathFullyQualified(cli) || !File.Exists(cli))
                throw new KernelNotFoundException("Set R0_CLI to the absolute path of the CLI executable.");
            return cli;
        }
        if (!OperatingSystem.IsWindows() || RuntimeInformation.ProcessArchitecture != Architecture.X64)
            throw new KernelNotFoundException("Run r0browser install first or set R0_CLI to the CLI executable.");

        using Stream pin = typeof(CliRuntime).Assembly.GetManifestResourceStream("windows-runtime.json")!;
        using JsonDocument meta = await JsonDocument.ParseAsync(pin, cancellationToken: token);
        string hash = meta.RootElement.GetProperty("sha256").GetString()!;
        string file = meta.RootElement.GetProperty("file").GetString()!;
        string local = Environment.GetEnvironmentVariable("LOCALAPPDATA")
            ?? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        JsonElement checks = meta.RootElement.GetProperty("checks");
        string installed = Path.Combine(local, "Programs", "R0Browser CLI");
        if (await MatchesRuntimeAsync(installed, checks, token))
            return Path.Combine(installed, "r0browser.exe");
        string root = Path.Combine(local, "R0Browser", "cli");
        // Keep DLL paths below MAX_PATH on installations with long profile names.
        // Both SDKs verify the full digest before extracting into this cache.
        string destination = Path.Combine(root, hash[..32]);
        string exe = Path.Combine(destination, "r0browser.exe");
        if (await MatchesRuntimeAsync(destination, checks, token)) return exe;

        string? archive = Environment.GetEnvironmentVariable("R0_CLI_ARCHIVE");
        byte[] bytes = string.IsNullOrEmpty(archive)
            ? await Http.GetByteArrayAsync(ArchiveUrl(file), token)
            : await File.ReadAllBytesAsync(archive, token);
        if (!string.Equals(Convert.ToHexString(SHA256.HashData(bytes)), hash, StringComparison.OrdinalIgnoreCase))
            throw new KernelNotFoundException("Windows CLI SHA-256 mismatch. Check the download or upgrade the SDK.");

        Directory.CreateDirectory(root);
        await using var lease = await LockAsync(destination + ".lock", token);
        if (await MatchesRuntimeAsync(destination, checks, token)) return exe;
        string staging = Path.Combine(root, "install-" + Guid.NewGuid().ToString("N")[..12]);
        string payload = Path.Combine(staging, "payload");
        try
        {
            using var zip = new ZipArchive(new MemoryStream(bytes));
            zip.ExtractToDirectory(payload);
            if (!await MatchesRuntimeAsync(payload, checks, token))
                throw new KernelNotFoundException("Incomplete Windows CLI.");
            for (int attempt = 0; ; attempt++)
            {
                try
                {
                    if (Directory.Exists(destination))
                    {
                        if (await MatchesRuntimeAsync(destination, checks, token)) break;
                        Directory.Move(destination, Path.Combine(staging, "old"));
                    }
                    Directory.Move(payload, destination);
                    break;
                }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
                {
                    if (await MatchesRuntimeAsync(destination, checks, token)) break;
                    if (attempt >= 10) throw;
                    await Task.Delay(100 * (attempt + 1), token);
                }
            }
        }
        finally
        {
            if (Directory.Exists(staging)) Directory.Delete(staging, recursive: true);
        }
        return exe;
    }

    private static async Task<FileStream> LockAsync(string path, CancellationToken token)
    {
        for (int attempt = 0; ; attempt++)
        {
            token.ThrowIfCancellationRequested();
            try { return File.Open(path, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None); }
            catch (IOException) when (attempt < 300) { await Task.Delay(100, token); }
        }
    }

    internal static async Task InstallAsync(string? version, CancellationToken token)
    {
        string region = CloudAccount.GlobalRegion() ? "global" : "cn";
        var start = new ProcessStartInfo(await GetPathAsync(token))
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = System.Text.Encoding.UTF8,
            StandardErrorEncoding = System.Text.Encoding.UTF8,
            ArgumentList = { "--json", "install", "--no-activate" },
        };
        start.Environment["R0_REGION"] = region;
        if (!string.IsNullOrEmpty(version))
        {
            start.ArgumentList.Add("--version");
            start.ArgumentList.Add(version);
        }
        using var process = Process.Start(start) ?? throw new KernelNotFoundException("CLI start failed.");
        Task<string> output = process.StandardOutput.ReadToEndAsync();
        Task<string> errors = process.StandardError.ReadToEndAsync();
        await process.WaitForExitAsync(token);
        if (process.ExitCode != 0)
            throw new KernelNotFoundException("Kernel installation failed. " + await errors);
        using JsonDocument result = JsonDocument.Parse(await output);
        if (result.RootElement.GetProperty("status").GetString() != "completed")
            throw new KernelNotFoundException("Kernel installation did not finish.");
    }
}
