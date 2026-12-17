// Ported from CloakBrowser (dotnet/src/CloakBrowser/Human/HumanConfig.cs).
// CloakBrowser is MIT licensed: Copyright (c) 2026 CloakHQ.
// Adapted to R0Browser: namespace, C# 10 / net6.0 only, no implicit usings.

// The range operator (`..`) and index-from-end (`^`) are avoided on purpose in
// this namespace: `Range` below shadows System.Range for every file of the
// humanize layer.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Reflection;

namespace R0Browser.Human;

/// <summary>A (min, max) inclusive numeric range.</summary>
public readonly record struct Range(double Min, double Max)
{
    /// <summary>A range written as a tuple.</summary>
    public static implicit operator Range((double Min, double Max) t) => new Range(t.Min, t.Max);
}

/// <summary>Behavior preset names of the humanize layer.</summary>
public enum HumanPreset
{
    /// <summary>The everyday human: the timings of the 136M Keystrokes study.</summary>
    Default,

    /// <summary>Slower typing, longer aiming, idle drifting between actions.</summary>
    Careful,
}

/// <summary>
/// Every tunable parameter of the humanize layer. Property names are PascalCase;
/// <see cref="HumanConfigExtensions.With"/> also accepts the snake_case keys of the
/// Python original.
/// </summary>
public sealed class HumanConfig
{
    // Keyboard. Defaults follow the 136M Keystrokes study (Dhakal et al., CHI 2018):
    // keys are held ~100 ms, ~150 ms pass between key presses, and the next key is
    // often pressed before the previous one is released.
    //
    // TypingDelay: median time from one key press to the next (ms); the gap is
    // log-normal and depends on the letters (other hand: faster, same finger:
    // slower, after a space: slower).
    public double TypingDelay { get; set; } = 150;

    /// <summary>How much the gap varies (ms); 0 = always exactly <see cref="TypingDelay"/>.</summary>
    public double TypingDelaySpread { get; set; } = 70;

    /// <summary>Chance of a thinking pause before a word (a tenth of it inside a word).</summary>
    public double TypingPauseChance { get; set; } = 0.15;

    public Range TypingPauseRange { get; set; } = new Range(300, 1000);

    /// <summary>Shift press -&gt; letter press (ms, log-normal: ~5th..95th percentile).</summary>
    public Range ShiftDownDelay { get; set; } = new Range(60, 220);

    /// <summary>Shift release relative to the letter release (ms). Negative = Shift goes
    /// up first, which is what people usually do.</summary>
    public Range ShiftUpDelay { get; set; } = new Range(-60, 30);

    /// <summary>How long a key is held down (ms, log-normal: ~5th..95th percentile).</summary>
    public Range KeyHold { get; set; } = new Range(60, 175);

    // Mistype (typo simulation): chance per letter / digit.
    public double MistypeChance { get; set; } = 0.04;

    public Range MistypeDelayNotice { get; set; } = new Range(100, 300);

    public Range MistypeDelayCorrect { get; set; } = new Range(50, 150);

    public Range FieldSwitchDelay { get; set; } = new Range(800, 1500);

    // Mouse - movement. A move lasts (Fitts' law, log-normal spread)
    //   median = MouseTimeBase + MouseTimePerBit * log2(1 + distance / 8) ms;
    // the speed peaks early (a fast main stroke, then a slow approach) and pointer
    // events go out at ~60 Hz.
    public double MouseTimeBase { get; set; } = 160;

    public double MouseTimePerBit { get; set; } = 75;

    public double MouseTimeSpread { get; set; } = 0.3;

    /// <summary>Fewest pointer events per stroke.</summary>
    public int MouseMinSteps { get; set; } = 2;

    /// <summary>Most pointer events per stroke.</summary>
    public int MouseMaxSteps { get; set; } = 200;

    /// <summary>Smooth sideways drift (px).</summary>
    public double MouseWobbleMax { get; set; } = 1.5;

    /// <summary>Chance that the main stroke lands a little off and a short corrective
    /// stroke finishes the move.</summary>
    public double MouseOvershootChance { get; set; } = 0.35;

