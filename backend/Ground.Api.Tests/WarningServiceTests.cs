using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.Data.Sqlite;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Tests;

public class ManualClock(DateTimeOffset now) : TimeProvider
{
    public DateTimeOffset Now { get; set; } = now;
    public override DateTimeOffset GetUtcNow() => Now;
}

/// <summary>The warning lifecycle of handbook §11.2, on a real (SQLite) database with its unique indexes.</summary>
public sealed class WarningServiceTests : IDisposable
{
    readonly SqliteConnection _conn = new("Data Source=:memory:");
    readonly GroundDb _db;
    readonly ManualClock _clock = new(new DateTimeOffset(2026, 6, 1, 13, 0, 0, TimeSpan.Zero));
    readonly WarningService _svc;
    static readonly DateTimeOffset Issue = new(2026, 6, 1, 12, 0, 0, TimeSpan.Zero);

    public WarningServiceTests()
    {
        _conn.Open();
        _db = new GroundDb(new DbContextOptionsBuilder<GroundDb>().UseSqlite(_conn).Options);
        _db.Database.EnsureCreated();
        _svc = new WarningService(_db, _clock, new SeverityPolicy());
    }

    public void Dispose()
    {
        _db.Dispose();
        _conn.Dispose();
    }

    Prediction Pred(string cell, string category, float? p = 0.7f, DateTimeOffset? issue = null)
    {
        var t = issue ?? Issue;
        var pr = new Prediction
        {
            CellId = cell, IssueTime = t, WindowStart = t, WindowEnd = t.AddHours(24), ModelVersion = "m1",
            FeatureVersion = "wx-v2", Score = 0.7f, Probability = p, RiskCategory = category, CreatedAt = t,
        };
        _db.Predictions.Add(pr);
        _db.SaveChanges();
        return pr;
    }

    List<WarningEvent> Events(Guid id) => _db.WarningEvents.Where(e => e.WarningId == id).OrderBy(e => e.EventId).ToList();

    [Fact]
    public async Task Only_high_risk_becomes_a_draft()
    {
        Assert.Null(await _svc.DraftFromPrediction(Pred("a", "low")));
        Assert.Null(await _svc.DraftFromPrediction(Pred("b", "review")));
        Assert.Null(await _svc.DraftFromPrediction(Pred("c", "insufficient_data")));
        var w = await _svc.DraftFromPrediction(Pred("d", "high", 0.85f));
        Assert.NotNull(w);
        Assert.Equal(WarningStatus.Draft, w!.Status);
        Assert.Equal("red", w.Severity);
        Assert.Equal(Issue.AddHours(24), w.ExpiresAt);
        Assert.Single(Events(w.WarningId));
    }

    [Fact]
    public async Task A_second_high_prediction_updates_the_draft_instead_of_adding_one()
    {
        var w1 = await _svc.DraftFromPrediction(Pred("a", "high", 0.55f));
        var p2 = Pred("a", "high", 0.9f, Issue.AddHours(1));
        var w2 = await _svc.DraftFromPrediction(p2);
        Assert.Equal(w1!.WarningId, w2!.WarningId);
        Assert.Single(_db.Warnings.Where(w => w.CellId == "a"));
        Assert.Equal(p2.PredictionId, w2.PredictionId);
        Assert.Equal("red", w2.Severity);
        Assert.Equal(2, Events(w2.WarningId).Count);
    }

    [Fact]
    public async Task Activation_needs_an_operator_and_a_reason_and_is_audited()
    {
        var w = await _svc.DraftFromPrediction(Pred("a", "high"));
        var e1 = await Assert.ThrowsAsync<LifecycleException>(() => _svc.Activate(w!.WarningId, "op", " "));
        Assert.Equal(400, e1.Status);
        var a = await _svc.Activate(w!.WarningId, "op", "drains blocked on Herbert Macaulay Way");
        Assert.Equal(WarningStatus.Active, a.Status);
        Assert.Equal("op", a.ReviewedBy);
        Assert.Equal(_clock.Now, a.IssuedAt);
        var last = Events(a.WarningId).Last();
        Assert.Equal(("draft", "active", "op"), (last.FromStatus, last.ToStatus, last.Actor));
    }

    [Fact]
    public async Task Activating_a_replacement_cancels_the_old_warning_in_the_same_step()
    {
        var old = await _svc.DraftFromPrediction(Pred("a", "high"));
        await _svc.Activate(old!.WarningId, "op", "first");
        var repl = await _svc.DraftFromPrediction(Pred("a", "high", 0.9f, Issue.AddHours(2)));
        Assert.Equal(old.WarningId, repl!.ReplacesWarningId);
        await _svc.Activate(repl.WarningId, "op", "newer forecast");
        _db.ChangeTracker.Clear();
        Assert.Equal(WarningStatus.Cancelled, _db.Warnings.Find(old.WarningId)!.Status);
        Assert.Single(_db.Warnings.Where(w => w.CellId == "a" && w.Status == WarningStatus.Active));
        Assert.Contains(Events(old.WarningId), e => e.ToStatus == "cancelled" && e.Reason.Contains(repl.WarningId.ToString()));
    }

    [Fact]
    public async Task A_cancelled_warning_never_comes_back()
    {
        var w = await _svc.DraftFromPrediction(Pred("a", "high"));
        await _svc.Cancel(w!.WarningId, "op", "false alarm: no rain fell");
        var e = await Assert.ThrowsAsync<LifecycleException>(() => _svc.Activate(w.WarningId, "op", "try again"));
        Assert.Equal(409, e.Status);
        var e2 = await Assert.ThrowsAsync<LifecycleException>(() => _svc.Cancel(w.WarningId, "op", "again"));
        Assert.Equal(409, e2.Status);
    }

    [Fact]
    public async Task Warnings_expire_at_the_end_of_their_window()
    {
        var active = await _svc.DraftFromPrediction(Pred("a", "high"));
        await _svc.Activate(active!.WarningId, "op", "go");
        var draft = await _svc.DraftFromPrediction(Pred("b", "high"));
        _clock.Now = Issue.AddHours(25);
        Assert.Equal(2, await _svc.ExpireDue());
        _db.ChangeTracker.Clear();
        Assert.Equal(WarningStatus.Expired, _db.Warnings.Find(active.WarningId)!.Status);
        Assert.Equal(WarningStatus.Cancelled, _db.Warnings.Find(draft!.WarningId)!.Status);
        var late = await Assert.ThrowsAsync<LifecycleException>(() => _svc.Activate(draft.WarningId, "op", "late"));
        Assert.Equal(409, late.Status);
    }

    [Fact]
    public async Task No_draft_for_a_window_that_has_already_ended()
    {
        _clock.Now = Issue.AddDays(3);
        Assert.Null(await _svc.DraftFromPrediction(Pred("a", "high")));
    }

    [Fact]
    public void The_database_itself_refuses_two_active_warnings_for_one_cell()
    {
        Warning Make() => new()
        {
            WarningId = Guid.NewGuid(), CellId = "z", Status = WarningStatus.Active, Severity = "yellow",
            ModelVersion = "m1", Reason = "x", ExpiresAt = Issue.AddHours(24), UpdatedAt = Issue,
        };
        _db.Warnings.Add(Make());
        _db.SaveChanges();
        _db.Warnings.Add(Make());
        Assert.Throws<DbUpdateException>(() => _db.SaveChanges());
    }
}
