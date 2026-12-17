using System;
using System.Collections.Generic;
using System.IO;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace R0Browser;

/// <summary>One kernel that is installed on this machine.</summary>
public sealed class KernelEntry
{
    public KernelEntry(string version, string executable)
    {
        Version = version;
        Executable = executable;
    }

    public string Version { get; }

    public string Executable { get; }

    internal string ArchiveSha256 { get; init; } = string.Empty;

    public override string ToString() => $"{Version} ({Executable})";
}

/// <summary>
/// Which kernel this launcher starts.
///
/// The installed kernels are scanned the way the desktop client scans them, so a
/// kernel the manager installed is found without any further configuration. This
/// lookup is read-only. The SDK can install missing kernels through the CLI.
/// </summary>
public static class Kernel
{
    private static readonly Regex VersionPattern =
        new Regex(@"^\d+\.\d+\.\d+\.\d+$", RegexOptions.CultureInvariant);

    /// <summary>Whether a directory name is a kernel version: four numbers.</summary>
    public static bool IsVersion(string? value) => value != null && VersionPattern.IsMatch(value);

    private static List<int> VersionKey(string value)
    {
        var numbers = new List<int>();
        foreach (string part in (value ?? string.Empty).Split('.'))
        {
            numbers.Add(int.TryParse(part, out int parsed) ? parsed : 0);
        }
        return numbers;
    }

    /// <summary>Newest first.</summary>
    private static int CompareVersions(string left, string right)
    {
        List<int> a = VersionKey(left);
        List<int> b = VersionKey(right);
        int length = Math.Max(a.Count, b.Count);
        for (int index = 0; index < length; index += 1)
        {
            int leftPart = index < a.Count ? a[index] : 0;
            int rightPart = index < b.Count ? b[index] : 0;
            int difference = rightPart - leftPart;
            if (difference != 0) return difference;
        }
        return 0;
    }

    private static List<string> Directories(string parent)
    {
        var names = new List<string>();
        try
        {
            foreach (string entry in Directory.GetDirectories(parent))
            {
                if (File.GetAttributes(entry).HasFlag(FileAttributes.ReparsePoint)) continue;
                names.Add(Path.GetFileName(entry));
            }
            names.Sort(StringComparer.Ordinal);
        }
        catch
        {
            return new List<string>();
        }
        return names;
    }

    // Use a legacy installation without a manifest, but do not silently
    // accept a damaged manifest or a link outside the installation.
    private static string? KernelArchive(string root, string directory, string executable)
    {
        var file = new FileInfo(executable);
        if (!file.Exists || file.Length == 0) return null;
        string current = root;
        foreach (string part in Path.GetRelativePath(root, executable).Split(Path.DirectorySeparatorChar))
        {
            current = Path.Combine(current, part);
            if (File.GetAttributes(current).HasFlag(FileAttributes.ReparsePoint)) return null;
        }
        string marker = Path.Combine(directory, ".r0-kernel.json");
        try
        {
            if (File.GetAttributes(marker).HasFlag(FileAttributes.ReparsePoint)) return null;
        }
        catch (FileNotFoundException) { return string.Empty; }
        using var document = JsonDocument.Parse(File.ReadAllBytes(marker));
        JsonElement manifest = document.RootElement;
        string relative = Path.GetRelativePath(directory, executable).Replace('\\', '/');
        if (manifest.GetProperty("version").GetString() != Path.GetFileName(directory) ||
            manifest.GetProperty("files").GetProperty(relative).GetInt64() != file.Length) return null;
        return manifest.TryGetProperty("sha256", out var hash) ? hash.GetString() : string.Empty;
    }

    /// <summary>Every kernel installed under <paramref name="root"/>.</summary>
    public static List<KernelEntry> InstalledKernels(string? root = null)
    {
        string baseRoot = string.IsNullOrWhiteSpace(root) ? Paths.KernelInstallRoot() : root!;
        var found = new List<KernelEntry>();
        foreach (string channel in Directories(baseRoot))
        {
            if (!channel.StartsWith("chrome_", StringComparison.Ordinal)) continue;
            foreach (string entry in Directories(Path.Combine(baseRoot, channel)))
            {
                if (!IsVersion(entry) || channel != "chrome_" + entry.Split('.')[0]) continue;
                try
                {
                    string directory = Path.Combine(baseRoot, channel, entry);
                    string executable = Paths.KernelExecutablePath(directory);
                    string? digest = KernelArchive(baseRoot, directory, executable);
                    if (digest != null) found.Add(new KernelEntry(entry, executable) { ArchiveSha256 = digest });
                }
                catch
                {
                    continue;
                }
            }
        }
        return found;
    }

