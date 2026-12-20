using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;

namespace Ground.Api.Tests;

public sealed class ApiFactory : WebApplicationFactory<Program>
{
    readonly string _db = Path.Combine(Path.GetTempPath(), $"ground-test-{Guid.NewGuid():N}.db");

    protected override void ConfigureWebHost(IWebHostBuilder builder)
    {
        builder.UseEnvironment("Testing");
        // UseSetting, not ConfigureAppConfiguration: Program.cs reads these before Build().
        builder.UseSetting("Database:Provider", "sqlite");
        builder.UseSetting("Database:ConnectionString", $"Data Source={_db}");
        builder.UseSetting("Warnings:RunExpiryJob", "false");
    }

    public void Seed()
    {
        using var scope = Services.CreateScope();
        var db = scope.ServiceProvider.GetRequiredService<GroundDb>();
        if (db.Users.Any())
            return;                                        // each test class's factory seeds once
        var hasher = new PasswordHasher<AppUser>();
        foreach (var (name, role) in new[] { ("op", "operator"), ("rev", "reviewer") })
        {
            var u = new AppUser { Username = name, Role = role };
            u.PasswordHash = hasher.HashPassword(u, "pw-" + name);
            db.Users.Add(u);
        }
        db.SaveChanges();
    }

    protected override void Dispose(bool disposing)
    {
        base.Dispose(disposing);
        try { File.Delete(_db); } catch (IOException) { }
    }
}

public class ApiTests : IClassFixture<ApiFactory>
{
    readonly ApiFactory _f;
    static bool _seeded;
    static readonly object Lock = new();

    public ApiTests(ApiFactory f)
    {
        _f = f;
        lock (Lock)
        {
            if (!_seeded) { f.Seed(); _seeded = true; }
        }
    }

    async Task<HttpClient> SignedIn(string user)
    {
        var c = _f.CreateClient(new WebApplicationFactoryClientOptions { HandleCookies = true });
        var r = await c.PostAsJsonAsync("/auth/login", new { username = user, password = "pw-" + user });
        r.EnsureSuccessStatusCode();
        return c;
    }

    static ImportService.RunFile Run(DateTimeOffset issue, string category = "high") => new(
        issue, issue, issue.AddHours(24), "test-model", "wx-v2", JsonDocument.Parse("{\"forecast\":{\"age_hours\":3}}").RootElement,
        new() { new("c1", "g", "Yaba"), new("c2", "g", "Bariga") },
        new()
        {
            new("c1", 0.9f, 0.85f, new short[] { 1 }, false, category, JsonDocument.Parse("[{\"text\":\"forecast rain 34 mm\"}]").RootElement, JsonDocument.Parse("{}").RootElement),
            new("c2", 0.1f, 0.05f, new short[] { 0 }, false, "low", JsonDocument.Parse("[]").RootElement, JsonDocument.Parse("{}").RootElement),
        },
        new() { new("c1", issue.AddDays(-30), issue.AddDays(-29), null, null, "protocol", null, "v1-draft") });

    async Task<(int, int, int)> Import(DateTimeOffset issue, string category = "high")
    {
        using var scope = _f.Services.CreateScope();
        return await scope.ServiceProvider.GetRequiredService<ImportService>().Import(Run(issue, category));
    }

