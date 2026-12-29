using System.Security.Claims;
using System.Text.Json;
using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Authentication.Cookies;
using Microsoft.AspNetCore.Identity;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Api;

public static class Roles
{
    public const string Operator = "operator", Reviewer = "reviewer";
}

public record LoginRequest(string Username, string Password);
public record ReasonRequest(string Reason);
public record ReviewRequest(short? Label, string? NegativeBasis, string Rationale);
public record TemplateReviewRequest(string Decision, string? Comment);
public record ComprehensionRequest(int Tested, int Understood, string? Notes);

/// <summary>Every response carries issue time, window, model version and data freshness (§11.3).</summary>
public record Meta(DateTimeOffset? IssueTime, DateTimeOffset? WindowStart, DateTimeOffset? WindowEnd,
                   string? ModelVersion, JsonElement? DataFreshness, DateTimeOffset? LastSuccessfulRun,
                   bool Experimental, string Notice);

public record Envelope<T>(Meta Meta, T Data);

public static class Endpoints
{
    const string Notice = "Experimental research output. Not a public warning; nothing is sent to the public.";
    static readonly AppUser DummyUser = new() { Username = "-", Role = Roles.Reviewer, PasswordHash = "" };
    static readonly string DummyHash = new PasswordHasher<AppUser>().HashPassword(DummyUser, Guid.NewGuid().ToString());
    static readonly string[] Bases = { "dry_window", "sar_no_new_water", "reviewer_confirmed" };

    static async Task<Meta> MetaFor(GroundDb db, DateTimeOffset? issueTime = null, string hazard = "flood")
    {
        var run = await db.Runs.Where(r => r.Status == "succeeded" && r.Hazard == hazard)
            .OrderByDescending(r => r.IssueTime).FirstOrDefaultAsync();
        var t = issueTime ?? run?.IssueTime;
        var p = t is null ? null : await db.Predictions.Where(x => x.IssueTime == t && x.Hazard == hazard).FirstOrDefaultAsync();
        JsonElement? fresh = run is null ? null : JsonDocument.Parse(run.Freshness).RootElement.Clone();
        return new Meta(t, p?.WindowStart, p?.WindowEnd, p?.ModelVersion ?? run?.ModelVersion, fresh,
                        run?.FinishedAt, true, Notice);
    }

    static object PredictionDto(Prediction p) => new
    {
        p.PredictionId, p.CellId, p.Hazard, p.IssueTime, p.WindowStart, p.WindowEnd, p.ModelVersion, p.FeatureVersion,
        p.Score, p.Probability, ConformalSet = p.ConformalSet, p.EmptySet,
        Category = p.RiskCategory,
        Level = p.RiskCategory switch
        {
            "high" => "Warning", "review" => "Watch", "low" => "No alert", _ => "Insufficient data",
        },
        DataFreshness = JsonDocument.Parse(p.DataFreshness).RootElement,
        Drivers = JsonDocument.Parse(p.Drivers).RootElement,
    };

