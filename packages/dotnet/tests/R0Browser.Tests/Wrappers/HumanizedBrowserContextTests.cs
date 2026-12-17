using System;
using System.Threading.Tasks;
using Microsoft.Playwright;
using R0Browser.Wrappers;
using Xunit;

namespace R0Browser.Tests;

public class HumanizedBrowserContextTests
{
    [Fact]
    public void AContextIsWrappedOnceAndRemembersItsOriginal()
    {
        PageRig rig = new PageRig();

        IBrowserContext wrapped = Humanize.Context(rig.Context);

        Assert.Same(wrapped, Humanize.Context(rig.Context));
        Assert.Same(rig.Context, Humanize.Unwrap(wrapped));
        Assert.Same(rig.Context, ((HumanizedBrowserContext)wrapped).Original);
    }

    [Fact]
    public async Task ThePagesOfAContextComeBackHumanized()
    {
        PageRig rig = new PageRig();
        IBrowserContext wrapped = Humanize.Context(rig.Context);

        Assert.All(wrapped.Pages, page => Assert.IsType<HumanizedPage>(page));
        Assert.IsType<HumanizedPage>(await wrapped.NewPageAsync());
        Assert.IsType<HumanizedPage>(await wrapped.WaitForPageAsync());
        Assert.IsType<HumanizedPage>(await wrapped.RunAndWaitForPageAsync(() => Task.CompletedTask));
#pragma warning disable CS0612
        Assert.Empty(wrapped.BackgroundPages);
#pragma warning restore CS0612
    }

    [Fact]
    public async Task ACdpSessionIsAskedForTheOriginalPage()
    {
        PageRig rig = new PageRig();
        IBrowserContext wrapped = Humanize.Context(rig.Context);
        IPage humanized = wrapped.Pages[0];

        // Playwright down-casts the argument to its own Page, so the wrapper must hand it
        // the original one; the fake refuses to open a session.
        await Assert.ThrowsAsync<PlaywrightException>(() => wrapped.NewCDPSessionAsync(humanized));

        Assert.Same(rig.Page, rig.ContextCalls.ArgsOf("NewCDPSessionAsync")[0]);
    }

    [Fact]
    public void APageEventReachesTheSubscriberHumanized()
    {
        PageRig rig = new PageRig();
        IBrowserContext wrapped = Humanize.Context(rig.Context);
        IPage? seen = null;
        object? sender = null;
        EventHandler<IPage> handler = (s, page) =>
        {
            sender = s;
            seen = page;
        };

        wrapped.Page += handler;
        Delegate subscribed = rig.Subscribed(rig.ContextCalls, "Page");
        rig.Raise("Page", rig.Context, rig.Page);

        Assert.IsType<HumanizedPage>(seen);
        Assert.Same(wrapped, sender);

        wrapped.Page -= handler;
        Assert.Same(subscribed, rig.Unsubscribed(rig.ContextCalls, "Page"));
    }
}
