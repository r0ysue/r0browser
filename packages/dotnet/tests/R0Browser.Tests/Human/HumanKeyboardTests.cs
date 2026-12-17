using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using R0Browser.Human;
using Xunit;

namespace R0Browser.Tests;

public class HumanKeyboardTests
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
        MistypeDelayNotice = new R0Browser.Human.Range(1, 2),
        MistypeDelayCorrect = new R0Browser.Human.Range(1, 2),
    };

    [Fact]
    public void TheSamePhysicalKeyIsNamedTheSameWay()
    {
        Assert.Equal("x", HumanKeyboard.PhysicalKey("x"));
        Assert.Equal("x", HumanKeyboard.PhysicalKey("X"));
        Assert.Equal("Digit1", HumanKeyboard.PhysicalKey("1"));
        Assert.Equal("Digit1", HumanKeyboard.PhysicalKey("!"));
        Assert.Equal("Minus", HumanKeyboard.PhysicalKey("-"));
        Assert.Equal("a", HumanKeyboard.PhysicalKey("a"));
        Assert.Equal("backspace", HumanKeyboard.PhysicalKey("Backspace"));
    }

    [Fact]
    public void AShiftSymbolKnowsItsKeyCode()
    {
        Assert.Equal(("Digit1", 49), HumanKeyboard.ShiftSymbolKey('!'));
        Assert.Equal(("Backquote", 192), HumanKeyboard.ShiftSymbolKey('~'));
        Assert.Equal((string.Empty, 0), HumanKeyboard.ShiftSymbolKey('a'));
    }

    [Fact]
    public void EveryShiftSymbolHasAKeyAndAKeyCode()
    {
        Assert.NotEmpty(HumanKeyboard.ShiftSymbols);
        foreach (char symbol in HumanKeyboard.ShiftSymbols)
        {
            (string code, int keyCode) = HumanKeyboard.ShiftSymbolKey(symbol);
            Assert.False(string.IsNullOrEmpty(code), $"{symbol} has no code");
            Assert.True(keyCode > 0, $"{symbol} has no key code");
        }
    }

    [Fact]
    public void AMistypeIsAlwaysAKeyNextToTheRightOne()
    {
        for (int i = 0; i < 200; i++)
        {
            char wrong = HumanKeyboard.GetNearbyKey('a');
            Assert.Contains(wrong, "sqwz");
            Assert.NotEqual('a', wrong);
        }
        for (int i = 0; i < 200; i++)
            Assert.Contains(HumanKeyboard.GetNearbyKey('A'), "SQWZ");
    }

    [Fact]
    public void AMistypeOfADigitStaysADigit()
    {
        foreach (KeyValuePair<char, string> entry in HumanKeyboard.NearbyKeys)
        {
            Assert.NotEmpty(entry.Value);
            if (char.IsDigit(entry.Key))
                Assert.All(entry.Value, c => Assert.True(char.IsDigit(c), $"{entry.Key} -> {c}"));
        }
        Assert.Equal('2', HumanKeyboard.GetNearbyKey('1'));
    }

    [Fact]
    public void AKeyWithoutNeighboursIsTypedAsItself()
    {
        Assert.Equal(';', HumanKeyboard.GetNearbyKey(';'));
        Assert.Equal('é', HumanKeyboard.GetNearbyKey('é'));
    }

    [Fact]
    public void TheGapBetweenTwoKeysDependsOnTheHands()
    {
        Assert.Equal(1, KeyTiming.GapFactor(string.Empty, "a"));
        Assert.Equal(1.3, KeyTiming.GapFactor(" ", "a"));
        Assert.Equal(0.9, KeyTiming.GapFactor("a", " "));
        Assert.Equal(1.05, KeyTiming.GapFactor("a", "A"));
        Assert.Equal(1.1, KeyTiming.GapFactor("a", "s"));  // same hand
        Assert.Equal(0.85, KeyTiming.GapFactor("a", "j")); // other hand
    }

    [Fact]
    public void AKeyGapNeverDropsBelowTheFloorAndPausesBeforeAWord()
    {
        HumanConfig cfg = Fast();
        for (int i = 0; i < 100; i++)
            Assert.True(KeyTiming.KeyGap(cfg, "a", "b") >= 15);
        // Without pauses a word start is no slower than any other key.
        Assert.True(KeyTiming.KeyGap(cfg, " ", "a") < 300);

        HumanConfig pausing = Fast();
        pausing.TypingPauseChance = 1;
        pausing.TypingPauseRange = new R0Browser.Human.Range(300, 400);
        for (int i = 0; i < 20; i++)
            Assert.True(KeyTiming.KeyGap(pausing, " ", "a") >= 300);
    }

    [Fact]
    public void AKeyIsHeldForAConfiguredTime()
    {
        HumanConfig cfg = Fast();
        for (int i = 0; i < 100; i++)
            Assert.InRange(KeyTiming.KeyHold(cfg), 1, 4);
    }

    [Fact]
    public async Task AMistypeIsTypedAndThenCorrected()
    {
        HumanConfig cfg = Fast();
        cfg.MistypeChance = 1;
        var raw = new RawKeyboard();

        await HumanKeyboard.HumanTypeAsync(null, raw, "ab", cfg);

        Assert.Equal(6, raw.Downs.Count);
        Assert.Contains(raw.Downs[0], "sqwz");
        Assert.Equal("Backspace", raw.Downs[1]);
        Assert.Equal("a", raw.Downs[2]);
        Assert.Contains(raw.Downs[3], "vghn");
        Assert.Equal("Backspace", raw.Downs[4]);
        Assert.Equal("b", raw.Downs[5]);
        // Every key that went down also came up, in the same order.
        Assert.Equal(raw.Downs, raw.Ups);
    }

    [Fact]
    public async Task AnUppercaseLetterIsTypedWithShift()
    {
        var raw = new RawKeyboard();

        await HumanKeyboard.HumanTypeAsync(null, raw, "A", Fast());

        Assert.Equal(new[] { "Shift", "A" }, raw.Downs);
        Assert.Equal(new[] { "A", "Shift" }, raw.Ups);
    }

    [Fact]
    public async Task ACharacterWithoutAKeyIsInserted()
    {
        var raw = new RawKeyboard();

        await HumanKeyboard.HumanTypeAsync(null, raw, "é", Fast());

        Assert.Equal(new[] { "é" }, raw.Inserted);
        Assert.Empty(raw.Downs);
    }

    [Fact]
    public async Task AShiftSymbolGoesOutAsATrustedKeyEventWhenThereIsACdpSession()
    {
        var raw = new RawKeyboard();
        var cdp = new RawCdp();

        await HumanKeyboard.HumanTypeAsync(null, raw, "@", Fast(), cdp);

        Assert.Equal(new[] { "Shift" }, raw.Downs);
        Assert.Equal(new[] { "Shift" }, raw.Ups);
        Assert.Equal(2, cdp.Sent.Count);
        Assert.All(cdp.Sent, sent => Assert.Equal("Input.dispatchKeyEvent", sent.Method));

        JsonObject down = cdp.Sent[0].Args;
        Assert.Equal("keyDown", down["type"]!.GetValue<string>());
        Assert.Equal(8, down["modifiers"]!.GetValue<int>());
        Assert.Equal("@", down["key"]!.GetValue<string>());
        Assert.Equal("Digit2", down["code"]!.GetValue<string>());
        Assert.Equal(50, down["windowsVirtualKeyCode"]!.GetValue<int>());

        JsonObject up = cdp.Sent[1].Args;
        Assert.Equal("keyUp", up["type"]!.GetValue<string>());
        Assert.Equal("Digit2", up["code"]!.GetValue<string>());
    }

    [Fact]
    public async Task WithoutACdpSessionAShiftSymbolIsInsertedAndAnnounced()
    {
        var raw = new RawKeyboard();
        var evaluator = new RawEvaluator();

        await HumanKeyboard.HumanTypeAsync(evaluator, raw, "@", Fast());

        Assert.Equal(new[] { "Shift" }, raw.Downs);
        Assert.Equal(new[] { "@" }, raw.Inserted);
        Assert.Single(evaluator.Expressions);
        Assert.Equal(new[] { "Shift" }, raw.Ups);
    }

    private sealed class RawKeyboard : IRawKeyboard
    {
        public List<string> Downs { get; } = new List<string>();

        public List<string> Ups { get; } = new List<string>();

        public List<string> Inserted { get; } = new List<string>();

        public List<string> Typed { get; } = new List<string>();

        public Task DownAsync(string key)
        {
            Downs.Add(key);
            return Task.CompletedTask;
        }

        public Task UpAsync(string key)
        {
            Ups.Add(key);
            return Task.CompletedTask;
        }

        public Task TypeAsync(string text)
        {
            Typed.Add(text);
            return Task.CompletedTask;
        }

        public Task InsertTextAsync(string text)
        {
            Inserted.Add(text);
            return Task.CompletedTask;
        }
    }

    private sealed class RawCdp : IRawCdpSession
    {
        public List<(string Method, JsonObject Args)> Sent { get; } = new List<(string, JsonObject)>();

        public Task SendAsync(string method, JsonObject? args = null)
        {
            Sent.Add((method, args!));
            return Task.CompletedTask;
        }
    }

    private sealed class RawEvaluator : IRawEvaluator
    {
        public List<string> Expressions { get; } = new List<string>();

        public Task EvaluateAsync(string expression, object? arg)
        {
            Expressions.Add(expression);
            return Task.CompletedTask;
        }
    }
}
