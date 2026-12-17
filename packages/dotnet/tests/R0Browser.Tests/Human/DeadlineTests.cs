using System.Threading;
using R0Browser.Human;
using Xunit;

namespace R0Browser.Tests;

public class DeadlineTests
{
    [Fact]
    public void ADeadlineOfZeroNeverExpires()
    {
        var deadline = new Deadline(0);

        Assert.Equal(0, deadline.Timeout);
        Assert.False(deadline.Expired);
        Assert.True(double.IsPositiveInfinity(deadline.Remaining));
    }

    [Fact]
    public void ADeadlineCountsDownAndThenExpires()
    {
        var deadline = new Deadline(5000);
        Assert.False(deadline.Expired);
        Assert.InRange(deadline.Remaining, 1, 5000);

        var shortDeadline = new Deadline(1);
        Thread.Sleep(30);

        Assert.True(shortDeadline.Expired);
        Assert.Equal(0, shortDeadline.Remaining);
    }
}
