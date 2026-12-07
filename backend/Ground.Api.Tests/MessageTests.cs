using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.Data.Sqlite;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Tests;

public sealed class MessageTests : IDisposable
{
    readonly SqliteConnection _conn = new("Data Source=:memory:");
    readonly GroundDb _db;
    readonly ManualClock _clock = new(new DateTimeOffset(2026, 6, 1, 13, 0, 0, TimeSpan.Zero));

    public MessageTests()
    {
        _conn.Open();
        _db = new GroundDb(new DbContextOptionsBuilder<GroundDb>().UseSqlite(_conn).Options);
        _db.Database.EnsureCreated();
    }

    public void Dispose()
    {
        _db.Dispose();
        _conn.Dispose();
    }

    static string RepoCsv()
    {
        var d = new DirectoryInfo(AppContext.BaseDirectory);
        while (d is not null && !File.Exists(Path.Combine(d.FullName, "configs", "message_templates.csv")))
            d = d.Parent;
        return Path.Combine(d!.FullName, "configs", "message_templates.csv");
    }

    static TemplateCatalog Catalog(string text = "Flood warning for {area} from {start} to {end}.") =>
        new(TemplateCatalog.Languages.SelectMany(l => new[]
        {
            new Template("flood-warning-red", "flood", "warning", "red", false, l, $"[{l}] {text}"),
            new Template("flood-watch-any", "flood", "watch", "any", true, l, $"[{l}] uncertain, check again {{area}}"),
        }).ToList());

    MessageService Service(TemplateCatalog c) => new(_db, c, _clock);

    [Fact]
    public void The_committed_templates_load_in_all_three_languages()
    {
        var c = TemplateCatalog.Load(RepoCsv());
        Assert.Equal(24, c.All.Count);
        Assert.All(c.All.GroupBy(t => t.TemplateId), g => Assert.Equal(3, g.Count()));
        Assert.Contains(c.All, t => t.Language == "yo" && t.Text.Contains("ìkún omi"));
    }

    [Fact]
    public void A_missing_language_or_unknown_placeholder_is_refused()
    {
        var rows = new List<Template> { new("x", "flood", "warning", "red", false, "en", "hi {area}") };
        Assert.Throws<InvalidDataException>(() => new TemplateCatalog(rows));
        var bad = TemplateCatalog.Languages.Select(l => new Template("x", "flood", "warning", "red", false, l, "{name}")).ToList();
        var e = Assert.Throws<InvalidDataException>(() => new TemplateCatalog(bad));
        Assert.Contains("unknown placeholder {name}", e.Message);
    }

    [Theory]
    [InlineData(new short[] { 1 }, "flood-warning-red")]
    [InlineData(new short[] { 0, 1 }, "flood-watch-any")]
    [InlineData(new short[0], "flood-watch-any")]
    public void An_uncertain_set_always_gets_the_watch_template(short[] set, string expected) =>
        Assert.Equal(expected, TemplateCatalog.TemplateIdFor("flood", "red", set));

    [Fact]
    public async Task Two_different_reviewers_must_approve_the_exact_text()
    {
        var svc = Service(Catalog());
        Assert.Equal("awaiting review", await Status());
        await svc.Review("flood-warning-red", "yo", "ade", "approve", "");
        await svc.Review("flood-warning-red", "yo", "ade", "approve", "again");      // the same person twice counts once
        Assert.Equal("awaiting review", await Status());
        await svc.Review("flood-warning-red", "yo", "bola", "approve", "");
        Assert.Equal("approved", await Status());
        await svc.Review("flood-warning-red", "yo", "bola", "changes", "tone marks on 'ìkún'");
        Assert.Equal("changes requested", await Status());
        await Assert.ThrowsAsync<LifecycleException>(() => svc.Review("flood-warning-red", "yo", "c", "changes", ""));

        async Task<string> Status() => (await svc.Statuses()).Single(s => s.Template.TemplateId == "flood-warning-red" && s.Template.Language == "yo").Status;
    }

    [Fact]
    public async Task Editing_a_text_voids_its_approvals()
    {
        var svc = Service(Catalog());
        await svc.Review("flood-warning-red", "en", "a", "approve", "");
        await svc.Review("flood-warning-red", "en", "b", "approve", "");
        var edited = Service(Catalog("Serious flooding likely in {area} from {start} to {end}."));
        var s = (await edited.Statuses()).Single(x => x.Template.TemplateId == "flood-warning-red" && x.Template.Language == "en");
        Assert.Equal("awaiting review", s.Status);
        Assert.Empty(s.Approvals);
    }

    [Fact]
    public async Task Only_approved_texts_are_rendered_and_times_are_in_lagos()
    {
        var svc = Service(Catalog());
        var issue = new DateTimeOffset(2026, 6, 1, 12, 0, 0, TimeSpan.Zero);
        _db.Cells.Add(new Cell { CellId = "c1", GridVersion = "g", AreaName = "Akoka" });
        var p = new Prediction
        {
            CellId = "c1", IssueTime = issue, WindowStart = issue, WindowEnd = issue.AddHours(24), ModelVersion = "m",
            FeatureVersion = "f", RiskCategory = "high", CreatedAt = issue,
        };
        _db.Predictions.Add(p);
        _db.SaveChanges();
        var w = new Warning { WarningId = Guid.NewGuid(), CellId = "c1", Severity = "red", PredictionId = p.PredictionId,
                              ConformalSet = new short[] { 1 }, ExpiresAt = issue.AddHours(24) };
        await svc.Review("flood-warning-red", "en", "a", "approve", "");
        await svc.Review("flood-warning-red", "en", "b", "approve", "");
        var msgs = await svc.ForWarning(w);
        var en = msgs.Single(m => m.Language == "en");
        Assert.Equal("[en] Flood warning for Akoka from 01/06 13:00 to 02/06 13:00.", en.Text);
        var yo = msgs.Single(m => m.Language == "yo");
        Assert.Null(yo.Text);                                   // not reviewed: shown as missing, never as an unreviewed text
        Assert.Equal("awaiting review", yo.Status);
    }

    [Fact]
    public async Task Comprehension_counts_are_checked()
    {
        var svc = Service(Catalog());
        await Assert.ThrowsAsync<LifecycleException>(() => svc.RecordTest("flood-warning-red", "pcm", "r", 5, 6, ""));
        var t = await svc.RecordTest("flood-warning-red", "pcm", "r", 6, 5, "one person misread 'amber'");
        Assert.Equal((6, 5), (t.Tested, t.Understood));
    }
}
