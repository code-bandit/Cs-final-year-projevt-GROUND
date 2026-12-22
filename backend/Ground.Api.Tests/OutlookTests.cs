using System.Net.Http.Json;
using System.Text.Json;
using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.Extensions.DependencyInjection;

namespace Ground.Api.Tests;

public class OutlookTests : IClassFixture<ApiFactory>
{
    readonly ApiFactory _f;
    public OutlookTests(ApiFactory f) => _f = f;

    const string CellA = "88589c9801fffff", CellB = "88589c9803fffff";

    static OutlookService.OutlookFile File(DateTimeOffset issued, string levelA, string levelB = "none", int days = 3)
    {
        var start = new DateTimeOffset(issued.UtcDateTime.Date.AddDays(1).AddHours(12), TimeSpan.Zero);
        var d = Enumerable.Range(1, days).Select(k => new OutlookService.FileDay(k, start.AddDays(k - 1).ToString("yyyy-MM-dd"),
            start.AddDays(k - 1), start.AddDays(k), k, k == 1 ? "final" : "medium")).ToList();
        var levels = d.SelectMany(x => new[]
        {
            new OutlookService.FileLevel(CellA, "flood", x.Day, levelA, 0.6, "high"),
            new OutlookService.FileLevel(CellB, "flood", x.Day, levelB, 0.01, "low"),
            new OutlookService.FileLevel(CellA, "heat", x.Day, "watch", 0.2, "review"),
        }).ToList();
        return new OutlookService.OutlookFile("outlook", issued, new() { ["flood"] = "stack-test" }, "wx-v2", ["test"],
            [new(CellA, 6.505343, 3.396667), new(CellB, 6.502941, 3.404205)], d, levels);
    }

    [Fact]
    public async Task Import_is_idempotent_and_the_latest_issue_shows_the_previous_level()
    {
        using var scope = _f.Services.CreateScope();
        var svc = scope.ServiceProvider.GetRequiredService<OutlookService>();
        var now = DateTimeOffset.UtcNow;
        var first = File(now.AddHours(-24).AddMinutes(-1), "yellow");
        var second = File(now.AddMinutes(-1), "amber");
        Assert.True(await svc.Import(first));
        Assert.False(await svc.Import(first));                       // same issue time: skipped
        Assert.True(await svc.Import(second));

        var r = await _f.CreateClient().GetFromJsonAsync<JsonElement>("/public/outlook?lang=pcm");
        Assert.Equal("pcm", r.GetProperty("language").GetString());
        Assert.Contains("nobody check am", r.GetProperty("notice").GetString());
        Assert.Equal(3, r.GetProperty("days").GetArrayLength());
        var a1 = r.GetProperty("levels").EnumerateArray()
            .First(l => l.GetProperty("cellId").GetString() == CellA && l.GetProperty("hazard").GetString() == "flood");
        Assert.Equal("amber", a1.GetProperty("level").GetString());
        Assert.Equal("final", a1.GetProperty("confidence").GetString());
        var cell = r.GetProperty("cells").EnumerateArray().First(c => c.GetProperty("cellId").GetString() == CellA);
        Assert.Equal(6.505343, cell.GetProperty("lat").GetDouble(), 5);   // the phone finds its own cell

        // The window that started tomorrow in the first issue is day 1 of the second: its previous level is shown.
        var levels = await svc.Latest("en");
        Assert.Contains(levels.Levels, l => l.CellId == CellA && l.Hazard == "flood" && l.Previous == "yellow");
    }

    [Fact]
    public async Task An_active_operator_warning_raises_the_level_and_bad_files_are_refused()
    {
        using var scope = _f.Services.CreateScope();
        var svc = scope.ServiceProvider.GetRequiredService<OutlookService>();
        var db = scope.ServiceProvider.GetRequiredService<GroundDb>();
        var now = DateTimeOffset.UtcNow;
        await svc.Import(File(now.AddHours(-48), "none", "none", days: 5));   // older than the other test's issues
        db.Warnings.Add(new Warning
        {
            WarningId = Guid.NewGuid(), CellId = CellB, Hazard = "flood", Status = WarningStatus.Active, Severity = "red",
            IssuedAt = now, ExpiresAt = now.AddDays(2), UpdatedAt = now, ModelVersion = "m",
        });
        await db.SaveChangesAsync();
        var r = await svc.Latest("en");
        var b = r.Levels.First(l => l.CellId == CellB && l.Hazard == "flood");
        Assert.Equal("red", b.Level);
        Assert.True(b.OperatorWarning);

        var bad = File(now.AddHours(-72), "purple");
        await Assert.ThrowsAsync<InvalidDataException>(() => svc.Import(bad));
    }

    [Fact]
    public void Levels_are_ordered_by_severity()
    {
        Assert.True(OutlookService.Rank("red") > OutlookService.Rank("amber"));
        Assert.True(OutlookService.Rank("watch") > OutlookService.Rank("none"));
        Assert.Equal(0, OutlookService.Rank("nonsense"));
    }
}