    public Range MouseOvershootPx { get; set; } = new Range(2, 6);

    // Mouse - clicks
    public Range ClickAimDelayInput { get; set; } = new Range(60, 140);

    public Range ClickAimDelayButton { get; set; } = new Range(80, 200);

    public Range ClickHoldInput { get; set; } = new Range(40, 100);

    public Range ClickHoldButton { get; set; } = new Range(60, 150);

    public Range ClickInputXRange { get; set; } = new Range(0.05, 0.30);

    // Mouse - idle
    public double IdleDriftPx { get; set; } = 3;

    public Range IdlePauseRange { get; set; } = new Range(300, 1000);

    // Scroll. The wheel turns in whole notches: one wheel event per notch of
    // ScrollNotchPx CSS pixels, so deltaY and wheelDeltaY agree the way they do for
    // a real mouse wheel. 0 = what Chrome uses on the persona's platform
    // (100 on Windows, 40 on macOS, 120 on Linux).
    public double ScrollNotchPx { get; set; } = 0;

    public Range ScrollPauseFast { get; set; } = new Range(30, 80);

    public Range ScrollPauseSlow { get; set; } = new Range(80, 200);

    public Range ScrollAccelSteps { get; set; } = new Range(2, 3);

    public Range ScrollDecelSteps { get; set; } = new Range(2, 3);

    public double ScrollOvershootChance { get; set; } = 0.1;

    public Range ScrollOvershootPx { get; set; } = new Range(50, 150);

    public Range ScrollSettleDelay { get; set; } = new Range(300, 600);

    public Range ScrollTargetZone { get; set; } = new Range(0.20, 0.80);

    public Range ScrollPreMoveDelay { get; set; } = new Range(100, 300);

    // Initial cursor position (as if coming from the address bar area)
    public Range InitialCursorX { get; set; } = new Range(400, 700);

    public Range InitialCursorY { get; set; } = new Range(45, 60);

    // Idle micro-movements between actions (opt-in, adds latency)
    public bool IdleBetweenActions { get; set; } = false;

    public Range IdleBetweenDuration { get; set; } = new Range(0.3, 0.8);

    /// <summary>A shallow copy of this config.</summary>
    public HumanConfig Clone() => (HumanConfig)MemberwiseClone();
}

/// <summary>Resolution of presets and overrides into a full <see cref="HumanConfig"/>.</summary>
public static class HumanConfigFactory
{
    private static HumanConfig CarefulConfig() => new HumanConfig
    {
        // Keyboard - slower typing
        TypingDelay = 210,
        TypingDelaySpread = 100,
        TypingPauseChance = 0.25,
        TypingPauseRange = new Range(500, 1200),
        ShiftDownDelay = new Range(80, 260),
        ShiftUpDelay = new Range(-50, 40),
        KeyHold = new Range(70, 190),
        FieldSwitchDelay = new Range(1000, 2000),
        MistypeChance = 0.05,
        // Mouse - slower, more precise
        MouseTimeBase = 220,
        MouseTimePerBit = 95,
        MouseOvershootChance = 0.45,
        MouseOvershootPx = new Range(2, 5),
        // Mouse - clicks (longer aiming and holding)
        ClickAimDelayInput = new Range(80, 180),
        ClickAimDelayButton = new Range(120, 280),
        ClickHoldInput = new Range(60, 140),
        ClickHoldButton = new Range(80, 200),
        // Scroll - slower
        ScrollPauseFast = new Range(100, 200),
        ScrollPauseSlow = new Range(250, 600),
        ScrollSettleDelay = new Range(400, 800),
        ScrollPreMoveDelay = new Range(150, 400),
        // Idle between actions enabled for the careful preset
        IdleBetweenActions = true,
        IdleBetweenDuration = new Range(0.4, 1.0),
    };

    /// <summary>Resolve a preset plus optional overrides into a full config.</summary>
    public static HumanConfig Resolve(
        HumanPreset preset = HumanPreset.Default,
        IReadOnlyDictionary<string, object>? overrides = null)
    {
        HumanConfig baseCfg = preset switch
        {
            HumanPreset.Default => new HumanConfig(),
            HumanPreset.Careful => CarefulConfig(),
            _ => throw new ArgumentException($"Unknown humanize preset {preset}."),
        };
        return overrides == null || overrides.Count == 0 ? baseCfg : baseCfg.With(overrides);
    }

