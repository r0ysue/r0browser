using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;

namespace R0Browser;

/// <summary>
/// Platform glue: the data roots, the kernel layout and the release catalogue
/// platform id. Every value here has to stay identical to the desktop client
/// (<c>manager/platform_compat.py</c>), because the same kernel installation and
/// the same release catalogue are used by both.
/// </summary>
public static class Paths
{
    public static bool IsWindows => RuntimeInformation.IsOSPlatform(OSPlatform.Windows);

    public static bool IsMacOS => RuntimeInformation.IsOSPlatform(OSPlatform.OSX);

    public static bool IsLinux => RuntimeInformation.IsOSPlatform(OSPlatform.Linux);

    /// <summary>The home directory of the current user.</summary>
    public static string HomeDirectory =>
        Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);

    /// <summary>
    /// Return the release catalogue platform that matches this machine.
    ///
    /// An x86_64 kernel cannot run on an arm64 machine, so every platform asks
    /// for the kernel of its own architecture. The catalogue is filtered on this
    /// value, so a wrong guess would hide every download.
    /// </summary>
    public static string HostPlatformId(string? machine = null)
    {
        string text = (machine ?? RuntimeInformation.ProcessArchitecture.ToString())
            .Trim()
            .ToLowerInvariant();
        bool arm64 = text == "aarch64" || text == "arm64";
        if (IsWindows) return "windows-x64";
        if (IsMacOS) return arm64 ? "macos-arm64" : "macos-x64";
        return arm64 ? "linux-arm64" : "linux-x64";
    }

    /// <summary>The release catalogue platform of this machine.</summary>
    public static string KernelPlatformId() => HostPlatformId();

    /// <summary>The per-user roaming data root of the current platform.</summary>
    public static string RoamingDataRoot()
    {
        if (IsWindows)
        {
            string appData = Environment.GetEnvironmentVariable("APPDATA") ?? string.Empty;
            if (!string.IsNullOrWhiteSpace(appData)) return Path.GetFullPath(appData);
            return Path.GetFullPath(Path.Combine(HomeDirectory, "AppData", "Roaming"));
        }
        if (IsMacOS)
        {
            return Path.GetFullPath(Path.Combine(HomeDirectory, "Library", "Application Support"));
        }
        string xdg = Environment.GetEnvironmentVariable("XDG_DATA_HOME") ?? string.Empty;
        if (!string.IsNullOrWhiteSpace(xdg)) return Path.GetFullPath(xdg);
        return Path.GetFullPath(Path.Combine(HomeDirectory, ".local", "share"));
    }

    /// <summary>The data directory of the desktop client.</summary>
    public static string DataRoot()
    {
        string over = (Environment.GetEnvironmentVariable(EnvNames.ManagerData) ?? string.Empty).Trim();
        if (over.Length > 0) return Path.GetFullPath(over);
        return Path.GetFullPath(Path.Combine(RoamingDataRoot(), "r0browser"));
    }

    /// <summary>The directory the kernels are installed into.</summary>
    public static string KernelInstallRoot()
    {
        string over = (Environment.GetEnvironmentVariable(EnvNames.KernelsDir) ?? string.Empty).Trim();
        if (over.Length > 0) return Path.GetFullPath(over);
        return Path.GetFullPath(Path.Combine(RoamingDataRoot(), "r0browser", "cwd_global"));
    }

    /// <summary>The relative path of the browser binary in a kernel folder.</summary>
    public static string KernelExecutableRelative()
    {
        if (IsWindows) return "chrome.exe";
        if (IsLinux) return "chrome";
        return Path.Combine(
            "Google Chrome for Testing.app",
            "Contents",
            "MacOS",
            "Google Chrome for Testing");
    }

    public static bool IsFile(string candidate)
    {
        try
        {
            return File.Exists(candidate);
        }
        catch
        {
            return false;
        }
    }

    public static bool IsDirectory(string candidate)
    {
        try
        {
            return Directory.Exists(candidate);
        }
        catch
        {
            return false;
        }
    }

    /// <summary>
    /// Return the browser binary inside an installed kernel directory.
    ///
    /// Windows kernels ship a single <c>chrome.exe</c> and Linux kernels a
    /// single <c>chrome</c>. macOS kernels ship an application bundle, so the
    /// executable lives inside it. The canonical layout is used first and
    /// whatever bundle the archive actually contained is accepted as a fallback.
    /// </summary>
    public static string KernelExecutablePath(string directory)
    {
        string canonical = Path.Combine(directory, KernelExecutableRelative());
        if (IsFile(canonical) || IsWindows || IsLinux) return canonical;
        var bundles = new List<string>();
        try
        {
            foreach (string entry in Directory.GetDirectories(directory))
            {
                string name = Path.GetFileName(entry);
                if (name.EndsWith(".app", StringComparison.Ordinal)) bundles.Add(name);
            }
            bundles.Sort(StringComparer.Ordinal);
        }
        catch
        {
            return canonical;
        }
        foreach (string name in bundles)
        {
            string? executable = KernelBundleExecutable(Path.Combine(directory, name));
            if (executable != null) return executable;
        }
        return canonical;
    }

    /// <summary>Return the executable of an application bundle, or null when it has none.</summary>
    public static string? KernelBundleExecutable(string bundle)
    {
        string macOs = Path.Combine(bundle, "Contents", "MacOS");
        var names = new List<string>();
        try
        {
            names.AddRange(Directory.GetFiles(macOs));
        }
        catch
        {
            return null;
        }
        var sorted = new List<string>(names);
        sorted.Sort(StringComparer.Ordinal);
        foreach (string candidate in sorted)
        {
            if (IsFile(candidate)) return candidate;
        }
        return null;
    }

    /// <summary>Expand a leading <c>~</c> the way a shell would.</summary>
    public static string ExpandUser(string? value)
    {
        string text = value ?? string.Empty;
        if (text == "~") return HomeDirectory;
        if (text.StartsWith("~/", StringComparison.Ordinal) ||
            text.StartsWith("~\\", StringComparison.Ordinal))
        {
            return Path.Combine(HomeDirectory, text.Substring(2));
        }
        return text;
    }
}
