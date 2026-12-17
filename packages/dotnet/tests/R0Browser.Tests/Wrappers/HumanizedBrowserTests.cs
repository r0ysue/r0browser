using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using Microsoft.Playwright;
using R0Browser.Wrappers;
using Xunit;

namespace R0Browser.Tests;

public class HumanizedBrowserTests
{
    [Fact]
    public async Task ABrowserHandsOutHumanizedContextsAndPages()
    {
        PageRig rig = new PageRig();
        (IBrowser raw, Recorder calls) = Fake.Of<IBrowser>((method, args) =>
        {
            switch (method.Name)
            {
                case "get_Contexts":
                    return (IReadOnlyList<IBrowserContext>)new List<IBrowserContext> { rig.Context };
                case "NewContextAsync": return Fake.Answer(method.ReturnType, rig.Context);
                case "NewPageAsync": return Fake.Answer(method.ReturnType, rig.Page);
                case "get_Version": return "1.65.2";
                case "get_IsConnected": return true;
                default: throw new NotSupportedException($"测试替身不实现 IBrowser.{method.Name}");
            }
        });

        IBrowser wrapped = Humanize.Browser(raw);

        Assert.Same(raw, ((HumanizedBrowser)wrapped).Original);
        Assert.Same(raw, Humanize.Unwrap(wrapped));
        Assert.Equal("1.65.2", wrapped.Version);
        Assert.True(wrapped.IsConnected);
        Assert.All(wrapped.Contexts, context => Assert.IsType<HumanizedBrowserContext>(context));
        Assert.IsType<HumanizedBrowserContext>(await wrapped.NewContextAsync());
        Assert.IsType<HumanizedPage>(await wrapped.NewPageAsync());
        Assert.True(calls.Called("NewContextAsync"));
        Assert.True(calls.Called("NewPageAsync"));
    }
}
