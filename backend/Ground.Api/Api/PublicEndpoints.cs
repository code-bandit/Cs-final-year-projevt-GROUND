using System.Security.Claims;
using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Api;

/// <summary>
/// What the resident app may see and send (D-030). Only warnings an operator has activated are
/// shown, with message text only where two reviewers approved it (§11.4); drafts and labels never
/// leave the dashboard. The two-week outlook (D-033) is automatic and says so. Reports go to a reviewer queue, never straight to labels.
/// </summary>
public static class PublicEndpoints
{
    public const string Notice = "Test build of a research system. Not an official warning service: follow LASEMA and NEMA.";

    /// <summary>How long the public warnings list may be reused before the database is read again.</summary>
    public static readonly TimeSpan WarningsTtl = TimeSpan.FromSeconds(15);

    public record PublicCell(string CellId, string? AreaName, double? Lat, double? Lon);
    record ActiveRow(DateTimeOffset ExpiresAt, object Row);

    /// <summary>Active warnings, most severe first, with the approved wording in <paramref name="language"/>.
    /// Expiry is left to the caller, which checks it against the time of each request.</summary>
    static async Task<List<ActiveRow>> ActiveWarnings(string language, GroundDb db, MessageService msgs)
    {
        var active = (await db.Warnings.Where(w => w.Status == WarningStatus.Active).ToListAsync())
            .OrderByDescending(w => w.Severity).ToList();
        var cells = await db.Cells.ToDictionaryAsync(c => c.CellId, c => c.AreaName);
        var rows = new List<ActiveRow>();
        foreach (var w in active)
        {
            var text = (await msgs.ForWarning(w)).FirstOrDefault(m => m.Language == language && m.Status == "approved")?.Text;
            rows.Add(new ActiveRow(w.ExpiresAt, new
            {
                w.WarningId, w.CellId, Area = cells.GetValueOrDefault(w.CellId), w.Hazard, w.Severity,
                w.IssuedAt, w.ExpiresAt, Message = text,
                // D-043: the prediction behind the warning, in the same categories as the outlook
                w.Probability, Risk = RiskBands.Current.ForAlarm(w.Hazard, w.Probability, w.Severity, operatorWarning: true),
                w.UpdatedAt,
                MessageStatus = text is null ? "awaiting approved wording" : "approved",
            }));
        }
        return rows;
    }

