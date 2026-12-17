using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;

namespace R0Browser;

/// <summary>What a sampled fingerprint is asked for.</summary>
public sealed class CloudFingerprintRequest
{
    /// <summary>The platform the fingerprint is sampled for: windows or macos.</summary>
    public string Platform { get; set; } = "windows";

    /// <summary>The kernel version the fingerprint has to fit.</summary>
    public string KernelVersion { get; set; } = string.Empty;

    /// <summary>The master seed. The same seed always gives the same fingerprint.</summary>
    public string Fingerprint { get; set; } = string.Empty;

    public string Timezone { get; set; } = string.Empty;

    public string Language { get; set; } = string.Empty;

    public string FingerprintTemplateId { get; set; } = string.Empty;
}

/// <summary>
/// A sampled fingerprint.
///
/// The request carries no profile, so nothing is reserved and no room of the
/// account is used. The answer is the fingerprint a reservation would have given
/// for the same seed.
/// </summary>
public sealed class CloudFingerprintPreview
{
    public int ConfigSchema { get; set; } = 2;

    public string GeneratorVersion { get; set; } = string.Empty;

    public string CatalogVersion { get; set; } = string.Empty;

    public string MasterSeed { get; set; } = string.Empty;

    public string FingerprintTemplateId { get; set; } = string.Empty;

    /// <summary>The modules the kernel reads, or null when the service gave none.</summary>
    public JsonObject? FingerprintConfig { get; set; }
}

/// <summary>
/// What a launch needs from a cloud account: the default API key and a sampled
/// fingerprint. A machine without an account implements nothing of it and passes
/// an explicit fingerprint instead.
/// </summary>
public interface ICloudAccount
{
    /// <summary>Whether this account holds a session.</summary>
    bool Authenticated { get; }

    /// <summary>The default API key of the account: what the kernel needs to load modules.</summary>
    Task<string> BrowserApiKeyAsync(CancellationToken cancellationToken = default);

    /// <summary>Build a sampled fingerprint without reserving anything.</summary>
    Task<CloudFingerprintPreview> FingerprintPreviewAsync(
        CloudFingerprintRequest request,
        CancellationToken cancellationToken = default);
}
