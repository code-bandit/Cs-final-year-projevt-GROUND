using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging.Abstractions;
using Xunit.Abstractions;

namespace Ground.Api.Tests;

/// <summary>Grounded outlook answers (D-042), on a real evening outlook (22 Dec 2026) with the real area names.</summary>
public class OutlookAdvisorTests : IClassFixture<ApiFactory>
{
    readonly ApiFactory _f;
    readonly ITestOutputHelper _out;
    public OutlookAdvisorTests(ApiFactory f, ITestOutputHelper o) { _f = f; _out = o; }

    static readonly string Root = Path.Combine(AppContext.BaseDirectory, "../../../../..");
    static readonly DateTimeOffset Issued = DateTimeOffset.Parse("2026-12-22T04:56:00+00:00");

    sealed class Clock(DateTimeOffset now) : TimeProvider { public override DateTimeOffset GetUtcNow() => now; }

    async Task<GroundDb> Db(IServiceScope scope)
    {
        var db = scope.ServiceProvider.GetRequiredService<GroundDb>();
        if (!db.OutlookIssues.Any())
        {
            var file = OutlookService.Read(Path.Combine(Root, "ml/data/export/outlook/outlook_20261222T0456.json"));
            var names = AreaNames.Load(Path.Combine(Root, "configs/area_names.csv")).ByCell;
            file = file with { Cells = file.Cells.Select(c => c with { Area = names.GetValueOrDefault(c.CellId) }).ToList() };
            await new OutlookService(db, new Clock(Issued)).Import(file);
        }
        return db;
    }

    AdvisorService Advisor(GroundDb db, TimeProvider clock)
    {
        var dir = Path.Combine(Root, "configs/advisor");
        return new AdvisorService(AdvisorKnowledge.Load(dir), AdvisorAnswers.Load(dir), db, clock,
            new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?> { ["Advisor:Mode"] = "intent" }).Build(),
            null!, NullLogger<AdvisorService>.Instance);
    }

    async Task<AdvisorAnswer> Ask(string q, string lang = "en", string? cell = null, string? area = null, TimeSpan? after = null)
    {
        using var scope = _f.Services.CreateScope();
        var db = await Db(scope);
        var a = await Advisor(db, new Clock(Issued + (after ?? TimeSpan.FromHours(2)))).Ask(new AdvisorRequest(q, lang, cell, area));
        _out.WriteLine($"Q: {q}\n[{a.Engine}/{a.Intent}] area={a.Area}\n{a.Answer}\n");
        return a;
    }

    [Theory]
    [InlineData("North-East of Makoko (2)", "Makoko")]
    [InlineData("Ebute-Metta South-East", "Ebute-Metta")]
    [InlineData("Akoka", "Akoka")]
    [InlineData("South-East of Akoka", "Akoka")]
    public void Base_place_drops_directions(string name, string place) => Assert.Equal(place, OutlookAdvisor.BasePlace(name));

    [Fact]
    public async Task An_area_question_is_answered_from_the_stored_outlook()
    {
        var a = await Ask("Will Akoka flood this week?");
        Assert.Equal("outlook", a.Engine);
        Assert.Equal("Akoka", a.Area);
        Assert.Contains("Flood outlook for Akoka", a.Answer);
        Assert.DoesNotContain("Heat outlook", a.Answer);
        Assert.Contains("stack-wx-v2-415179a1", a.Answer);                   // model version from the issue
        Assert.Contains("22 Dec", a.Answer);                                  // issue time
        Assert.Contains("confidence final", a.Answer);
        Assert.Contains("Chance is", a.Answer);                               // chance and confidence kept apart
        Assert.DoesNotContain("out of date", a.Answer);
    }

    [Fact]
    public async Task Follow_ups_keep_the_area_and_an_old_outlook_is_flagged()
    {
        var a = await Ask("and the heat?", area: "Akoka");
        Assert.Equal("outlook", a.Engine);
        Assert.Contains("Heat outlook for Akoka", a.Answer);
        var old = await Ask("what is the flood risk tomorrow in Yaba?", after: TimeSpan.FromHours(40));
        Assert.Contains("out of date", old.Answer);
    }

    [Fact]
    public async Task Compare_why_concepts_and_unknown_area()
    {
        var c = await Ask("Compare flood risk in Yaba and Onike");
        Assert.Contains("Yaba", c.Answer);
        Assert.Contains("Onike", c.Answer);
        Assert.Null(c.Area);
        var why = await Ask("Why is my area at this level?", cell: "88589c9801fffff");
        Assert.Contains("does not store reasons", why.Answer);              // no daily predictions loaded: says so
        var concept = await Ask("What does chance and confidence mean?");
        Assert.Contains("not a promise", concept.Answer);
        var which = await Ask("What is the flood risk this week?");
        Assert.Contains("Which area", which.Answer);
        var pcm = await Ask("Flood go dey Makoko this week?", "pcm");
        Assert.Contains("Flood outlook for Makoko", pcm.Answer);
        Assert.Contains("person never check am", pcm.Answer);
    }

    [Fact]
    public async Task Safety_and_advice_questions_keep_the_reviewed_answers()
    {
        Assert.NotEqual("outlook", (await Ask("Is it safe to walk through flood water?")).Engine);
        Assert.NotEqual("outlook", (await Ask("What should I do in a heatwave?")).Engine);
        Assert.NotEqual("outlook", (await Ask("What does Amber mean?")).Engine);
        Assert.NotEqual("outlook", (await Ask("Water is entering my house in Akoka, what do I do?")).Engine);
    }
}