    public static void Map(WebApplication app)
    {
        var pub = app.MapGroup("/public").RequireCors("app").RequireRateLimiting("public");

        pub.MapGet("/warnings", async (string? lang, GroundDb db, MessageService msgs, TimeProvider clock, OutlookCache cache) =>
        {
            var language = lang ?? "en";
            // Load test 29 Dec 2026: the active warnings and their approved wording are read from the database at most
            // every WarningsTtl (and again at once after an operator or reviewer change, which clears the cache). Expiry
            // is still checked on every request, so a warning never outlives its window because of the cache.
            var snapshot = OutlookService.Notice.ContainsKey(language)
                ? await cache.Remember($"warnings:{language}", WarningsTtl, () => ActiveWarnings(language, db, msgs))
                : await ActiveWarnings(language, db, msgs);   // unknown language: not cached (keys stay a fixed set)
            var now = clock.GetUtcNow();
            var rows = snapshot.Where(x => x.ExpiresAt > now).Select(x => x.Row).ToList();
            return Results.Ok(new { Notice, Language = language, GeneratedAt = now, Warnings = rows });
        });

        pub.MapGet("/cells", async (GroundDb db, OutlookCache cache) =>
            Results.Ok(await cache.Remember("cells", OutlookCache.Ttl, async () =>
                await db.Cells.Select(c => new PublicCell(c.CellId, c.AreaName, c.CentroidLat, c.CentroidLon)).ToListAsync())));

        // D-033: every cell's levels, so the phone picks its own cell and its location never reaches the server.
        pub.MapGet("/outlook", async (string? lang, OutlookService outlook, OutlookCache cache, GroundDb db, CancellationToken ct) =>
            Results.Text(await cache.Get(lang, db, outlook, ct), "application/json; charset=utf-8"));

        // D-034: outlook alarms by push. Only an anonymous Expo push token, the area and the language are kept.
        pub.MapPost("/push/subscribe", async (PushSubscribeRequest req, HttpContext http, PushService push, PushLimiter limiter, CancellationToken ct) =>
        {
            if (!limiter.Allow(http.Connection.RemoteIpAddress?.ToString() ?? "unknown"))
                return Results.StatusCode(429);
            var problem = await push.Subscribe(req, ct);
            return problem is null ? Results.Ok(new { Status = "subscribed" }) : Results.BadRequest(new { error = problem });
        });
        pub.MapGet("/push/vapid", (WebPushKeys keys) => Results.Ok(new { keys.PublicKey }));
        pub.MapPost("/push/subscribe-web", async (WebSubscribeRequest req, HttpContext http, PushService push, PushLimiter limiter, CancellationToken ct) =>
        {
            if (!limiter.Allow(http.Connection.RemoteIpAddress?.ToString() ?? "unknown"))
                return Results.StatusCode(429);
            var problem = await push.SubscribeWeb(req, ct);
            return problem is null ? Results.Ok(new { Status = "subscribed" }) : Results.BadRequest(new { error = problem });
        });
        pub.MapPost("/push/unsubscribe", async (PushUnsubscribeRequest req, PushService push, CancellationToken ct) =>
            Results.Ok(new { Removed = await push.Unsubscribe(req.Token ?? "", ct) }));

        pub.MapPost("/reports", async (ReportRequest req, HttpContext http, GroundDb db, TimeProvider clock, ReportLimiter limiter) =>
        {
            var now = clock.GetUtcNow();
            var problem = Reports.Problem(req, now);
            if (problem is not null)
                return Results.BadRequest(new { error = problem });
            if (!limiter.Allow(http.Connection.RemoteIpAddress?.ToString() ?? "unknown"))
                return Results.StatusCode(429);
            var r = Reports.From(req, now);
            // QA D-14: the same report sent again within an hour (double tap, retry on a bad network) is not stored twice.
            var same = (await db.Reports.Where(x => x.Lat == r.Lat && x.Lon == r.Lon && x.Description == r.Description
                                                    && x.Severity == r.Severity).ToListAsync())
                       .FirstOrDefault(x => x.ReceivedAt >= now.AddHours(-1));
            if (same is not null)
                return Results.Ok(new { same.ReportId, Status = "received", Message = "Thank you. We already have this report." });
            db.Reports.Add(r);
            await db.SaveChangesAsync();
            return Results.Ok(new { r.ReportId, Status = "received", Message = "Thank you. A reviewer will check your report." });
        });

        pub.MapPost("/advisor", async (AdvisorRequest req, HttpContext http, AdvisorService advisor, AdvisorLimiter limiter, CancellationToken ct) =>
        {
            if (string.IsNullOrWhiteSpace(req.Question) || req.Question.Length > 500)
                return Results.BadRequest(new { error = "ask a question of up to 500 characters" });
            if (!limiter.Allow(http.Connection.RemoteIpAddress?.ToString() ?? "unknown"))
                return Results.StatusCode(429);
            return Results.Ok(await advisor.Ask(req, ct));
        });

        // ---------------------------------------------------------------- reviewers (dashboard)
        app.MapGet("/reports", async (string? status, GroundDb db) =>
        {
            var s = status ?? ReportStatus.New;
            var rows = (await db.Reports.Where(r => r.Status == s).ToListAsync()).OrderByDescending(r => r.ReceivedAt);
            return Results.Ok(rows);
        }).RequireAuthorization(p => p.RequireRole(Roles.Reviewer));

        app.MapPost("/reports/{id:guid}/review", async (Guid id, ReportReview req, GroundDb db, ClaimsPrincipal user, TimeProvider clock) =>
        {
            var r = await db.Reports.FindAsync(id);
            if (r is null)
                return Results.NotFound();
            if (r.Status != ReportStatus.New)
                return Results.Conflict(new { error = "this report has already been reviewed" });
            if (req.Decision is not ("accept" or "reject"))
                return Results.BadRequest(new { error = "decision must be accept or reject" });
            if (string.IsNullOrWhiteSpace(req.Note))
                return Results.BadRequest(new { error = "a one-line note is required" });
            if (req.Severity is not null and (< 1 or > 3))
                return Results.BadRequest(new { error = "severity must be 1, 2 or 3" });
            r.Status = req.Decision == "accept" ? ReportStatus.Accepted : ReportStatus.Rejected;
            r.Severity = req.Severity ?? r.Severity;
            r.PlaceText = req.PlaceText is null ? r.PlaceText : Reports.Mask(req.PlaceText);
            r.ReviewedBy = user.Identity!.Name;
            r.ReviewedAt = clock.GetUtcNow();
            r.ReviewNote = Reports.Mask(req.Note);
            await db.SaveChangesAsync();
            return Results.Ok(r);
        }).RequireAuthorization(p => p.RequireRole(Roles.Reviewer));

        app.MapGet("/reports/evidence.csv", async (GroundDb db) =>
        {
            var rows = (await db.Reports.Where(r => r.Status == ReportStatus.Accepted).ToListAsync()).OrderBy(r => r.ObservedAt);
            return Results.Text(Reports.EvidenceCsv(rows), "text/csv");
        }).RequireAuthorization(p => p.RequireRole(Roles.Reviewer));
    }
}

public record ReportReview(string Decision, string Note, short? Severity, string? PlaceText);
