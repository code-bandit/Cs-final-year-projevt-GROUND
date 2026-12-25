using System.Net.Http.Json;
using System.Text.Json;
using Ground.Api.Domain;
using Microsoft.Extensions.DependencyInjection;

namespace Ground.Api.Tests;

/// <summary>Resident risk categories (D-043): bands, missing data, the configuration file and the API response.</summary>
public class RiskTests : IClassFixture<ApiFactory>
{
    readonly ApiFactory _f;
    public RiskTests(ApiFactory f) { _f = f; f.Seed(); }

    static readonly string Root = Path.Combine(AppContext.BaseDirectory, "../../../../..");
    static readonly RiskBands B = new();

    [Theory]
    [InlineData("flood", 0.0, "none")]
    [InlineData("flood", 0.0999, "none")]
    [InlineData("flood", 0.10, "low")]
    [InlineData("flood", 0.249, "low")]
    [InlineData("flood", 0.25, "moderate")]
    [InlineData("flood", 0.50, "high")]
    [InlineData("flood", 0.80, "very_high")]
    [InlineData("flood", 1.0, "very_high")]
    [InlineData("heat", 0.20, "none")]                  // heat bands start higher: the heat model over-states chances
    [InlineData("heat", 0.25, "low")]
    [InlineData("heat", 0.49, "low")]
    [InlineData("heat", 0.50, "moderate")]
    [InlineData("heat", 0.70, "high")]
    [InlineData("heat", 0.90, "very_high")]
    public void Bands_are_per_hazard(string hazard, double p, string want) => Assert.Equal(want, B.Classify(hazard, p));

    [Fact]
    public void Float_values_on_a_boundary_land_in_the_higher_band()
    {
        Assert.Equal("very_high", B.Classify("heat", 0.9f));
        Assert.Equal("low", B.Classify("flood", 0.1f));
    }

    [Theory]
    [InlineData(null)]
    [InlineData(double.NaN)]
    [InlineData(-0.01)]
    [InlineData(1.2)]
    public void Missing_or_invalid_probability_is_unavailable_not_none(double? p) =>
        Assert.Equal("unavailable", B.Classify("flood", p));

    [Fact]
    public void Unknown_level_or_hazard_is_unavailable()
    {
        Assert.Equal("unavailable", B.Classify("flood", 0.3, "unknown"));
        Assert.Equal("unavailable", B.Classify("wind", 0.3));
    }

    [Fact]
    public void Alarm_category_and_operator_warnings()
    {
        Assert.False(B.Alarms("low"));
        Assert.True(B.Alarms("moderate"));
        Assert.False(B.Alarms("unavailable"));
        Assert.Equal("high", B.ForAlarm("flood", 0.02, "yellow", operatorWarning: true));
        Assert.Equal("very_high", B.ForAlarm("flood", 0.02, "red", operatorWarning: true));
        Assert.Equal("very_high", B.ForAlarm("flood", 0.9, "amber", operatorWarning: true));
    }

    [Fact]
    public void The_config_file_loads_and_equals_the_defaults()
    {
        var f = RiskBands.Load(Path.Combine(Root, "configs/risk_bands.json"));
        Assert.Equal(B.Hazards["flood"], f.Hazards["flood"]);
        Assert.Equal(B.Hazards["heat"], f.Hazards["heat"]);
        Assert.Equal("moderate", f.AlertFrom);
    }

    [Fact]
    public void A_config_file_with_bands_out_of_order_is_refused()
    {
        var path = Path.Combine(Path.GetTempPath(), $"bands-{Guid.NewGuid():N}.json");
        File.WriteAllText(path, """{"hazards":{"flood":{"low":0.3,"moderate":0.2,"high":0.5,"very_high":0.8}},"alert_from":"moderate"}""");
        Assert.Throws<InvalidDataException>(() => RiskBands.Load(path));
        File.WriteAllText(path, """{"hazards":{"flood":{"low":0.1,"moderate":0.2,"high":0.5,"very_high":0.8}},"alert_from":"watch"}""");
        Assert.Throws<InvalidDataException>(() => RiskBands.Load(path));
    }