    private static KernelEntry? ManagerDefault(List<KernelEntry> installed)
    {
        try
        {
            string data = Paths.DataRoot();
            string root = Paths.KernelInstallRoot();
            string registry = Path.Combine(data, "kernels", "index.json");
            if (!File.Exists(registry)) return null;
            using var document = JsonDocument.Parse(File.ReadAllBytes(registry));
            JsonElement index = document.RootElement;
            string? version = index.GetProperty("current_version").GetString();
            KernelEntry? candidate = installed.Find(item => item.Version == version);
            if (candidate == null) return null;
            JsonElement item = index.GetProperty("installed").GetProperty(candidate.Version);
            if (item.TryGetProperty("external", out var external) && external.GetBoolean()) return null;
            if (item.TryGetProperty("version", out var recorded) && recorded.GetString() != version) return null;
            if (item.TryGetProperty("platform", out var platform) && platform.GetString() != Paths.KernelPlatformId()) return null;
            // The registry may prefer a version, never supply a path to run.
            string relative = Path.GetRelativePath(root, candidate.Executable).Replace('\\', '/');
            if (item.TryGetProperty("path", out var path) && path.GetString()?.Replace('\\', '/') != relative) return null;
            string? digest = item.TryGetProperty("sha256", out var hash) ? hash.GetString() : string.Empty;
            if (digest == null) return null;
            string local = candidate.ArchiveSha256;
            bool matches = string.Equals(local, digest, StringComparison.OrdinalIgnoreCase);
            if (digest.Length > 0 && local.Length > 0 && !matches) return null;
            if (root != Path.Combine(data, "cwd_global") && data == Path.Combine(Paths.RoamingDataRoot(), "r0browser"))
            {
                if (!matches || !Regex.IsMatch(local, @"^[a-fA-F0-9]{64}$")) return null;
            }
            return candidate;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException
            or KeyNotFoundException or InvalidOperationException)
        {
            return null;
        }
    }

    /// <summary>The directory names above a path, nearest first.</summary>
    private static List<string> Parents(string candidate)
    {
        var names = new List<string>();
        string current = Path.GetDirectoryName(candidate) ?? string.Empty;
        for (;;)
        {
            if (current.Length == 0) break;
            names.Add(current);
            string above = Path.GetDirectoryName(current) ?? string.Empty;
            if (above == current) break;
            current = above;
        }
        return names;
    }

    /// <summary>
    /// The kernel this launcher will start.
    ///
    /// Explicit path or version, then Manager's active kernel, then newest installed.
    /// </summary>
    public static KernelEntry Resolve(string? kernel = null, string? version = null)
    {
        if (!string.IsNullOrWhiteSpace(kernel))
        {
            string executable = Path.GetFullPath(Paths.ExpandUser(kernel));
            if (!Paths.IsFile(executable))
            {
                throw new KernelNotFoundException($"指定的内核不存在：{executable}");
            }
            string found = version ?? string.Empty;
            if (found.Length == 0)
            {
                foreach (string parent in Parents(executable))
                {
                    string name = Path.GetFileName(parent);
                    if (VersionPattern.IsMatch(name))
                    {
                        found = name;
                        break;
                    }
                }
            }
            return new KernelEntry(found, executable);
        }

        List<KernelEntry> installed = InstalledKernels();
        if (!string.IsNullOrWhiteSpace(version))
        {
            installed = installed.FindAll((item) => item.Version == version);
        }
        if (installed.Count == 0)
        {
            throw new KernelNotFoundException(
                $"没有找到已安装的内核（{Paths.KernelInstallRoot()}）。" +
                "请先在 R0Browser 管理器里安装内核，或传入 kernel=<内核可执行文件路径>。" +
                "也可运行 r0browser install。");
        }
        if (string.IsNullOrWhiteSpace(version) && ManagerDefault(installed) is { } preferred)
            return preferred;
        installed.Sort((left, right) => CompareVersions(left.Version, right.Version));
        return installed[0];
    }
}
