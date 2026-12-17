using System;
using System.Linq;
using System.Threading.Tasks;
using R0Browser.Human;
using Xunit;

namespace R0Browser.Tests;

public class ActionabilityTests
{
    [Fact]
    public void EveryFailedCheckHasItsOwnError()
    {
        Assert.IsType<ElementNotAttachedError>(Actionability.Typed("#a", "waiting for locator(\"#a\")"));
        Assert.IsType<ElementNotAttachedError>(Actionability.Typed("#a", "element was detached from the DOM, retrying"));
        Assert.IsType<ElementNotAttachedError>(Actionability.Typed("#a", "element is not attached"));
        Assert.IsType<ElementNotVisibleError>(Actionability.Typed("#a", "element is not visible"));
        Assert.IsType<ElementNotEnabledError>(Actionability.Typed("#a", "element is not enabled"));
        Assert.IsType<ElementNotEditableError>(Actionability.Typed("#a", "element is not editable"));

        ActionabilityError expired = Actionability.Typed("#a", null);
        Assert.Equal("timeout", expired.Check);

        ActionabilityError other = Actionability.Typed("#a", "something else");
        Assert.Equal("timeout", other.Check);
        Assert.Contains("something else", other.Message);
    }

    [Fact]
    public void AnErrorNamesTheElementAndTheCheck()
    {
        var error = new ElementNotVisibleError("#a");

        Assert.Equal("#a", error.Selector);
        Assert.Equal("visible", error.Check);
        Assert.Contains("#a", error.Message);
        Assert.Contains("visible", error.Message);
        Assert.IsAssignableFrom<ActionabilityError>(error);

        var covered = new ElementNotReceivingEventsError("#b", "div");
        Assert.Equal("pointer_events", covered.Check);
        Assert.Contains("<div>", covered.Message);

        var changed = new ElementTargetChangedError("#c");
        Assert.Equal("target_identity", changed.Check);
    }

    [Fact]
    public void EachActionWaitsForItsOwnStates()
    {
        Assert.Contains("attached", Actionability.ChecksClick);
        Assert.Contains("enabled", Actionability.ChecksClick);
        Assert.DoesNotContain("editable", Actionability.ChecksClick);

        Assert.Contains("editable", Actionability.ChecksInput);
        Assert.DoesNotContain("enabled", Actionability.ChecksHover);
        Assert.DoesNotContain("pointer_events", Actionability.ChecksFocus);

        Assert.Equal(
            Actionability.ChecksClick.OrderBy(c => c).ToList(),
            Actionability.ChecksCheck.OrderBy(c => c).ToList());
    }

    [Fact]
    public void NothingIsLeftOfADeadlineThatHasPassed()
    {
        double now = Environment.TickCount64;

        Assert.Equal(0, Actionability.RemainingMs(now - 1000));
        Assert.InRange(Actionability.RemainingMs(now + 500), 0, 500);
    }

    [Fact]
    public void TheBackoffGrowsAndNeverOutlastsTheDeadline()
    {
        double far = Environment.TickCount64 + 60000;

        Assert.Equal(TimeSpan.FromMilliseconds(100), Actionability.BackoffDelay(0, far));
        Assert.Equal(TimeSpan.FromMilliseconds(250), Actionability.BackoffDelay(1, far));
        Assert.Equal(TimeSpan.FromMilliseconds(500), Actionability.BackoffDelay(2, far));
        Assert.Equal(TimeSpan.FromMilliseconds(1000), Actionability.BackoffDelay(3, far));
        Assert.Equal(TimeSpan.FromMilliseconds(1000), Actionability.BackoffDelay(99, far));

        // A deadline that has passed still gets one millisecond, never more.
        Assert.Equal(TimeSpan.FromMilliseconds(1),
            Actionability.BackoffDelay(3, Environment.TickCount64 - 5000));
    }

    [Fact]
    public async Task ACheckThatPassesLaterStillSucceeds()
    {
        int attempts = 0;

        int answer = await Actionability.RetryAsync(5000, () =>
        {
            attempts++;
            if (attempts == 1) throw new RetryException("element is not visible");
            return Task.FromResult(42);
        }, reason => new InvalidOperationException(reason ?? "none"));

        Assert.Equal(42, answer);
        Assert.Equal(2, attempts);
    }

    [Fact]
    public async Task ACheckThatNeverPassesEndsWithItsLastReason()
    {
        int attempts = 0;

        InvalidOperationException failure = await Assert.ThrowsAsync<InvalidOperationException>(() =>
            Actionability.RetryAsync<int>(0, () =>
            {
                attempts++;
                throw new RetryException("element is not visible");
            }, reason => new InvalidOperationException(reason ?? "none")));

        Assert.Equal(1, attempts);
        Assert.Equal("element is not visible", failure.Message);
    }

    [Fact]
    public async Task AnElementThatWasDetachedIsReportedAsSuch()
    {
        string? seen = null;

        await Assert.ThrowsAsync<InvalidOperationException>(() =>
            Actionability.RetryAsync<int>(0, () => throw new StaleElementException(), reason =>
            {
                seen = reason;
                return new InvalidOperationException("gave up");
            }));

        Assert.Equal("element was detached from the DOM", seen);
    }
}
