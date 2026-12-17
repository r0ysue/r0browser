using System;
using System.Collections.Generic;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.Playwright;
using R0Browser.Wrappers;
using Xunit;

namespace R0Browser.Tests;

public class HumanizedPageTests
{
    [Fact]
    public async Task AMemberThatIsNotHumanizedReachesTheOriginalPage()
    {
        PageRig rig = new PageRig();
        IPage wrapped = await Humanize.PageAsync(rig.Page);

        Assert.Equal("fake title", await wrapped.TitleAsync());
        Assert.Equal("https://example.test/", wrapped.Url);
        Assert.False(wrapped.IsClosed);
        Assert.True(rig.PageCalls.Called("TitleAsync"));
    }

    [Fact]
    public async Task AnEvaluateWithoutATypeKeepsItsNullableJson()
    {
        PageRig rig = new PageRig();
        IPage wrapped = await Humanize.PageAsync(rig.Page);

        JsonElement? answer = await wrapped.EvaluateAsync("1 + 1");

        Assert.NotNull(answer);
        Assert.True(answer!.Value.GetProperty("ok").GetBoolean());
        Assert.True(rig.PageCalls.Called("EvaluateAsync"));
    }

    [Fact]
    public async Task EverythingThatCanActComesBackWrapped()
    {
        PageRig rig = new PageRig();
        IPage wrapped = await Humanize.PageAsync(rig.Page);

        Assert.IsType<HumanizedMouse>(wrapped.Mouse);
        Assert.IsType<HumanizedKeyboard>(wrapped.Keyboard);
        Assert.IsType<HumanizedFrame>(wrapped.MainFrame);
        Assert.IsType<HumanizedBrowserContext>(wrapped.Context);
        Assert.All(wrapped.Frames, frame => Assert.IsType<HumanizedFrame>(frame));
        Assert.IsType<HumanizedLocator>(wrapped.Locator("#a"));
        Assert.IsType<HumanizedFrameLocator>(wrapped.FrameLocator("#f"));
        Assert.IsType<HumanizedElementHandle>(await wrapped.QuerySelectorAsync("#a"));
        Assert.IsType<HumanizedPage>(await wrapped.OpenerAsync());
    }

    [Fact]
    public async Task TheOriginalObjectsStayReachable()
    {
        PageRig rig = new PageRig();
        IPage wrapped = await Humanize.PageAsync(rig.Page);

        Assert.Same(rig.Page, ((HumanizedPage)wrapped).Original);
        Assert.Same(rig.Page, Humanize.Unwrap(wrapped));
        Assert.Same(rig.Frame, Humanize.Unwrap(wrapped.MainFrame));
        Assert.Same(rig.Mouse, Humanize.Unwrap(wrapped.Mouse));
        Assert.Same(rig.Keyboard, Humanize.Unwrap(wrapped.Keyboard));
        Assert.Same(rig.Context, Humanize.Unwrap(wrapped.Context));
    }

    [Fact]
    public async Task AFrameEventReachesTheSubscriberWrapped()
    {
        PageRig rig = new PageRig();
        IPage wrapped = await Humanize.PageAsync(rig.Page);
        IFrame? seen = null;
        object? sender = null;
        EventHandler<IFrame> handler = (s, frame) =>
        {
            sender = s;
            seen = frame;
        };

        wrapped.FrameAttached += handler;
        Delegate subscribed = rig.Subscribed(rig.PageCalls, "FrameAttached");
        rig.Raise("FrameAttached", rig.Page, rig.Frame);

        Assert.IsType<HumanizedFrame>(seen);
        Assert.Same(wrapped, sender);

        wrapped.FrameAttached -= handler;
        Assert.Same(subscribed, rig.Unsubscribed(rig.PageCalls, "FrameAttached"));
    }

    [Fact]
    public async Task ALocatorHandlerGetsTheOriginalLocatorAndStaysHumanized()
    {
        PageRig rig = new PageRig();
        ILocator? givenToPlaywright = null;
        ILocator? seenByHandler = null;
        rig.PageOverride = (method, args) =>
        {
            if (method.Name != "AddLocatorHandlerAsync") return null;
            givenToPlaywright = (ILocator)args![0]!;
            var callback = (Func<ILocator, Task>)args[1]!;
            callback(rig.NewLocator()).GetAwaiter().GetResult();
            return new Override(Task.CompletedTask);
        };
        IPage wrapped = await Humanize.PageAsync(rig.Page);

        await wrapped.AddLocatorHandlerAsync(
            wrapped.Locator("#a"),
            locator =>
            {
                seenByHandler = locator;
                return Task.CompletedTask;
            });

        Assert.Same(rig.Locators[0], givenToPlaywright);
        Assert.IsType<HumanizedLocator>(seenByHandler);
    }

    [Fact]
    public async Task AMaskedScreenshotUnwrapsItsLocators()
    {
        PageRig rig = new PageRig();
        IPage wrapped = await Humanize.PageAsync(rig.Page);
        var options = new PageScreenshotOptions { Mask = new List<ILocator> { wrapped.Locator("#mask") } };

        byte[] png = await wrapped.ScreenshotAsync(options);

        var inner = (PageScreenshotOptions)rig.PageCalls.ArgsOf("ScreenshotAsync")[0]!;
        Assert.Same(rig.Locators[0], Assert.Single(inner.Mask!));
        Assert.Equal(new byte[] { 1, 2, 3 }, png);
    }

    [Fact]
    public async Task AHumanizedActionNeverFallsBackToTheOriginalPage()
    {
        PageRig rig = new PageRig();
        IPage wrapped = await Humanize.PageAsync(rig.Page);

        // The isolated world cannot be reached (the fake has no CDP session), so the action
        // fails - but it must fail inside the engine, never as Playwright's own click.
        await Assert.ThrowsAnyAsync<Exception>(() =>
            wrapped.ClickAsync("#a", new PageClickOptions { Timeout = 1 }));

        Assert.False(rig.PageCalls.Called("ClickAsync"));
        Assert.False(rig.FrameCalls.Called("ClickAsync"));
    }
}