    /// <summary>Parse a preset name (<c>default</c> / <c>careful</c>), case-insensitive.</summary>
    public static HumanPreset ParsePreset(string? preset) => (preset ?? "default").ToLowerInvariant() switch
    {
        "default" => HumanPreset.Default,
        "careful" => HumanPreset.Careful,
        _ => throw new ArgumentException(
            $"Unknown humanize preset '{preset}'. Valid presets: careful, default"),
    };
}

/// <summary>Merging of override dictionaries onto a <see cref="HumanConfig"/>.</summary>
public static class HumanConfigExtensions
{
    /// <summary>
    /// Merge overrides (PascalCase or snake_case keys) on top of <paramref name="baseCfg"/>
    /// and return a new config; the base is never mutated.
    ///
    /// Removed keys: an override whose value is <c>null</c> removes the override again and
    /// restores the built-in default of that property, and a key that names no property of
    /// this version (a key removed from the config, or a typo) is ignored instead of thrown,
    /// so a config written for another version of the layer still loads.
    /// </summary>
    public static HumanConfig With(this HumanConfig baseCfg, IReadOnlyDictionary<string, object>? overrides)
    {
        if (overrides == null || overrides.Count == 0) return baseCfg.Clone();

        HumanConfig result = baseCfg.Clone();
        HumanConfig defaults = new HumanConfig();
        foreach (KeyValuePair<string, object> entry in overrides)
        {
            PropertyInfo? prop = ResolveProperty(entry.Key);
            if (prop == null) continue; // unknown / removed key: ignored
            try
            {
                prop.SetValue(
                    result,
                    entry.Value == null ? prop.GetValue(defaults) : Coerce(entry.Value, prop.PropertyType));
            }
            catch (Exception)
            {
                // A value that cannot be coerced leaves the property as it was.
            }
        }
        return result;
    }

    private static PropertyInfo? ResolveProperty(string key)
    {
        string pascal = SnakeToPascal(key);
        return typeof(HumanConfig).GetProperty(
            pascal,
            BindingFlags.Public | BindingFlags.Instance);
    }

    private static string SnakeToPascal(string key)
    {
        if (!key.Contains('_'))
        {
            // Already PascalCase (or a single word): normalise the first character.
            return key.Length == 0 ? key : char.ToUpperInvariant(key[0]) + key.Substring(1);
        }
        string[] parts = key.Split('_', StringSplitOptions.RemoveEmptyEntries);
        return string.Concat(parts.Select(p => char.ToUpperInvariant(p[0]) + p.Substring(1)));
    }

    private static object Coerce(object value, Type target)
    {
        if (target == typeof(Range))
        {
            switch (value)
            {
                case Range r:
                    return r;
                case ValueTuple<double, double> vt:
                    return new Range(vt.Item1, vt.Item2);
                case IEnumerable<object> seq:
                {
                    object[] arr = seq.ToArray();
                    if (arr.Length >= 2)
                        return new Range(Convert.ToDouble(arr[0], CultureInfo.InvariantCulture), Convert.ToDouble(arr[1], CultureInfo.InvariantCulture));
                    break;
                }
                case IEnumerable en when !(en is string):
                {
                    object[] list = en.Cast<object>().ToArray();
                    if (list.Length >= 2)
                        return new Range(Convert.ToDouble(list[0], CultureInfo.InvariantCulture), Convert.ToDouble(list[1], CultureInfo.InvariantCulture));
                    break;
                }
            }
            throw new InvalidCastException("Cannot convert value to Range");
        }
        if (target == typeof(bool)) return Convert.ToBoolean(value, CultureInfo.InvariantCulture);
        if (target == typeof(int)) return Convert.ToInt32(value, CultureInfo.InvariantCulture);
        if (target == typeof(double)) return Convert.ToDouble(value, CultureInfo.InvariantCulture);
        return value;
    }
}
