using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;

namespace Ground.Api.Tests;

/// <summary>Fixes from the 10,000-user load test (reports/load_10k/investigation): a reasoned 503 with Retry-After,
/// and cached public responses that still follow operator changes and warning expiry.</summary>
public class LoadFixTests
{
    [Fact]
    public async Task A_refused_request_says_it_is_busy_and_when_to_come_back()
    {
        using var f0 = new ApiFactory();
        using var f = f0.WithWebHostBuilder(b => b.UseSetting("Public:MaxConcurrent", "1").UseSetting("Public:QueueLimit", "0"));
        var c = f.CreateClient();
        HttpResponseMessage? busy = null;
        for (var burst = 0; burst < 5 && busy is null; burst++)   // one request at a time, none queued: a burst is refused
            busy = (await Task.WhenAll(Enumerable.Range(0, 50).Select(_ => c.GetAsync("/public/outlook?lang=en"))))
                .FirstOrDefault(r => r.StatusCode == HttpStatusCode.ServiceUnavailable);
        Assert.NotNull(busy);
        Assert.Equal("30", busy!.Headers.RetryAfter?.ToString());
        var body = await busy.Content.ReadFromJsonAsync<JsonElement>();
        Assert.Contains("busy", body.GetProperty("error").GetString());
        Assert.Equal(30, body.GetProperty("retryAfterSeconds").GetInt32());
        Assert.True(f.Services.GetRequiredService<BusyLog>().Total >= 1);
        Assert.Equal(HttpStatusCode.OK, (await c.GetAsync("/public/cells")).StatusCode);   // and it recovers at once
    }

    sealed class Clock(DateTimeOffset now) : TimeProvider
    {
        public DateTimeOffset Now = now;
        public override DateTimeOffset GetUtcNow() => Now;
    }

    sealed class Lines : ILogger<BusyLog>
    {
        public readonly List<string> All = [];
        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
        public bool IsEnabled(LogLevel level) => true;
        public void Log<TState>(LogLevel level, EventId id, TState state, Exception? e, Func<TState, Exception?, string> f) =>
            All.Add(f(state, e));
    }

    [Fact]
    public void Every_refusal_is_counted_in_the_log_without_a_line_for_each()
    {
        var clock = new Clock(DateTimeOffset.Parse("2026-12-29T10:00:00Z"));
        var lines = new Lines();
        using var busy = new BusyLog(clock, lines);
        for (var i = 0; i < 1869; i++) busy.Rejected();          // a spike shorter than a minute
        Assert.Single(lines.All);                                 // the first refusal is reported at once
        Assert.Contains(" 1 requests refused", lines.All[0]);
        busy.Flush();                                             // the timer, a minute later
        Assert.Equal(2, lines.All.Count);
        Assert.Contains(" 1868 requests refused", lines.All[1]);
        Assert.Contains("(1869 since start)", lines.All[1]);
        busy.Flush();                                             // nothing new: nothing logged
        Assert.Equal(2, lines.All.Count);
        clock.Now = clock.Now.AddMinutes(5);
        busy.Rejected();                                          // after a quiet spell, reported at once again
        Assert.Equal(3, lines.All.Count);
    }

    [Fact]
    public async Task Cached_public_warnings_still_expire_on_time_and_show_an_activation_at_once()
    {
        using var f = new ApiFactory();
        f.Seed();
        var now = DateTimeOffset.UtcNow;
        var soon = Guid.NewGuid();
        var draft = Guid.NewGuid();
        using (var scope = f.Services.CreateScope())
        {
            var db = scope.ServiceProvider.GetRequiredService<GroundDb>();
            db.Warnings.Add(new Warning
            {
                WarningId = soon, CellId = "load-a", Hazard = "flood", Status = WarningStatus.Active, Severity = "amber",
                IssuedAt = now, ExpiresAt = now.AddSeconds(2), UpdatedAt = now, ModelVersion = "m",
            });
            db.Warnings.Add(new Warning
            {
                WarningId = draft, CellId = "load-b", Hazard = "flood", Status = WarningStatus.Draft, Severity = "red",
                ExpiresAt = now.AddDays(1), UpdatedAt = now, ModelVersion = "m",
            });
            await db.SaveChangesAsync();
        }
        var anon = f.CreateClient();
        async Task<List<string>> Ids() => (await anon.GetFromJsonAsync<JsonElement>("/public/warnings?lang=en"))
            .GetProperty("warnings").EnumerateArray().Select(w => w.GetProperty("warningId").GetString()!).ToList();

        Assert.Contains(soon.ToString(), await Ids());
        await Task.Delay(2500);                                    // within the cache's 15 s, past the warning's end
        Assert.DoesNotContain(soon.ToString(), await Ids());

        var op = f.CreateClient(new WebApplicationFactoryClientOptions { HandleCookies = true });
        (await op.PostAsJsonAsync("/auth/login", new { username = "op", password = "pw-op" })).EnsureSuccessStatusCode();
        Assert.DoesNotContain(draft.ToString(), await Ids());
        (await op.PostAsJsonAsync($"/warnings/{draft}/activate", new { reason = "checked with the duty officer" })).EnsureSuccessStatusCode();
        Assert.Contains(draft.ToString(), await Ids());           // the activation clears the cache
    }

    [Fact]
    public async Task The_cell_list_keeps_its_shape_and_shows_imported_cells_at_once()
    {
        using var f = new ApiFactory();
        var anon = f.CreateClient();
        var before = await anon.GetFromJsonAsync<JsonElement>("/public/cells");
        using (var scope = f.Services.CreateScope())
        {
            var day = new OutlookService.FileDay(1, "2026-12-30", DateTimeOffset.UtcNow, DateTimeOffset.UtcNow.AddDays(1), 1, "final");
            await scope.ServiceProvider.GetRequiredService<OutlookService>().Import(new OutlookService.OutlookFile(
                "outlook", DateTimeOffset.UtcNow.AddMinutes(-2), new() { ["flood"] = "m" }, "wx-v2", [],
                [new("88589c98a1fffff", 6.51, 3.39)], [day], [new("88589c98a1fffff", "flood", 1, "watch", 0.2, "review")]));
        }
        var after = await anon.GetFromJsonAsync<JsonElement>("/public/cells");
        Assert.Equal(before.GetArrayLength() + 1, after.GetArrayLength());
        var cell = after.EnumerateArray().Single(x => x.GetProperty("cellId").GetString() == "88589c98a1fffff");
        Assert.Equal(6.51, cell.GetProperty("lat").GetDouble(), 5);
        Assert.Equal(3.39, cell.GetProperty("lon").GetDouble(), 5);
        Assert.True(cell.TryGetProperty("areaName", out _));
    }
}
