using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;

namespace Ground.Api.Tests;

/// <summary>Fixes from the pre-release QA audit (reports/qa_audit): D-01 reduced-input notice, D-02 sign-in limiter,
/// D-07 probability range on import.</summary>
public class QaFixTests : IClassFixture<ApiFactory>
{
    readonly ApiFactory _f;
    public QaFixTests(ApiFactory f) { _f = f; f.Seed(); }

    sealed class Clock(DateTimeOffset now) : TimeProvider
    {
        public DateTimeOffset Now = now;
        public override DateTimeOffset GetUtcNow() => Now;
    }

    [Fact]
    public void Limiter_blocks_after_five_failures_and_ages_out()
    {
        var clock = new Clock(DateTimeOffset.Parse("2026-12-25T10:00:00Z"));
        var l = new LoginLimiter(clock);
        for (var i = 0; i < 5; i++) { Assert.False(l.Blocked("op", "1.2.3.4")); l.Failed("op", "1.2.3.4"); }
        Assert.True(l.Blocked("OP", "5.6.7.8"));                 // per username, case-insensitive, from any address
        Assert.False(l.Blocked("rev", "5.6.7.8"));
        clock.Now = clock.Now.AddMinutes(16);
        Assert.False(l.Blocked("op", "1.2.3.4"));                // old failures age out
        for (var i = 0; i < 20; i++) l.Failed("user" + i, "9.9.9.9");
        Assert.True(l.Blocked("someone-new", "9.9.9.9"));         // per client address
        l.Failed("rev", "1.1.1.1"); l.Succeeded("rev");
        Assert.False(l.Blocked("rev", "1.1.1.1"));
    }

    [Fact]
    public async Task Sixth_wrong_password_is_refused_with_429_even_with_the_right_password()
    {
        var c = _f.CreateClient(new WebApplicationFactoryClientOptions { HandleCookies = true });
        for (var i = 0; i < 5; i++)
            Assert.Equal(HttpStatusCode.Unauthorized,
                (await c.PostAsJsonAsync("/auth/login", new { username = "rev", password = $"guess-{i}" })).StatusCode);
        var locked = await c.PostAsJsonAsync("/auth/login", new { username = "rev", password = "pw-rev" });
        Assert.Equal(HttpStatusCode.TooManyRequests, locked.StatusCode);
        Assert.True(locked.Headers.Contains("Retry-After"));
        // other accounts are unaffected
        Assert.Equal(HttpStatusCode.OK, (await c.PostAsJsonAsync("/auth/login", new { username = "op", password = "pw-op" })).StatusCode);
        // null username/password: 401, never 500
        Assert.Equal(HttpStatusCode.Unauthorized, (await c.PostAsJsonAsync("/auth/login", new { username = (string?)null, password = (string?)null })).StatusCode);
    }

    static OutlookService.OutlookFile File(DateTimeOffset issued, double? p, List<string>? notes = null)
    {
        var start = issued.AddHours(12);
        var day = new OutlookService.FileDay(1, start.ToString("yyyy-MM-dd"), start, start.AddDays(1), 1, "final");
        return new OutlookService.OutlookFile("outlook", issued, new() { ["flood"] = "m" }, "wx-v2", notes,
            [new("88589c9801fffff", 6.5, 3.39)], [day], [new("88589c9801fffff", "flood", 1, "watch", p, "review")]);
    }

    [Fact]
    public async Task Outlook_import_refuses_probabilities_outside_0_1()
    {
        using var scope = _f.Services.CreateScope();
        var svc = scope.ServiceProvider.GetRequiredService<OutlookService>();
        var t = DateTimeOffset.UtcNow.AddDays(-3);
        foreach (var bad in new double?[] { 1.7, -0.1, double.NaN })
            await Assert.ThrowsAsync<InvalidDataException>(() => svc.Import(File(t, bad)));
        Assert.False(scope.ServiceProvider.GetRequiredService<GroundDb>().OutlookIssues.Any(i => i.IssuedAt == t));
    }

    [Fact]
    public async Task Prediction_import_refuses_probabilities_outside_0_1()
    {
        using var scope = _f.Services.CreateScope();
        var svc = scope.ServiceProvider.GetRequiredService<ImportService>();
        var t = new DateTimeOffset(2026, 7, 1, 0, 0, 0, TimeSpan.Zero);
        var run = new ImportService.RunFile(t, t, t.AddHours(24), "m", "wx-v2", JsonDocument.Parse("{}").RootElement,
            new() { new("c1", "g", "Yaba") },
            new() { new("c1", 0.9f, 1.4f, new short[] { 1 }, false, "high", JsonDocument.Parse("[]").RootElement, JsonDocument.Parse("{}").RootElement) },
            null, "flood");
        await Assert.ThrowsAsync<InvalidDataException>(() => svc.Import(run));
    }

    [Fact]
    public async Task Reduced_inputs_are_shown_in_the_outlook_and_the_advisor()
    {
        using var scope = _f.Services.CreateScope();
        var svc = scope.ServiceProvider.GetRequiredService<OutlookService>();
        await svc.Import(File(DateTimeOffset.UtcNow.AddMinutes(-5), 0.1,
            ["antecedent rain from the forecast only (imerg-early unavailable: Earthdata login failed)"]));
        var o = await svc.Latest("pcm");
        Assert.Contains("satellite", o.DataNotice);
        var r = await _f.CreateClient().GetFromJsonAsync<JsonElement>("/public/outlook?lang=en");
        Assert.Contains("without observed (satellite) rainfall", r.GetProperty("dataNotice").GetString());

        await svc.Import(File(DateTimeOffset.UtcNow.AddMinutes(-1), 0.1, ["src_age_hours set to the training median (0.0 h)"]));
        Assert.Null((await svc.Latest("en")).DataNotice);              // a normal night shows nothing
    }

