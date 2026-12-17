using System;
using System.Collections.Generic;
using R0Browser.Human;
using Xunit;

namespace R0Browser.Tests;

public class HumanRandomTests
{
    [Fact]
    public void UniformSamplesStayInsideTheirBounds()
    {
        for (int i = 0; i < 500; i++)
        {
            double value = HumanRandom.Rand(10, 20);
            Assert.InRange(value, 10, 20);
        }
    }

    [Fact]
    public void AReversedRangeIsSwappedInsteadOfEmptied()
    {
        for (int i = 0; i < 200; i++)
            Assert.InRange(HumanRandom.Rand(20, 10), 10, 20);
    }

    [Fact]
    public void IntegersAreInclusiveOnBothEnds()
    {
        int lo = int.MaxValue, hi = int.MinValue;
        for (int i = 0; i < 1000; i++)
        {
            int value = HumanRandom.RandInt(1, 3);
            Assert.InRange(value, 1, 3);
            lo = Math.Min(lo, value);
            hi = Math.Max(hi, value);
        }
        Assert.Equal(1, lo);
        Assert.Equal(3, hi);
        Assert.Equal(5, HumanRandom.RandInt(5, 5));
    }

    [Fact]
    public void LogNormalSamplesStayInsideTheClippedBounds()
    {
        for (int i = 0; i < 500; i++)
        {
            // 5th / 95th percentiles 60 and 175, clipped to [30, 350].
            Assert.InRange(HumanRandom.RandLog(new R0Browser.Human.Range(60, 175)), 30, 350);
        }
    }

    [Fact]
    public void ABoundThatIsNotPositiveFallsBackToUniform()
    {
        for (int i = 0; i < 200; i++)
            Assert.InRange(HumanRandom.RandLog(new R0Browser.Human.Range(-5, 5)), -5, 5);
    }

    [Fact]
    public void ALogNormalWithoutSpreadIsItsMedian()
    {
        Assert.Equal(150, HumanRandom.RandLognormal(150, 0));
        Assert.Equal(0, HumanRandom.RandLognormal(0, 0.5));
        Assert.Equal(150, HumanRandom.RandLognormal(150, -1));
    }

    [Fact]
    public void AChanceIsBoundedByItsProbability()
    {
        for (int i = 0; i < 200; i++)
        {
            Assert.False(HumanRandom.Chance(0));
            Assert.True(HumanRandom.Chance(1));
        }
    }

    [Fact]
    public void ChoosingFromNothingIsRefused()
    {
        Assert.Throws<ArgumentException>(() => HumanRandom.Choice(string.Empty));
        Assert.Throws<ArgumentException>(() => HumanRandom.Choice(new List<string>()));
    }

    [Fact]
    public void AChoiceComesFromTheGivenOptions()
    {
        for (int i = 0; i < 200; i++)
        {
            Assert.Contains(HumanRandom.Choice("sqwz"), "sqwz");
            Assert.Contains(HumanRandom.Choice(new List<int> { 7, 9 }), new[] { 7, 9 });
        }
    }

    [Fact]
    public void AGaussianSampleIsAlwaysANumber()
    {
        for (int i = 0; i < 500; i++)
        {
            double value = HumanRandom.Gauss();
            Assert.False(double.IsNaN(value));
            Assert.False(double.IsInfinity(value));
        }
    }
}
