using System;

namespace R0Browser;

/// <summary>
/// The errors this launcher raises. Every one of them is an
/// <see cref="R0BrowserException"/>, so a caller can catch the whole family
/// with one <c>catch</c>.
/// </summary>
public class R0BrowserException : Exception
{
    public R0BrowserException(string message)
        : base(message)
    {
    }

    public R0BrowserException(string message, Exception inner)
        : base(message, inner)
    {
    }
}

/// <summary>No usable kernel binary was found.</summary>
public sealed class KernelNotFoundException : R0BrowserException
{
    public KernelNotFoundException(string message)
        : base(message)
    {
    }
}

/// <summary>No API key could be resolved. Without one the kernel loads no fingerprint.</summary>
public sealed class ApiKeyException : R0BrowserException
{
    public ApiKeyException(string message)
        : base(message)
    {
    }
}

/// <summary>No fingerprint configuration could be resolved or built.</summary>
public sealed class FingerprintException : R0BrowserException
{
    public FingerprintException(string message)
        : base(message)
    {
    }
}

/// <summary>The kernel did not start or did not open its DevTools endpoint.</summary>
public sealed class LaunchException : R0BrowserException
{
    public LaunchException(string message)
        : base(message)
    {
    }
}

/// <summary>The chain of proxies could not be built or used.</summary>
public sealed class ProxyChainException : R0BrowserException
{
    public ProxyChainException(string message)
        : base(message)
    {
    }

    public ProxyChainException(string message, Exception inner)
        : base(message, inner)
    {
    }
}

/// <summary>The cloud service refused a request or could not be reached.</summary>
public sealed class CloudException : R0BrowserException
{
    public CloudException(string message, int? status = null)
        : base(message)
    {
        Status = status;
    }

    /// <summary>The HTTP status of the answer, when the service answered at all.</summary>
    public int? Status { get; }
}
