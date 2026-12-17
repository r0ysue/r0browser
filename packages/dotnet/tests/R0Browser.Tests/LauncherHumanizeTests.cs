using System;
using System.Collections.Generic;
using Microsoft.Playwright;
using R0Browser.Human;
using R0Browser.Wrappers;
using Xunit;

namespace R0Browser.Tests;

/// <summary>
/// The humanize layer as a launch asks for it: the options, the way they resolve
/// into a configuration, and the browser a launch hands out. No kernel is started.
/// </summary>
public class LauncherHumanizeTests
{
    [Fact]
    public void TheHumanizeLayerIsOffByDefault()
    {
        var settings = new LaunchOptions();

        Assert.False(settings.Humanize);
        Assert.Equal(HumanPreset.Default, settings.HumanPreset);
        Assert.Null(settings.HumanConfig);
        Assert.Null(settings.HumanConfigOverrides);
    }

    [Fact]
    public void TheDefaultPresetIsTheEverydayHuman()
    {
        HumanConfig cfg = Launcher.ResolveHumanConfig(new LaunchOptions { Humanize = true });

        Assert.Equal(150d, cfg.TypingDelay);
        Assert.False(cfg.IdleBetweenActions);
    }

    [Fact]
    public void APresetAndItsOverridesResolveIntoOneConfig()
    {
        HumanConfig cfg = Launcher.ResolveHumanConfig(new LaunchOptions
        {
            Humanize = true,
            HumanPreset = HumanPreset.Careful,
            HumanConfigOverrides = new Dictionary<string, object>
            {
                ["typing_delay"] = 200,             // snake_case, as in the Python original
                ["IdleBetweenActions"] = false,     // PascalCase, as in this package
            },
        });

        Assert.Equal(200d, cfg.TypingDelay);
        Assert.False(cfg.IdleBetweenActions);       // the override beats the preset
        Assert.Equal(220d, cfg.MouseTimeBase);      // the rest stays that of the preset
    }

    [Fact]
    public void AnOverrideKeyOfAnotherVersionIsIgnored()
    {
        HumanConfig cfg = Launcher.ResolveHumanConfig(new LaunchOptions
        {
            HumanConfigOverrides = new Dictionary<string, object> { ["no_such_setting"] = 1 },
        });

        Assert.Equal(150d, cfg.TypingDelay);
    }

    [Fact]
    public void AReadyConfigWinsOverPresetAndOverrides()
    {
        var ready = new HumanConfig { TypingDelay = 111 };

        HumanConfig cfg = Launcher.ResolveHumanConfig(new LaunchOptions
        {
            HumanPreset = HumanPreset.Careful,
            HumanConfig = ready,
            HumanConfigOverrides = new Dictionary<string, object> { ["typing_delay"] = 200 },
        });

        Assert.Same(ready, cfg);
    }

    [Fact]
    public void AnUnknownPresetNameIsRefused()
    {
        Assert.Throws<ArgumentException>(() => HumanConfigFactory.ParsePreset("fast"));
    }

    [Fact]
    public void ALaunchHandsOutAHumanizedBrowserWhenAskedFor()
    {
        PageRig rig = new PageRig();
        (IBrowser raw, _) = Fake.Of<IBrowser>((method, _) =>
        {
            switch (method.Name)
            {
                case "get_Contexts":
                    return (IReadOnlyList<IBrowserContext>)new List<IBrowserContext> { rig.Context };
                case "get_Version": return "1.65.2";
                case "get_IsConnected": return true;
                default: throw new NotSupportedException($"测试替身不实现 IBrowser.{method.Name}");
            }
        });
        (IPlaywright playwright, _) = Fake.Of<IPlaywright>((method, _) =>
            throw new NotSupportedException($"测试替身不实现 IPlaywright.{method.Name}"));

        var plain = new R0BrowserInstance(playwright, raw, new Session());
        Assert.False(plain.IsHumanized);
        Assert.Same(raw, plain.Browser);

        R0BrowserInstance humanized = plain.WithBrowser(
            Humanize.Browser(raw, Launcher.ResolveHumanConfig(new LaunchOptions { Humanize = true })));

        Assert.True(humanized.IsHumanized);
        Assert.IsType<HumanizedBrowser>(humanized.Browser);
        Assert.Same(raw, Humanize.Unwrap(humanized.Browser));
        Assert.All(humanized.Browser.Contexts, context => Assert.IsType<HumanizedBrowserContext>(context));
        Assert.Same(plain.Session, humanized.Session);
        Assert.Equal("1.65.2", humanized.Browser.Version);
    }
}