    [Fact]
    public async Task Everything_but_health_needs_a_signed_in_user()
    {
        var c = _f.CreateClient();
        Assert.Equal(HttpStatusCode.OK, (await c.GetAsync("/health")).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await c.GetAsync("/predictions")).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await c.PostAsJsonAsync("/auth/login", new { username = "op", password = "wrong" })).StatusCode);
    }

    [Fact]
    public async Task Import_is_idempotent_and_drafts_high_risk_cells()
    {
        var issue = DateTimeOffset.UtcNow.Date.AddDays(2).AddHours(12);
        var t = new DateTimeOffset(issue, TimeSpan.Zero);
        var first = await Import(t);
        var again = await Import(t);
        Assert.Equal((2, 0, 1), first);
        Assert.Equal((0, 2, 0), again);
    }

    [Fact]
    public async Task Heat_runs_are_kept_apart_from_flood_runs()
    {
        var t = new DateTimeOffset(DateTimeOffset.UtcNow.Date.AddDays(9).AddHours(12), TimeSpan.Zero);
        using (var scope = _f.Services.CreateScope())
        {
            var svc = scope.ServiceProvider.GetRequiredService<ImportService>();
            var flood = await svc.Import(Run(t));
            var heat = await svc.Import(Run(t) with { Hazard = "heat" });
            Assert.Equal((2, 0, 1), flood);
            Assert.Equal((2, 0, 1), heat);                      // same cells and time, other hazard: not a duplicate
            await Assert.ThrowsAsync<InvalidDataException>(() => svc.Import(Run(t) with { Hazard = "drought" }));
        }
        var c = await SignedIn("op");
        var body = await c.GetFromJsonAsync<JsonElement>("/predictions?hazard=heat");
        Assert.All(body.GetProperty("data").EnumerateArray(), p => Assert.Equal("heat", p.GetProperty("hazard").GetString()));
        var warnings = await c.GetFromJsonAsync<JsonElement>("/warnings?status=draft");
        Assert.Contains(warnings.GetProperty("data").EnumerateArray(), w => w.GetProperty("hazard").GetString() == "heat");
    }

    [Fact]
    public async Task Every_response_carries_the_meta_and_says_experimental()
    {
        await Import(new DateTimeOffset(DateTimeOffset.UtcNow.Date.AddDays(3).AddHours(12), TimeSpan.Zero));
        var c = await SignedIn("op");
        var body = await c.GetFromJsonAsync<JsonElement>("/predictions");
        var meta = body.GetProperty("meta");
        Assert.True(meta.GetProperty("experimental").GetBoolean());
        Assert.Equal("test-model", meta.GetProperty("modelVersion").GetString());
        Assert.NotEqual(JsonValueKind.Null, meta.GetProperty("windowEnd").ValueKind);
        Assert.Equal(JsonValueKind.Object, meta.GetProperty("dataFreshness").ValueKind);
        var first = body.GetProperty("data")[0];
        Assert.Equal("Warning", first.GetProperty("level").GetString());
        Assert.Equal("forecast rain 34 mm", first.GetProperty("drivers")[0].GetProperty("text").GetString());
    }

    [Fact]
    public async Task Only_an_operator_activates_and_the_history_is_kept()
    {
        await Import(new DateTimeOffset(DateTimeOffset.UtcNow.Date.AddDays(4).AddHours(12), TimeSpan.Zero));
        var op = await SignedIn("op");
        var rev = await SignedIn("rev");
        var drafts = await op.GetFromJsonAsync<JsonElement>("/warnings?status=draft");
        var id = drafts.GetProperty("data")[0].GetProperty("warningId").GetString();
        Assert.Equal(HttpStatusCode.Forbidden, (await rev.PostAsJsonAsync($"/warnings/{id}/activate", new { reason = "x" })).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await op.PostAsJsonAsync($"/warnings/{id}/activate", new { reason = "" })).StatusCode);
        var ok = await op.PostAsJsonAsync($"/warnings/{id}/activate", new { reason = "checked with the duty officer" });
        Assert.Equal(HttpStatusCode.OK, ok.StatusCode);
        var events = await op.GetFromJsonAsync<JsonElement>($"/warnings/{id}/events");
        var last = events.GetProperty("data").EnumerateArray().Last();
        Assert.Equal("active", last.GetProperty("toStatus").GetString());
        Assert.Equal("op", last.GetProperty("actor").GetString());
    }

    [Fact]
    public async Task Reviewers_label_from_the_queue_and_a_zero_needs_a_basis()
    {
        await Import(new DateTimeOffset(DateTimeOffset.UtcNow.Date.AddDays(5).AddHours(12), TimeSpan.Zero));
        var rev = await SignedIn("rev");
        var op = await SignedIn("op");
        Assert.Equal(HttpStatusCode.Forbidden, (await op.GetAsync("/labels/review-queue")).StatusCode);
        var queue = await rev.GetFromJsonAsync<JsonElement>("/labels/review-queue");
        var id = queue.GetProperty("data")[0].GetProperty("labelId").GetInt64();
        var bad = await rev.PostAsJsonAsync($"/labels/{id}/review", new { label = 0, rationale = "dry" });
        Assert.Equal(HttpStatusCode.BadRequest, bad.StatusCode);
        var good = await rev.PostAsJsonAsync($"/labels/{id}/review", new { label = 0, negativeBasis = "dry_window", rationale = "IMERG 1 mm" });
        Assert.Equal(HttpStatusCode.OK, good.StatusCode);
        var twice = await rev.PostAsJsonAsync($"/labels/{id}/review", new { label = 1, rationale = "changed my mind" });
        Assert.Equal(HttpStatusCode.Conflict, twice.StatusCode);
    }
}
