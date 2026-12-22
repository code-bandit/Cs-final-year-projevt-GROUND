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
    public void Every_committed_template_passes_the_automatic_check()
    {
        var c = TemplateCatalog.Load(RepoCsv());
        var failed = c.All.Select(t => (t, r: MessageCheck.Run(t, c.All.Where(x => x.TemplateId == t.TemplateId))))
            .Where(x => !x.r.Passed)
            .Select(x => $"{x.t.TemplateId}/{x.t.Language}: " + string.Join("; ", x.r.Items.Where(i => !i.Ok).Select(i => $"{i.Name}: {i.Detail}")))
            .ToList();
        Assert.True(failed.Count == 0, string.Join("\n", failed));
    }

    static Template T(string text, string lang = "en", string level = "warning", string sev = "red") =>
        new("flood-" + level + "-" + sev, "flood", level, sev, level == "watch", lang, text);

    [Theory]
    [InlineData("Flood warning (red) for {area} from {start}: serious flooding. Move people to safety and do not cross water.", "Placeholders")]
    [InlineData("Flood warning (amber) for {area} from {start} to {end}: move people to safety and do not cross water.", "Names the level")]
    [InlineData("Flood warning (red) for {area} from {start} to {end}: the forecast is uncertain. Move people and avoid water.", "Certainty matches the level")]
    [InlineData("Flood warning (red) for {area} from {start} to {end}: serious flooding is very likely.", "Tells people what to do")]
    [InlineData("Flood warning (red) for {area} from {start} to {end}: call 08031234567 or see www.x.ng. Move and avoid water.", "No links or stray numbers")]
    public void The_check_catches_common_mistakes(string text, string failing)
    {
        var r = MessageCheck.Run(T(text), []);
        Assert.Contains(r.Items, i => i.Name == failing && !i.Ok);
    }

    [Fact]
    public void The_check_catches_stripped_yoruba_tone_marks_and_language_mismatch()
    {
        var good = "Ìkìlọ̀ ìkún omi (pupa) fún {area} láti {start} sí {end}: ẹ kó ènìyàn lọ sí ibi ààbò, ẹ má ṣe sọdá omi, kí ẹ sì tẹ̀lé LASEMA.";
        var stripped = MessageCheck.Strip(good).Replace("lasema", "LASEMA");
        Assert.True(MessageCheck.Run(T(good, "yo"), []).Items.Single(i => i.Name == "Yoruba tone marks").Ok);
        Assert.False(MessageCheck.Run(T(stripped, "yo"), []).Items.Single(i => i.Name == "Yoruba tone marks").Ok);
        var en = T("Flood warning (red) for {area} from {start} to {end}: move people to safety and do not cross water.");
        var r = MessageCheck.Run(T(good, "yo"), [en]);
        Assert.Contains(r.Items, i => i.Name == "Matches the other languages" && !i.Ok && i.Detail.Contains("LASEMA"));
    }

    [Fact]
    public async Task A_passing_check_plus_one_reviewer_approves_and_a_human_can_still_block()
    {
        var text = "Flood warning (red) for {area} from {start} to {end}: serious flooding is likely. Move people to safety and do not cross floodwater.";
        var cat = new TemplateCatalog(TemplateCatalog.Languages.SelectMany(l => new[]
        {
            new Template("flood-warning-red", "flood", "warning", "red", false, l, l == "en" ? text : $"[{l}] {{area}}"),
            new Template("flood-watch-any", "flood", "watch", "any", true, l, "{area}"),
        }).ToList());
        var svc = Service(cat);
        async Task<TemplateStatus> En() => (await svc.Statuses()).Single(s => s.Template.TemplateId == "flood-warning-red" && s.Template.Language == "en");
        Assert.True((await En()).Check.Passed);
        Assert.Equal("awaiting review", (await En()).Status);
        await svc.Review("flood-warning-red", "en", "ade", "approve", "");
        Assert.Equal("approved", (await En()).Status);                 // check + one fluent reviewer
        await svc.Review("flood-warning-red", "en", "bola", "changes", "say 'tonight'");
        Assert.Equal("changes requested", (await En()).Status);
        // with the check switched off, two humans are needed again
        var strict = new MessageService(_db, cat, _clock, autoCheckCounts: false);
        await svc.Review("flood-warning-red", "en", "bola", "approve", "");
        Assert.Equal("approved", (await En()).Status);
        _db.TemplateApprovals.RemoveRange(_db.TemplateApprovals.Where(a => a.Reviewer == "bola"));
        await _db.SaveChangesAsync();
        Assert.Equal("awaiting review", (await strict.Statuses()).Single(s => s.Template.TemplateId == "flood-warning-red" && s.Template.Language == "en").Status);
        await Assert.ThrowsAsync<LifecycleException>(() => svc.Review("flood-warning-red", "en", MessageCheck.Reviewer, "approve", ""));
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