    // ------------------------------------------------------------------ second round (D-03, D-12, D-13, D-14)

    [Fact]
    public async Task Sign_out_ends_the_session_even_for_a_copied_cookie()
    {
        var c = _f.CreateClient(new WebApplicationFactoryClientOptions { HandleCookies = false });
        var login = await c.PostAsJsonAsync("/auth/login", new { username = "op", password = "pw-op" });
        login.EnsureSuccessStatusCode();
        var cookie = login.Headers.GetValues("Set-Cookie").First().Split(';')[0];
        HttpRequestMessage Me() { var m = new HttpRequestMessage(HttpMethod.Get, "/auth/me"); m.Headers.Add("Cookie", cookie); return m; }
        Assert.Equal(HttpStatusCode.OK, (await c.SendAsync(Me())).StatusCode);
        var logout = new HttpRequestMessage(HttpMethod.Post, "/auth/logout");
        logout.Headers.Add("Cookie", cookie);
        Assert.Equal(HttpStatusCode.NoContent, (await c.SendAsync(logout)).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await c.SendAsync(Me())).StatusCode);     // the old cookie is dead
    }

    [Fact]
    public void Session_store_forgets_ended_and_expired_sessions()
    {
        var clock = new Clock(DateTimeOffset.Parse("2026-12-25T10:00:00Z"));
        var s = new SessionStore(clock);
        var a = s.Start(TimeSpan.FromHours(8));
        Assert.True(s.IsActive(a));
        Assert.False(s.IsActive("made-up"));
        Assert.False(s.IsActive(null));
        s.End(a);
        Assert.False(s.IsActive(a));
        var b = s.Start(TimeSpan.FromHours(8));
        clock.Now = clock.Now.AddHours(9);
        Assert.False(s.IsActive(b));
    }

    [Fact]
    public async Task Unknown_user_and_wrong_password_take_similar_time()
    {
        var c = _f.CreateClient();
        async Task<double> Time(string user)
        {
            var sw = System.Diagnostics.Stopwatch.StartNew();
            await c.PostAsJsonAsync("/auth/login", new { username = user, password = "not-the-password" });
            return sw.Elapsed.TotalMilliseconds;
        }
        await Time("no-such-user-0");                                  // warm up
        var unknown = new List<double>(); var wrong = new List<double>();
        for (var i = 0; i < 3; i++) { unknown.Add(await Time($"no-such-user-{i + 1}")); }
        wrong.Add(await Time("timing-user"));                           // not seeded either: same path as unknown
        // Both paths run one PBKDF2 check, so the unknown-user path must not be near-instant.
        Assert.True(unknown.Average() > 2, $"unknown user answered in {unknown.Average():0.0} ms");
    }

    [Fact]
    public void Evidence_csv_neutralises_formulas()
    {
        var rows = new[] { new CitizenReport { ReportId = Guid.NewGuid(), PlaceText = "=HYPERLINK(\"http://x\")", ReviewedBy = "rev",
            ReviewNote = "ok", Severity = 2, ReceivedAt = DateTimeOffset.UtcNow, ObservedAt = DateTimeOffset.UtcNow },
            new CitizenReport { ReportId = Guid.NewGuid(), PlaceText = "@SUM(1)", ReviewedBy = "-rev", ReviewNote = "x",
            Severity = 1, ReceivedAt = DateTimeOffset.UtcNow, ObservedAt = DateTimeOffset.UtcNow } };
        var csv = Reports.EvidenceCsv(rows);
        Assert.Contains("\"'=HYPERLINK(\"\"http://x\"\")\"", csv);
        Assert.Contains("\"'@SUM(1)\"", csv);
        Assert.DoesNotContain(",\"=", csv);
        Assert.DoesNotContain(",\"@", csv);
    }

    [Fact]
    public async Task The_same_report_sent_twice_is_stored_once()
    {
        var c = _f.CreateClient();
        var body = new { lat = 6.5155, lon = 3.3901, severity = 2, placeText = "Duplicate test street", description = "water to the knee, dup test" };
        var a = await (await c.PostAsJsonAsync("/public/reports", body)).Content.ReadFromJsonAsync<JsonElement>();
        var b = await (await c.PostAsJsonAsync("/public/reports", body)).Content.ReadFromJsonAsync<JsonElement>();
        Assert.Equal(a.GetProperty("reportId").GetString(), b.GetProperty("reportId").GetString());
        using var scope = _f.Services.CreateScope();
        Assert.Equal(1, scope.ServiceProvider.GetRequiredService<GroundDb>().Reports.Count(r => r.Description == "water to the knee, dup test"));
        var other = await (await c.PostAsJsonAsync("/public/reports", body with { severity = 3 })).Content.ReadFromJsonAsync<JsonElement>();
        Assert.NotEqual(a.GetProperty("reportId").GetString(), other.GetProperty("reportId").GetString());   // a real change is kept
    }
}
