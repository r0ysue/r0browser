using System.Threading.Tasks;
using Microsoft.Playwright;
using R0Browser.Wrappers;
using Xunit;

namespace R0Browser.Tests;

public class HumanizedLocatorTests
{
    private static async Task<(ILocator Locator, PageRig Rig)> ChainAsync()
    {
        PageRig rig = new PageRig();
        IPage page = await Humanize.PageAsync(rig.Page);
        return (page.Locator("#a"), rig);
    }

    [Fact]
    public async Task AQueryReachesTheOriginalLocator()
    {
        (ILocator locator, PageRig rig) = await ChainAsync();

        Assert.Equal(3, await locator.CountAsync());
        Assert.True(await locator.IsVisibleAsync());
        Assert.Equal(new[] { "a", "b" }, await locator.AllTextContentsAsync());
        Assert.Equal("fake locator", locator.Description);
        Assert.True(rig.LocatorCalls[0].Called("CountAsync"));
    }

    [Fact]
    public async Task TheOriginalLocatorStaysReachable()
    {
        (ILocator locator, PageRig rig) = await ChainAsync();

        Assert.Same(rig.Locators[0], ((HumanizedLocator)locator).Original);
        Assert.Same(rig.Locators[0], Humanize.Unwrap(locator));
    }

    [Fact]
    public async Task EveryTransformationStaysHumanized()
    {
        (ILocator locator, _) = await ChainAsync();

        Assert.IsType<HumanizedLocator>(locator.First);
        Assert.IsType<HumanizedLocator>(locator.Last);
        Assert.IsType<HumanizedLocator>(locator.Nth(1));
        Assert.IsType<HumanizedLocator>(locator.Or(locator.First));
        Assert.IsType<HumanizedLocator>(locator.And(locator.First));
        Assert.IsType<HumanizedLocator>(locator.Within(locator.First));
        Assert.IsType<HumanizedLocator>(locator.Describe("the button"));
        Assert.IsType<HumanizedLocator>(locator.Visible);
        Assert.IsType<HumanizedLocator>(locator.Filter());
        Assert.IsType<HumanizedLocator>(locator.Locator("#b"));
        Assert.IsType<HumanizedLocator>(locator.Locator(locator.First));
        Assert.IsType<HumanizedLocator>(locator.GetByText("t"));
        Assert.IsType<HumanizedLocator>(locator.GetByRole(AriaRole.Button));
        Assert.IsType<HumanizedLocator>(await locator.NormalizeAsync());
        Assert.IsType<HumanizedFrameLocator>(locator.ContentFrame);
        Assert.IsType<HumanizedFrameLocator>(locator.FrameLocator("#f"));
        Assert.IsType<HumanizedPage>(locator.Page);
    }

    [Fact]
    public async Task ALocatorArgumentIsUnwrappedBeforeItReachesPlaywright()
    {
        (ILocator locator, PageRig rig) = await ChainAsync();
        ILocator other = locator.First;

        locator.Or(other);
        Assert.Same(rig.Locators[1], rig.LocatorCalls[0].ArgsOf("Or")[0]);

        locator.Within(other);
        Assert.Same(rig.Locators[1], rig.LocatorCalls[0].ArgsOf("Within")[0]);

        var filter = new LocatorFilterOptions { Has = other };
        locator.Filter(filter);
        Assert.Same(rig.Locators[1], filter.Has);
    }

    [Fact]
    public async Task TheNthOfAChainIsWrittenIntoItsSelector()
    {
        (ILocator locator, _) = await ChainAsync();

        Assert.Equal("#a >> nth=0", ((HumanizedLocator)locator.First).Selector);
        Assert.Equal("#a >> nth=-1", ((HumanizedLocator)locator.Last).Selector);
        Assert.Equal("#a >> nth=2", ((HumanizedLocator)locator.Nth(2)).Selector);
        // A second positional step cannot be encoded, so it falls back to Playwright's own.
        Assert.IsType<HumanizedLocator>(locator.Nth(1).Nth(2));
    }

    [Fact]
    public async Task HandlesAndChildLocatorsComeBackWrapped()
    {
        (ILocator locator, _) = await ChainAsync();

        Assert.IsType<HumanizedElementHandle>(await locator.ElementHandleAsync());
        Assert.All(await locator.ElementHandlesAsync(), handle => Assert.IsType<HumanizedElementHandle>(handle));
        Assert.All(await locator.AllAsync(), child => Assert.IsType<HumanizedLocator>(child));
    }
}
