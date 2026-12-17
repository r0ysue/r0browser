// Ported from CloakBrowser (dotnet/src/CloakBrowser/Human/HumanRandom.cs).
// CloakBrowser is MIT licensed: Copyright (c) 2026 CloakHQ.
// Adapted to R0Browser: namespace, C# 10 / net6.0 only, no implicit usings.

using System;
using System.Collections.Generic;
using System.Threading;
using System.Threading.Tasks;

namespace R0Browser.Human;

/// <summary>
/// Random and timing helpers of the humanize layer. Human timings are right-skewed
/// (log-normal), not uniform, which is why most helpers here sample in log space.
/// </summary>
/// <remarks>
/// Uses the thread-safe shared <see cref="System.Random"/> of .NET 6 and later.
/// </remarks>
public static class HumanRandom
{
    private static Random Rng => Random.Shared;

    /// <summary>Random double in [0.0, 1.0).</summary>
    public static double NextDouble() => Rng.NextDouble();

    /// <summary>Random double in [lo, hi] (inclusive); a reversed range is swapped.</summary>
    public static double Rand(double lo, double hi)
    {
        if (hi < lo)
        {
            double swap = lo;
            lo = hi;
            hi = swap;
        }
        return lo + Rng.NextDouble() * (hi - lo);
    }

    /// <summary>Random integer in [lo, hi] inclusive; a reversed range is swapped.</summary>
    public static int RandInt(int lo, int hi)
    {
        if (hi < lo)
        {
            int swap = lo;
            lo = hi;
            hi = swap;
        }
        // Random.Next's upper bound is exclusive: add one for an inclusive range.
        return Rng.Next(lo, hi + 1);
    }

    /// <summary>Random double from a <see cref="Range"/> (min, max), inclusive.</summary>
    public static double RandRange(Range r) => Rand(r.Min, r.Max);

    /// <summary>Random integer from a <see cref="Range"/> (min, max), inclusive.</summary>
    public static int RandIntRange(Range r) => RandInt((int)r.Min, (int)r.Max);

    private const double Z95 = 1.6449; // standard normal 95th percentile

    /// <summary>Standard normal sample (Box-Muller).</summary>
    public static double Gauss()
    {
        double u = 0;
        while (u == 0) u = Rng.NextDouble();
        return Math.Sqrt(-2 * Math.Log(u)) * Math.Cos(2 * Math.PI * Rng.NextDouble());
    }

    /// <summary>
    /// Log-normal sample with <paramref name="r"/> as its ~5th / 95th percentiles, clipped
    /// to [low / 2, high * 2]. Falls back to uniform when a bound is not positive.
    /// </summary>
    public static double RandLog(Range r)
    {
        double lo = r.Min, hi = r.Max;
        if (hi < lo)
        {
            double swap = lo;
            lo = hi;
            hi = swap;
        }
        if (lo <= 0) return Rand(lo, hi);
        if (hi == lo) return lo;
        double mu = (Math.Log(lo) + Math.Log(hi)) / 2;
        double sigma = (Math.Log(hi) - Math.Log(lo)) / (2 * Z95);
        return Math.Min(hi * 2, Math.Max(lo / 2, Math.Exp(mu + sigma * Gauss())));
    }

    /// <summary>Log-normal sample with the given median and log-space sigma.</summary>
    public static double RandLognormal(double median, double sigma)
    {
        if (median <= 0) return 0;
        if (sigma <= 0) return median;
        return median * Math.Exp(sigma * Gauss());
    }

    /// <summary>Return <c>true</c> with the given probability in [0, 1].</summary>
    public static bool Chance(double probability) => Rng.NextDouble() < probability;

    /// <summary>Pick a random character from a non-empty string.</summary>
    public static char Choice(string options)
    {
        if (string.IsNullOrEmpty(options))
            throw new ArgumentException("Cannot choose from an empty string.", nameof(options));
        return options[Rng.Next(options.Length)];
    }

    /// <summary>Pick a random element from a non-empty list.</summary>
    public static T Choice<T>(IReadOnlyList<T> options)
    {
        if (options == null || options.Count == 0)
            throw new ArgumentException("Cannot choose from an empty collection.", nameof(options));
        return options[Rng.Next(options.Count)];
    }

    /// <summary>Block the current thread for <paramref name="ms"/> milliseconds (no-op if &lt;= 0).</summary>
    public static void SleepMs(double ms)
    {
        if (ms > 0)
            Thread.Sleep((int)Math.Round(ms));
    }

    /// <summary>Asynchronously wait for <paramref name="ms"/> milliseconds (no-op if &lt;= 0).</summary>
    public static Task SleepMsAsync(double ms)
    {
        if (ms <= 0)
            return Task.CompletedTask;
        return Task.Delay((int)Math.Round(ms));
    }
}
