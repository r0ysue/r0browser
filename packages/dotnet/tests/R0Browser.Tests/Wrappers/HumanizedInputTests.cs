using System.Linq;
using System.Threading.Tasks;
using Microsoft.Playwright;
using R0Browser.Human;
using R0Browser.Wrappers;
using Xunit;

namespace R0Browser.Tests;

public class HumanizedInputTests
{
    private static HumanConfig Fast() => new HumanConfig
    {
        MistypeChance = 0,
        TypingDelay = 1,
        TypingDelaySpread = 0,
        TypingPauseChance = 0,
        KeyHold = new R0Browser.Human.Range(1, 2),
        ShiftDownDelay = new R0Browser.Human.Range(1, 2),
        ShiftUpDelay = new R0Browser.Human.Range(0, 0),
        MouseTimeBase = 1,
        MouseTimePerBit = 1,
        MouseTimeSpread = 0,
        MouseOvershootChance = 0,
        ClickAimDelayInput = new R0Browser.Human.Range(1, 2),
        ClickAimDelayButton = new R0Browser.Human.Range(1, 2),
        ClickHoldInput = new R0Browser.Human.Range(1, 2),
        ClickHoldButton = new R0Browser.Human.Range(1, 2),
    };

    [Fact]
    public async Task AMouseMoveTravelsAndLandsExactlyOnTheTarget()
    {
        PageRig rig = new PageRig();
        IPage wrapped = await Humanize.PageAsync(rig.Page, Fast());

        await wrapped.Mouse.MoveAsync(120, 240);

        var moves = rig.MouseCalls.Calls.Where(c => c.Name == "MoveAsync").ToList();
        Assert.NotEmpty(moves);
        object?[] last = moves[moves.Count - 1].Args;
        Assert.Equal(120f, (float)last[0]!);
        Assert.Equal(240f, (float)last[1]!);
        // The wrapper moves the original mouse, not a copy of it.
        Assert.NotSame(rig.Mouse, wrapped.Mouse);
    }

    [Fact]
    public async Task AMouseClickPressesTheButtonWhereTheCursorArrived()
    {
        PageRig rig = new PageRig();
        IPage wrapped = await Humanize.PageAsync(rig.Page, Fast());

        await wrapped.Mouse.ClickAsync(300, 200);

        Assert.True(rig.MouseCalls.Called("DownAsync"));
        Assert.True(rig.MouseCalls.Called("UpAsync"));
        var moves = rig.MouseCalls.Calls.Where(c => c.Name == "MoveAsync").ToList();
        Assert.Equal(300f, (float)moves[moves.Count - 1].Args[0]!);
        Assert.Equal(200f, (float)moves[moves.Count - 1].Args[1]!);
    }

    [Fact]
    public async Task TheLowLevelPrimitivesArePassedThrough()
    {
        PageRig rig = new PageRig();
        IPage wrapped = await Humanize.PageAsync(rig.Page, Fast());

        await wrapped.Mouse.DownAsync(new MouseDownOptions { Button = MouseButton.Right });
        await wrapped.Mouse.UpAsync();
        await wrapped.Mouse.WheelAsync(0, 120);
        await wrapped.Keyboard.PressAsync("Enter");
        await wrapped.Keyboard.InsertTextAsync("x");
        await wrapped.Keyboard.DownAsync("Shift");
        await wrapped.Keyboard.UpAsync("Shift");

        Assert.True(rig.MouseCalls.Called("DownAsync"));
        Assert.True(rig.MouseCalls.Called("UpAsync"));
        Assert.True(rig.MouseCalls.Called("WheelAsync"));
        Assert.True(rig.KeyboardCalls.Called("PressAsync"));
        Assert.True(rig.KeyboardCalls.Called("InsertTextAsync"));
        Assert.True(rig.KeyboardCalls.Called("DownAsync"));
        Assert.True(rig.KeyboardCalls.Called("UpAsync"));
    }

    [Fact]
    public async Task TypingGoesKeyByKeyThroughTheOriginalKeyboard()
    {
        PageRig rig = new PageRig();
        IPage wrapped = await Humanize.PageAsync(rig.Page, Fast());

        await wrapped.Keyboard.TypeAsync("ab");

        Assert.Equal(
            new[] { "a", "b" },
            rig.KeyboardCalls.Calls.Where(c => c.Name == "DownAsync").Select(c => (string)c.Args[0]!).ToList());
        Assert.Equal(
            new[] { "a", "b" },
            rig.KeyboardCalls.Calls.Where(c => c.Name == "UpAsync").Select(c => (string)c.Args[0]!).ToList());
        // Playwright's own single-call typing is never used.
        Assert.False(rig.KeyboardCalls.Called("TypeAsync"));
    }
}