    public static void Map(WebApplication app)
    {
        // ---------------------------------------------------------------- auth
        app.MapPost("/auth/login", async (LoginRequest req, GroundDb db, HttpContext http, LoginLimiter limiter, SessionStore sessions, ILogger<LoginLimiter> log) =>
        {
            var client = http.Connection.RemoteIpAddress?.ToString() ?? "unknown";
            if (limiter.Blocked(req.Username, client))
            {
                log.LogWarning("sign-in refused (too many failures) for {User} from {Client}", req.Username, client);
                http.Response.Headers.RetryAfter = ((int)limiter.Window.TotalSeconds).ToString();
                return Results.StatusCode(StatusCodes.Status429TooManyRequests);
            }
            var u = string.IsNullOrEmpty(req.Username) ? null : await db.Users.FindAsync(req.Username);
            var hasher = new PasswordHasher<AppUser>();
            // QA D-12: an unknown user is checked against a dummy hash, so both failures take the same time.
            bool ok;
            if (u is null) { hasher.VerifyHashedPassword(DummyUser, DummyHash, req.Password ?? ""); ok = false; }
            else ok = hasher.VerifyHashedPassword(u, u.PasswordHash, req.Password ?? "") != PasswordVerificationResult.Failed;
            if (!ok || u is null)
            {
                limiter.Failed(req.Username, client);
                log.LogWarning("failed sign-in for {User} from {Client}", req.Username, client);
                return Results.Unauthorized();
            }
            limiter.Succeeded(req.Username);
            var id = new ClaimsIdentity(new[] { new Claim(ClaimTypes.Name, u.Username), new Claim(ClaimTypes.Role, u.Role),
                                                new Claim(SessionStore.Claim, sessions.Start(TimeSpan.FromHours(8))) },
                                        CookieAuthenticationDefaults.AuthenticationScheme);
            await http.SignInAsync(CookieAuthenticationDefaults.AuthenticationScheme, new ClaimsPrincipal(id));
            return Results.Ok(new { u.Username, u.Role });
        });
        app.MapPost("/auth/logout", async (HttpContext http, SessionStore sessions) =>
        {
            sessions.End(http.User.FindFirst(SessionStore.Claim)?.Value);
            await http.SignOutAsync(CookieAuthenticationDefaults.AuthenticationScheme);
            return Results.NoContent();
        });
        app.MapGet("/auth/me", (ClaimsPrincipal user) => user.Identity?.IsAuthenticated == true
            ? Results.Ok(new { Username = user.Identity.Name, Role = user.FindFirstValue(ClaimTypes.Role) })
            : Results.Unauthorized());

        // ---------------------------------------------------------------- read
        app.MapGet("/health", async (GroundDb db) =>
            Results.Ok(new Envelope<object>(await MetaFor(db), new { Status = "ok", Database = await db.Database.CanConnectAsync() })));

        app.MapGet("/metadata", async (GroundDb db) =>
        {
            var runs = await db.Runs.OrderByDescending(r => r.StartedAt).Take(5).ToListAsync();
            return Results.Ok(new Envelope<object>(await MetaFor(db), new
            {
                Runs = runs.Select(r => new { r.IssueTime, r.ModelVersion, r.FeatureVersion, r.Status, r.Rows, r.FinishedAt }),
                Cells = await db.Cells.CountAsync(),
            }));
        }).RequireAuthorization();

        app.MapGet("/predictions", async (DateTimeOffset? issue_time, string? hazard, GroundDb db) =>
        {
            var hz = hazard ?? "flood";
            var meta = await MetaFor(db, issue_time, hz);
            if (meta.IssueTime is null)
                return Results.Ok(new Envelope<object[]>(meta, Array.Empty<object>()));
            var rows = await db.Predictions.Where(p => p.IssueTime == meta.IssueTime && p.Hazard == hz).ToListAsync();
            return Results.Ok(new Envelope<IEnumerable<object>>(meta, rows.OrderByDescending(p => p.Score).Select(PredictionDto)));
        }).RequireAuthorization();

        app.MapGet("/cells/{cellId}/predictions", async (string cellId, string? hazard, GroundDb db) =>
        {
            var hz = hazard ?? "flood";
            var rows = await db.Predictions.Where(p => p.CellId == cellId && p.Hazard == hz).ToListAsync();
            return Results.Ok(new Envelope<IEnumerable<object>>(await MetaFor(db, null, hz),
                rows.OrderByDescending(p => p.IssueTime).Take(60).Select(PredictionDto)));
        }).RequireAuthorization();

        app.MapGet("/warnings", async (string? status, GroundDb db) =>
        {
            var q = db.Warnings.AsQueryable();
            if (!string.IsNullOrEmpty(status))
                q = q.Where(w => w.Status == status);
            var rows = await q.ToListAsync();
            return Results.Ok(new Envelope<IEnumerable<Warning>>(await MetaFor(db), rows.OrderByDescending(w => w.UpdatedAt)));
        }).RequireAuthorization();

        app.MapGet("/warnings/{id:guid}/events", async (Guid id, GroundDb db) =>
        {
            var rows = await db.WarningEvents.Where(e => e.WarningId == id).ToListAsync();
            return Results.Ok(new Envelope<IEnumerable<WarningEvent>>(await MetaFor(db), rows.OrderBy(e => e.At).ThenBy(e => e.EventId)));
        }).RequireAuthorization();

        // ---------------------------------------------------------------- operator
        app.MapPost("/warnings/{id:guid}/activate", async (Guid id, ReasonRequest req, WarningService svc, GroundDb db, OutlookCache cache, ClaimsPrincipal user) =>
            await Transition(() => svc.Activate(id, user.Identity!.Name!, req.Reason), db, cache))
            .RequireAuthorization(p => p.RequireRole(Roles.Operator));

        app.MapPost("/warnings/{id:guid}/cancel", async (Guid id, ReasonRequest req, WarningService svc, GroundDb db, OutlookCache cache, ClaimsPrincipal user) =>
            await Transition(() => svc.Cancel(id, user.Identity!.Name!, req.Reason), db, cache))
            .RequireAuthorization(p => p.RequireRole(Roles.Operator));

        // ---------------------------------------------------------------- messages (§11.4)
        app.MapGet("/templates", async (MessageService msgs, GroundDb db) =>
            Results.Ok(new Envelope<List<TemplateStatus>>(await MetaFor(db), await msgs.Statuses())))
            .RequireAuthorization();

        app.MapGet("/warnings/{id:guid}/messages", async (Guid id, MessageService msgs, GroundDb db) =>
        {
            var w = await db.Warnings.FindAsync(id);
            return w is null ? Results.NotFound()
                : Results.Ok(new Envelope<List<RenderedMessage>>(await MetaFor(db), await msgs.ForWarning(w)));
        }).RequireAuthorization();

        app.MapPost("/templates/{templateId}/{language}/review",
            async (string templateId, string language, TemplateReviewRequest req, MessageService msgs, GroundDb db, OutlookCache cache, ClaimsPrincipal user) =>
            {
                try
                {
                    var a = await msgs.Review(templateId, language, user.Identity!.Name!, req.Decision, req.Comment ?? "");
                    cache.Invalidate();                      // approved wording is shown in the public warnings
                    return Results.Ok(new Envelope<TemplateApproval>(await MetaFor(db), a));
                }
                catch (LifecycleException e) { return Results.Json(new { error = e.Message }, statusCode: e.Status); }
            }).RequireAuthorization(p => p.RequireRole(Roles.Reviewer));

        app.MapPost("/templates/{templateId}/{language}/comprehension",
            async (string templateId, string language, ComprehensionRequest req, MessageService msgs, GroundDb db, OutlookCache cache, ClaimsPrincipal user) =>
            {
                try
                {
                    var r = await msgs.RecordTest(templateId, language, user.Identity!.Name!, req.Tested, req.Understood, req.Notes ?? "");
                    cache.Invalidate();                      // approved wording is shown in the public warnings
                    return Results.Ok(new Envelope<ComprehensionTest>(await MetaFor(db), r));
                }
                catch (LifecycleException e) { return Results.Json(new { error = e.Message }, statusCode: e.Status); }
            }).RequireAuthorization(p => p.RequireRole(Roles.Reviewer));

        // ---------------------------------------------------------------- reviewer
        app.MapGet("/labels/review-queue", async (GroundDb db) =>
        {
            var reviewed = db.Labels.Where(l => l.Method == "reviewed");
            var queue = await db.Labels
                .Where(l => l.Method != "reviewed" &&
                            !reviewed.Any(r => r.CellId == l.CellId && r.WindowStart == l.WindowStart && r.Hazard == l.Hazard))
                .ToListAsync();
            return Results.Ok(new Envelope<IEnumerable<Label>>(await MetaFor(db),
                queue.OrderByDescending(l => l.Value.HasValue).ThenByDescending(l => l.WindowStart).Take(200)));
        }).RequireAuthorization(p => p.RequireRole(Roles.Reviewer));

        app.MapPost("/labels/{id:long}/review", async (long id, ReviewRequest req, GroundDb db, ClaimsPrincipal user, TimeProvider clock) =>
        {
            var src = await db.Labels.FindAsync(id);
            if (src is null)
                return Results.NotFound();
            if (req.Label is not (null or 0 or 1))
                return Results.BadRequest(new { error = "label must be 1, 0 or null (unknown)" });
            if (req.Label == 0 && !Bases.Contains(req.NegativeBasis))
                return Results.BadRequest(new { error = "a 0 needs a negative basis: " + string.Join(", ", Bases) });
            if (string.IsNullOrWhiteSpace(req.Rationale))
                return Results.BadRequest(new { error = "a one-line rationale is required" });
            var exists = await db.Labels.AnyAsync(l => l.CellId == src.CellId && l.WindowStart == src.WindowStart &&
                                                      l.Hazard == src.Hazard && l.Method == "reviewed" &&
                                                      l.ProtocolVersion == src.ProtocolVersion);
            if (exists)
                return Results.Conflict(new { error = "this cell-window has already been reviewed" });
            var r = new Label
            {
                CellId = src.CellId, WindowStart = src.WindowStart, WindowEnd = src.WindowEnd, Hazard = src.Hazard,
                Value = req.Label, NegativeBasis = req.Label == 0 ? req.NegativeBasis : null, Method = "reviewed",
                EvidenceIds = src.EvidenceIds, ProtocolVersion = src.ProtocolVersion,
                ReviewerCode = user.Identity!.Name, ReviewedAt = clock.GetUtcNow(), Rationale = req.Rationale,
            };
            db.Labels.Add(r);
            await db.SaveChangesAsync();
            return Results.Ok(new Envelope<Label>(await MetaFor(db), r));
        }).RequireAuthorization(p => p.RequireRole(Roles.Reviewer));
    }

    static async Task<IResult> Transition(Func<Task<Warning>> act, GroundDb db, OutlookCache cache)
    {
        try
        {
            var w = await act();
            cache.Invalidate();                              // the public outlook shows operator warnings
            return Results.Ok(new Envelope<Warning>(await MetaFor(db), w));
        }
        catch (LifecycleException e)
        {
            return Results.Json(new { error = e.Message }, statusCode: e.Status);
        }
    }
}