    static OutlookService.OutlookFile File1(DateTimeOffset issued, params (string Hazard, string Level, double? P)[] rows)
    {
        var start = new DateTimeOffset(issued.UtcDateTime.Date.AddDays(1).AddHours(12), TimeSpan.Zero);
        var day = new OutlookService.FileDay(1, start.ToString("yyyy-MM-dd"), start, start.AddDays(1), 1, "final");
        return new OutlookService.OutlookFile("outlook", issued, new() { ["flood"] = "m", ["heat"] = "m" }, "wx-v2", [],
            [new("88589c9803fffff", 6.5, 3.39)], [day],
            rows.Select(r => new OutlookService.FileLevel("88589c9803fffff", r.Hazard, 1, r.Level, r.P, "review")).ToList());
    }

    [Fact]
    public async Task The_public_outlook_carries_the_category_the_bands_and_the_words()
    {
        using var own = new ApiFactory();                // own database: other tests import newer outlooks
        using var scope = own.Services.CreateScope();
        var svc = scope.ServiceProvider.GetRequiredService<OutlookService>();
        await svc.Import(File1(DateTimeOffset.UtcNow.AddMinutes(-3), ("flood", "watch", 0.03), ("heat", "unknown", null)));
        var o = await own.CreateClient().GetFromJsonAsync<JsonElement>("/public/outlook?lang=pcm");
        var lv = o.GetProperty("levels").EnumerateArray().Where(l => l.GetProperty("cellId").GetString() == "88589c9803fffff").ToList();
        var flood = lv.Single(l => l.GetProperty("hazard").GetString() == "flood");
        var heat = lv.Single(l => l.GetProperty("hazard").GetString() == "heat");
        Assert.Equal("watch", flood.GetProperty("level").GetString());           // the model's level is kept for operators
        Assert.Equal("none", flood.GetProperty("risk").GetString());             // a 3% chance is not shown as "Watch"
        Assert.Equal("unavailable", heat.GetProperty("risk").GetString());       // no data is not "no risk"
        Assert.Equal(JsonValueKind.Null, heat.GetProperty("probability").ValueKind);
        var risk = o.GetProperty("risk");
        Assert.Equal(0.25, risk.GetProperty("thresholds").GetProperty("flood").GetProperty("moderate").GetDouble());
        Assert.Equal(0.5, risk.GetProperty("thresholds").GetProperty("heat").GetProperty("moderate").GetDouble());
        Assert.Equal("moderate", risk.GetProperty("alertFrom").GetString());
        Assert.Equal("No risk wey we expect", risk.GetProperty("names").GetProperty("none").GetString());
        Assert.False(o.GetProperty("stale").GetBoolean());
    }

    [Fact]
    public async Task An_old_outlook_is_marked_stale()
    {
        using var scope = _f.Services.CreateScope();
        var svc = new OutlookService(scope.ServiceProvider.GetRequiredService<Ground.Api.Data.GroundDb>(), new Later());
        var o = await svc.Latest("en");
        if (o.IssuedAt is not null) Assert.True(o.Stale);
    }

    sealed class Later : TimeProvider { public override DateTimeOffset GetUtcNow() => DateTimeOffset.UtcNow.AddDays(3); }

    [Fact]
    public async Task The_previous_evenings_category_is_given_for_changes()
    {
        using var own = new ApiFactory();
        using var scope = own.Services.CreateScope();
        var svc = scope.ServiceProvider.GetRequiredService<OutlookService>();
        var t = DateTimeOffset.UtcNow.AddMinutes(-2);
        await svc.Import(File1(t.AddSeconds(-30), ("flood", "watch", 0.12)));
        await svc.Import(File1(t, ("flood", "amber", 0.55)));
        var l = (await svc.Latest("en")).Levels.Single(x => x.CellId == "88589c9803fffff" && x.Hazard == "flood");
        Assert.Equal("high", l.Risk);
        Assert.Equal("low", l.PreviousRisk);
    }
}
