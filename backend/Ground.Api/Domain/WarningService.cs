using Ground.Api.Data;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Domain;

/// <summary>
/// Warning lifecycle (handbook §11.2):
///
///   draft ──review──► active ──expiry──► expired
///     │                  │
///     └──► cancelled ◄───┘
///
/// - The prediction job may only create or update a draft, and only for a high-risk prediction.
///   An existing draft for the cell is updated, never duplicated.
/// - Only an operator activates, with a reason. Activating a replacement cancels the active warning
///   for the same cell in the same transaction, so there is never a gap or an overlap.
/// - A cancelled or expired warning never comes back. An active warning always expires by the end of
///   its window. Every transition writes a warning_events row: who, when, why.
/// - Nothing here sends anything to the public (Phase 1).
/// </summary>
public class WarningService(GroundDb db, TimeProvider clock, SeverityPolicy severity)
{
    public const string System = "system";

    public async Task<Warning?> DraftFromPrediction(Prediction p, CancellationToken ct = default)
    {
        if (p.RiskCategory != "high")
            return null;                                   // only high risk becomes a draft
        var now = clock.GetUtcNow();
        if (p.WindowEnd <= now)
            return null;                                   // nothing to warn about any more
        await using var tx = await db.Database.BeginTransactionAsync(ct);
        var draft = await db.Warnings.SingleOrDefaultAsync(
            w => w.CellId == p.CellId && w.Hazard == p.Hazard && w.Status == WarningStatus.Draft, ct);
        var active = await db.Warnings.SingleOrDefaultAsync(
            w => w.CellId == p.CellId && w.Hazard == p.Hazard && w.Status == WarningStatus.Active, ct);
        var reason = $"model {p.ModelVersion}: risk high for window {p.WindowStart:yyyy-MM-dd HH:mm} to {p.WindowEnd:yyyy-MM-dd HH:mm} UTC";
        if (draft is null)
        {
            draft = new Warning
            {
                WarningId = Guid.NewGuid(), CellId = p.CellId, Hazard = p.Hazard, Status = WarningStatus.Draft,
                ReplacesWarningId = active?.WarningId,
            };
            db.Warnings.Add(draft);
            Event(draft, null, WarningStatus.Draft, System, reason);
        }
        else
        {
            Event(draft, WarningStatus.Draft, WarningStatus.Draft, System, "updated with a newer prediction: " + reason);
            draft.ReplacesWarningId = active?.WarningId;
        }
        draft.PredictionId = p.PredictionId;
        draft.ModelVersion = p.ModelVersion;
        draft.Probability = p.Probability;
        draft.ConformalSet = p.ConformalSet;
        draft.Severity = severity.For(p);
        draft.Reason = reason;
        draft.ExpiresAt = p.WindowEnd;
        draft.UpdatedAt = now;
        await db.SaveChangesAsync(ct);
        await tx.CommitAsync(ct);
        return draft;
    }

    public async Task<Warning> Activate(Guid id, string operatorName, string reason, CancellationToken ct = default)
    {
        Require(reason, operatorName);
        var now = clock.GetUtcNow();
        await using var tx = await db.Database.BeginTransactionAsync(ct);
        var w = await db.Warnings.SingleOrDefaultAsync(x => x.WarningId == id, ct)
                ?? throw new LifecycleException(404, "warning not found");
        if (w.Status != WarningStatus.Draft)
            throw new LifecycleException(409, $"only a draft can be activated (this one is {w.Status})");
        if (w.ExpiresAt <= now)
            throw new LifecycleException(409, "the window of this draft has already ended");
        var current = await db.Warnings.SingleOrDefaultAsync(
            x => x.CellId == w.CellId && x.Hazard == w.Hazard && x.Status == WarningStatus.Active, ct);
        if (current is not null)
        {
            Event(current, WarningStatus.Active, WarningStatus.Cancelled, operatorName, $"replaced by {w.WarningId}: {reason}");
            current.Status = WarningStatus.Cancelled;
            current.UpdatedAt = now;
            w.ReplacesWarningId = current.WarningId;
            await db.SaveChangesAsync(ct);                 // the old one leaves 'active' before the new one enters
        }
        Event(w, WarningStatus.Draft, WarningStatus.Active, operatorName, reason);
        w.Status = WarningStatus.Active;
        w.IssuedAt = now;
        w.ReviewedBy = operatorName;
        w.UpdatedAt = now;
        await db.SaveChangesAsync(ct);
        await tx.CommitAsync(ct);
        return w;
    }

    public async Task<Warning> Cancel(Guid id, string operatorName, string reason, CancellationToken ct = default)
    {
        Require(reason, operatorName);
        await using var tx = await db.Database.BeginTransactionAsync(ct);
        var w = await db.Warnings.SingleOrDefaultAsync(x => x.WarningId == id, ct)
                ?? throw new LifecycleException(404, "warning not found");
        if (w.Status is not (WarningStatus.Draft or WarningStatus.Active))
            throw new LifecycleException(409, $"a {w.Status} warning can't be cancelled");
        Event(w, w.Status, WarningStatus.Cancelled, operatorName, reason);
        w.Status = WarningStatus.Cancelled;
        w.UpdatedAt = clock.GetUtcNow();
        await db.SaveChangesAsync(ct);
        await tx.CommitAsync(ct);
        return w;
    }

    /// <summary>Active warnings whose window has ended become expired; stale drafts are cancelled.</summary>
    public async Task<int> ExpireDue(CancellationToken ct = default)
    {
        var now = clock.GetUtcNow();
        await using var tx = await db.Database.BeginTransactionAsync(ct);
        var due = await db.Warnings.Where(x => x.Status == WarningStatus.Active || x.Status == WarningStatus.Draft)
            .ToListAsync(ct);
        var n = 0;
        foreach (var w in due.Where(x => x.ExpiresAt <= now))
        {
            var to = w.Status == WarningStatus.Active ? WarningStatus.Expired : WarningStatus.Cancelled;
            Event(w, w.Status, to, System, w.Status == WarningStatus.Active ? "window ended" : "draft not reviewed before its window ended");
            w.Status = to;
            w.UpdatedAt = now;
            n++;
        }
        await db.SaveChangesAsync(ct);
        await tx.CommitAsync(ct);
        return n;
    }

    void Event(Warning w, string? from, string to, string actor, string reason) =>
        db.WarningEvents.Add(new WarningEvent
        {
            WarningId = w.WarningId, FromStatus = from, ToStatus = to, Actor = actor, Reason = reason,
            At = clock.GetUtcNow(),
        });

    static void Require(string reason, string actor)
    {
        if (string.IsNullOrWhiteSpace(actor))
            throw new LifecycleException(401, "an operator must be signed in");
        if (string.IsNullOrWhiteSpace(reason))
            throw new LifecycleException(400, "a reason is required");
    }
}

public class LifecycleException(int status, string message) : Exception(message)
{
    public int Status { get; } = status;
}

/// <summary>
/// Warning colour from the calibrated probability (proposed, D-019): red ≥ 0.8, amber ≥ 0.5,
/// yellow otherwise. Without a probability (calibration not yet validated) a warning is yellow.
/// </summary>
public class SeverityPolicy(double amber = 0.5, double red = 0.8)
{
    public string For(Prediction p) => p.Probability switch
    {
        null => "yellow",
        var x when x >= red => "red",
        var x when x >= amber => "amber",
        _ => "yellow",
    };
}
