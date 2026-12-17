using R0Browser.Human;
using Xunit;

namespace R0Browser.Tests;

public class FieldsTests
{
    [Theory]
    [InlineData("input", "text", false, "type")]
    [InlineData("input", "", false, "type")]
    [InlineData("INPUT", "TEXT", false, "type")]
    [InlineData("input", "password", false, "type")]
    [InlineData("input", "date", false, "set")]
    [InlineData("input", "datetime-local", false, "set")]
    [InlineData("input", "range", false, "set")]
    [InlineData("input", "checkbox", false, "not fillable")]
    [InlineData("input", "file", false, "not fillable")]
    [InlineData("textarea", null, false, "type")]
    [InlineData("div", null, true, "type")]
    [InlineData("div", null, false, "not fillable")]
    [InlineData(null, null, false, "not fillable")]
    public void AFieldIsClassifiedTheWayPlaywrightFillsIt(string? tag, string? inputType, bool editable, string expected)
    {
        Fields.Kind kind = expected switch
        {
            "type" => Fields.Kind.Type,
            "set" => Fields.Kind.Set,
            _ => Fields.Kind.NotFillable,
        };

        Assert.Equal(kind, Fields.Classify(tag, inputType, editable));
    }

    [Theory]
    [InlineData("input", "number", false)]
    [InlineData("input", "EMAIL", false)]
    [InlineData("input", "password", false)]
    [InlineData("input", "tel", false)]
    [InlineData("input", "url", false)]
    [InlineData("input", "text", true)]
    [InlineData("input", "search", true)]
    [InlineData("textarea", "password", true)]
    public void AMistypeIsOnlySimulatedWhereACorrectionIsSafe(string? tag, string? inputType, bool expected)
    {
        Assert.Equal(expected, Fields.AllowsMistype(tag, inputType));
    }

    [Fact]
    public void AValueInputKeepsItsValueAndAColorIsLowerCased()
    {
        Assert.Equal("2024-03-05", Fields.NormalizeSetValue("date", " 2024-03-05 "));
        Assert.Equal("#aabbcc", Fields.NormalizeSetValue("COLOR", " #AABBCC "));
    }

    [Fact]
    public void ANumberFieldOnlyAcceptsNumbers()
    {
        Assert.Equal("12.5", Fields.ValidateNumber(" 12.5 "));
        Assert.Equal("-3", Fields.ValidateNumber("-3"));
        Assert.Equal(string.Empty, Fields.ValidateNumber("  "));
        Assert.Null(Fields.ValidateNumber("12a"));
        Assert.Null(Fields.ValidateNumber("abc"));
    }

    [Fact]
    public void AFieldThatCannotBeFilledSaysWhy()
    {
        Assert.Contains("checkbox", Fields.NotFillableMessage("input", "CheckBox"));
        Assert.Contains("<input>", Fields.NotFillableMessage("div", null));
    }

    [Fact]
    public void ADateIsSplitIntoTheSegmentsOfItsEditor()
    {
        DateTimeParts? parts = Fields.ParseDateTime("date", "2024-03-05");

        Assert.NotNull(parts);
        Assert.True(parts!.Has("year"));
        Assert.Equal("2024", parts["year"]);
        Assert.Equal("03", parts["month"]);
        Assert.Equal("05", parts["day"]);
        Assert.False(parts.Has("hour"));
        Assert.Null(parts.Hour24);
    }

    [Fact]
    public void AMalformedValueOrAnUnknownEditorHasNoSegments()
    {
        Assert.Null(Fields.ParseDateTime("date", "2024-3-5"));
        Assert.Null(Fields.ParseDateTime("month", "2024-03-05"));
        Assert.Null(Fields.ParseDateTime("color", "#ffffff"));
    }

    [Fact]
    public void AMonthAndAWeekHaveTheirOwnSegments()
    {
        DateTimeParts? month = Fields.ParseDateTime("month", "2024-03");
        Assert.NotNull(month);
        Assert.Equal("2024", month!["year"]);
        Assert.Equal("03", month["month"]);
        Assert.False(month.Has("day"));

        DateTimeParts? week = Fields.ParseDateTime("week", "2024-W09");
        Assert.NotNull(week);
        Assert.Equal("09", week!["week"]);
    }

    [Fact]
    public void AnHourIsShownInItsTwelveHourFormNextToTheOriginal()
    {
        DateTimeParts? afternoon = Fields.ParseDateTime("time", "13:45");
        Assert.NotNull(afternoon);
        Assert.Equal("01", afternoon!["hour"]);
        Assert.Equal(13, afternoon.Hour24);
        Assert.Equal("45", afternoon["minute"]);

        DateTimeParts? midnight = Fields.ParseDateTime("time", "00:30");
        Assert.NotNull(midnight);
        Assert.Equal("12", midnight!["hour"]);
        Assert.Equal(0, midnight.Hour24);
    }

    [Fact]
    public void AMillisecondSegmentIsPaddedToThreeDigits()
    {
        DateTimeParts? parts = Fields.ParseDateTime("datetime-local", "2024-03-05T13:45:30.5");

        Assert.NotNull(parts);
        Assert.Equal("500", parts!["millisecond"]);
        Assert.Equal("30", parts["second"]);
        Assert.Equal("05", parts["day"]);
    }

    [Fact]
    public void AnEditorWithoutAmPmGetsTheTwentyFourHourDigits()
    {
        DateTimeParts parts = Fields.ParseDateTime("time", "13:45")!;

        Assert.Equal("13", Fields.Use24h(parts, hasAmpm: false)["hour"]);
        Assert.Equal("01", Fields.Use24h(parts, hasAmpm: true)["hour"]);
    }

    [Fact]
    public void ATwoDigitSegmentMovesOnAndTheYearNeverDoes()
    {
        DateTimeParts parts = Fields.ParseDateTime("datetime-local", "2024-03-05T13:45:30.500")!;

        Assert.True(Fields.SegmentAutoAdvances("month", parts));
        Assert.True(Fields.SegmentAutoAdvances("day", parts));
        Assert.True(Fields.SegmentAutoAdvances("hour", parts));
        Assert.True(Fields.SegmentAutoAdvances("millisecond", parts));
        Assert.False(Fields.SegmentAutoAdvances("year", parts));
        // A month editor shows a month name, which does not advance on digits.
        Assert.False(Fields.SegmentAutoAdvances("month", parts, "month"));
    }
}
