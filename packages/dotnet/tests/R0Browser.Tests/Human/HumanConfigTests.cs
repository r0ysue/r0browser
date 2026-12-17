using System;
using System.Collections.Generic;
using R0Browser.Human;
using Xunit;

namespace R0Browser.Tests;

public class HumanConfigTests
{
    [Fact]
    public void TheDefaultPresetIsTheEverydayHuman()
    {
        HumanConfig cfg = HumanConfigFactory.Resolve();

        Assert.Equal(150, cfg.TypingDelay);
        Assert.Equal(0.04, cfg.MistypeChance);
        Assert.False(cfg.IdleBetweenActions);
        Assert.Equal(300, cfg.TypingPauseRange.Min);
        Assert.Equal(1000, cfg.TypingPauseRange.Max);
    }

    [Fact]
    public void TheCarefulPresetIsSlowerAndDriftsBetweenActions()
    {
        HumanConfig normal = HumanConfigFactory.Resolve(HumanPreset.Default);
        HumanConfig careful = HumanConfigFactory.Resolve(HumanPreset.Careful);

        Assert.True(careful.TypingDelay > normal.TypingDelay);
        Assert.True(careful.MouseTimeBase > normal.MouseTimeBase);
        Assert.True(careful.MouseTimePerBit > normal.MouseTimePerBit);
        Assert.True(careful.IdleBetweenActions);
        Assert.False(normal.IdleBetweenActions);
    }

    [Fact]
    public void AnUnknownPresetIsRefused()
    {
        Assert.Equal(HumanPreset.Default, HumanConfigFactory.ParsePreset(null));
        Assert.Equal(HumanPreset.Default, HumanConfigFactory.ParsePreset("DEFAULT"));
        Assert.Equal(HumanPreset.Careful, HumanConfigFactory.ParsePreset("Careful"));
        Assert.Throws<ArgumentException>(() => HumanConfigFactory.ParsePreset("fast"));
    }

    [Fact]
    public void OverridesMergeOnTopOfThePresetWithoutTouchingIt()
    {
        HumanConfig baseCfg = HumanConfigFactory.Resolve(HumanPreset.Careful);

        HumanConfig merged = baseCfg.With(new Dictionary<string, object>
        {
            ["typing_delay"] = 90,
            ["MistypeChance"] = 0.0,
            ["KeyHold"] = new[] { 10.0, 20.0 },
            ["IdleBetweenActions"] = "false",
        });

        Assert.Equal(90, merged.TypingDelay);
        Assert.Equal(0.0, merged.MistypeChance);
        Assert.Equal(10, merged.KeyHold.Min);
        Assert.Equal(20, merged.KeyHold.Max);
        Assert.False(merged.IdleBetweenActions);

        // The base config is never mutated.
        Assert.Equal(210, baseCfg.TypingDelay);
        Assert.Equal(0.05, baseCfg.MistypeChance);
        Assert.Equal(70, baseCfg.KeyHold.Min);
        Assert.True(baseCfg.IdleBetweenActions);
    }

    [Fact]
    public void AKeyThatNamesNothingIsIgnoredAndANullValueRestoresTheDefault()
    {
        HumanConfig baseCfg = HumanConfigFactory.Resolve();

        HumanConfig merged = baseCfg.With(new Dictionary<string, object>
        {
            ["typing_delay"] = 999,
            ["a_key_removed_from_another_version"] = 1,
            ["MistypeChance"] = null!,
        });

        Assert.Equal(999, merged.TypingDelay);
        // The removed key of another version must not stop the rest from loading.
        Assert.Equal(0.04, merged.MistypeChance);
    }

    [Fact]
    public void AValueThatCannotBeCoercedLeavesThePropertyAsItWas()
    {
        HumanConfig baseCfg = HumanConfigFactory.Resolve();

        HumanConfig merged = baseCfg.With(new Dictionary<string, object>
        {
            ["KeyHold"] = "not a range",
            ["TypingDelay"] = "also not a number",
        });

        Assert.Equal(60, merged.KeyHold.Min);
        Assert.Equal(175, merged.KeyHold.Max);
        Assert.Equal(150, merged.TypingDelay);
    }

    [Fact]
    public void ARangeCanBeWrittenAsATupleOrAList()
    {
        HumanConfig merged = new HumanConfig().With(new Dictionary<string, object>
        {
            ["ScrollPauseFast"] = (5.0, 9.0),
            ["ScrollPauseSlow"] = new List<object> { 20, 40 },
        });

        Assert.Equal(5, merged.ScrollPauseFast.Min);
        Assert.Equal(9, merged.ScrollPauseFast.Max);
        Assert.Equal(20, merged.ScrollPauseSlow.Min);
        Assert.Equal(40, merged.ScrollPauseSlow.Max);
    }

    [Fact]
    public void WithoutOverridesAConfigIsCopied()
    {
        HumanConfig baseCfg = HumanConfigFactory.Resolve();

        HumanConfig copy = baseCfg.With(null);
        copy.TypingDelay = 1;

        Assert.NotSame(baseCfg, copy);
        Assert.Equal(150, baseCfg.TypingDelay);
    }
}
