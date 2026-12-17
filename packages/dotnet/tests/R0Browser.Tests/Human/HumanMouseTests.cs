using System;
using System.Collections.Generic;
using R0Browser.Human;
using Xunit;

namespace R0Browser.Tests;

public class HumanMouseTests
{
    private static HumanConfig Still() => new HumanConfig { MouseTimeSpread = 0 };

    [Fact]
    public void ACurveStartsAndEndsExactlyWhereItIsTold()
    {
        var p0 = new Point(10, 20);
        var p1 = new Point(40, 90);
        var p2 = new Point(120, -30);
        var p3 = new Point(300, 400);

        Assert.Equal(p0, HumanMouse.Bezier(p0, p1, p2, p3, 0));
        Assert.Equal(p3, HumanMouse.Bezier(p0, p1, p2, p3, 1));
    }

    [Fact]
    public void ACurveStaysBetweenItsControlPoints()
    {
        var p0 = new Point(0, 0);
        var p1 = new Point(100, 100);
        var p2 = new Point(200, 100);
        var p3 = new Point(300, 0);

        for (int i = 0; i <= 20; i++)
        {
            Point p = HumanMouse.Bezier(p0, p1, p2, p3, i / 20.0);
            Assert.InRange(p.X, 0, 300);
            Assert.InRange(p.Y, 0, 100);
        }
    }

    [Fact]
    public void TheDistanceCurveOnlyEverMovesForward()
    {
        double previous = 0;
        for (int i = 0; i <= 100; i++)
        {
            double progress = HumanMouse.ProgressAt(i / 100.0, 0.3);
            Assert.InRange(progress, 0, 1);
            Assert.True(progress >= previous, $"progress went backwards at {i / 100.0}");
            previous = progress;
        }
        Assert.Equal(0, HumanMouse.ProgressAt(0, 0.3));
        Assert.Equal(1, HumanMouse.ProgressAt(1, 0.3));
    }

    [Fact]
    public void ALongerStrokeTakesLonger()
    {
        HumanConfig cfg = Still();

        double near = HumanMouse.StrokeDuration(20, cfg);
        double middle = HumanMouse.StrokeDuration(200, cfg);
        double far = HumanMouse.StrokeDuration(1200, cfg);

        Assert.True(near < middle, $"{near} !< {middle}");
        Assert.True(middle < far, $"{middle} !< {far}");
        // Even the shortest stroke is two frames long.
        Assert.True(near >= HumanMouse.FrameMs * 2);
    }

    [Fact]
    public void AStrokeLandsExactlyOnItsTargetAndNeverRepeatsAPoint()
    {
        HumanConfig cfg = new HumanConfig();

        for (int run = 0; run < 25; run++)
        {
            List<(double X, double Y, double Dt)> points = HumanMouse.PlanStroke(100, 100, 640, 380, cfg);

            Assert.NotEmpty(points);
            (double X, double Y, double Dt) last = points[points.Count - 1];
            Assert.Equal(640, last.X);
            Assert.Equal(380, last.Y);

            (double X, double Y) previous = (100, 100);
            foreach ((double x, double y, double dt) in points)
            {
                // A mouse does not report a move without movement.
                Assert.True(Math.Abs(x - previous.X) >= 1 || Math.Abs(y - previous.Y) >= 1,
                    $"repeated point {x},{y}");
                Assert.True(dt > 0, "a pointer event cannot travel backwards in time");
                previous = (x, y);
            }
        }
    }

    [Fact]
    public void AStrokeReportsItsPlannedDuration()
    {
        HumanConfig cfg = Still();
        List<(double X, double Y, double Dt)> points = HumanMouse.PlanStroke(0, 0, 300, 0, cfg);

        double total = 0;
        foreach ((double _, double _, double dt) in points) total += dt;

        Assert.InRange(total, HumanMouse.FrameMs, HumanMouse.StrokeDuration(300, cfg) + 1);
    }

    [Fact]
    public void AWholeMoveEndsOnTheTargetEvenWhenItOvershoots()
    {
        HumanConfig cfg = new HumanConfig { MouseOvershootChance = 1 };

        for (int run = 0; run < 25; run++)
        {
            List<(double X, double Y, double Dt)> points = HumanMouse.PlanMove(50, 50, 700, 500, cfg);

            Assert.NotEmpty(points);
            (double X, double Y, double Dt) last = points[points.Count - 1];
            Assert.Equal(700, last.X);
            Assert.Equal(500, last.Y);
        }
    }

    [Fact]
    public void AMoveOfLessThanHalfAPixelReportsNothing()
    {
        HumanConfig cfg = new HumanConfig();

        Assert.Empty(HumanMouse.PlanMove(10, 10, 10.2, 10.1, cfg));
        Assert.Empty(HumanMouse.PlanStroke(10, 10, 10.2, 10.1, cfg));
    }

    [Fact]
    public void AClickPointIsAlwaysInsideTheBox()
    {
        HumanConfig cfg = new HumanConfig();
        var box = new BoundingBox(100, 200, 300, 40);

        for (int i = 0; i < 200; i++)
        {
            Point input = HumanMouse.ClickTarget(box, isInput: true, cfg);
            Assert.InRange(input.X, box.X, box.X + box.Width);
            Assert.InRange(input.Y, box.Y, box.Y + box.Height);

            Point button = HumanMouse.ClickTarget(box, isInput: false, cfg);
            Assert.InRange(button.X, box.X, box.X + box.Width);
            Assert.InRange(button.Y, box.Y, box.Y + box.Height);
        }
    }

    [Fact]
    public void AnInputIsClickedTowardsItsLeftEdgeAndAButtonInItsMiddle()
    {
        HumanConfig cfg = new HumanConfig();
        var box = new BoundingBox(0, 0, 400, 40);

        double inputX = 0, buttonX = 0;
        for (int i = 0; i < 200; i++)
        {
            inputX += HumanMouse.ClickTarget(box, isInput: true, cfg).X;
            buttonX += HumanMouse.ClickTarget(box, isInput: false, cfg).X;
        }

        Assert.True(inputX / 200 < box.Width * 0.35, "an input is clicked on its left side");
        Assert.InRange(buttonX / 200, box.Width * 0.35, box.Width * 0.65);
    }
}
