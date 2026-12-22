using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging.Abstractions;

namespace Ground.Api.Tests;

/// <summary>Own factory: the push tests need an outlook and subscriptions no other test class sees.</summary>
public sealed class PushFactory : IDisposable
{
    public ApiFactory Api { get; } = new();
    public void Dispose() => Api.Dispose();
}

public class PushTests : IClassFixture<PushFactory>
{
    readonly ApiFactory _f;
    public PushTests(PushFactory f) => _f = f.Api;

    const string Cell = "88589c9805fffff";
    const string TokenA = "ExponentPushToken[aaaaaaaaaaaaaaaaaaaaaa]", TokenB = "ExponentPushToken[bbbbbbbbbbbbbbbbbbbbbb]";

    sealed class Expo : HttpMessageHandler
    {
        public List<JsonElement> Batches { get; } = [];
        public Func<JsonElement, object> Reply = msgs => new { data = msgs.EnumerateArray().Select(_ => new { status = "ok", id = Guid.NewGuid() }) };
        public HttpStatusCode Status = HttpStatusCode.OK;
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage r, CancellationToken ct)
        {
            var body = JsonDocument.Parse(await r.Content!.ReadAsStringAsync(ct)).RootElement.Clone();
            Batches.Add(body);
            return new HttpResponseMessage(Status) { Content = JsonContent.Create(Reply(body)) };
        }
    }

    sealed class Factory(HttpMessageHandler h) : IHttpClientFactory
    {
        public HttpClient CreateClient(string name) => new(h, disposeHandler: false);
    }

    PushService Push(IServiceScope scope, Expo expo) =>
        new(scope.ServiceProvider.GetRequiredService<GroundDb>(), scope.ServiceProvider.GetRequiredService<OutlookService>(),
            new Factory(expo), new ConfigurationBuilder().Build(), TimeProvider.System, NullLogger<PushService>.Instance);

    static OutlookService.OutlookFile Outlook(DateTimeOffset issued, string day1, string day3)
    {
        var start = new DateTimeOffset(issued.UtcDateTime.Date.AddDays(1).AddHours(12), TimeSpan.Zero);
        var days = Enumerable.Range(1, 3).Select(k => new OutlookService.FileDay(k, start.AddDays(k - 1).ToString("yyyy-MM-dd"),
            start.AddDays(k - 1), start.AddDays(k), k, k == 1 ? "final" : "medium")).ToList();
        return new("outlook", issued, new() { ["flood"] = "t" }, "wx-v2", [], [new(Cell, 6.5, 3.39)], days,
        [
            new(Cell, "flood", 1, day1, 0.6, "high"), new(Cell, "flood", 2, "watch", 0.03, "review"),
            new(Cell, "flood", 3, day3, 0.6, "high"),
        ]);
    }

    [Fact]
    public async Task Subscribing_checks_the_token_and_area_and_keeps_no_location()
    {
        using var scope = _f.Services.CreateScope();
        await scope.ServiceProvider.GetRequiredService<OutlookService>().Import(Outlook(DateTimeOffset.UtcNow.AddDays(-30), "none", "none"));
        var c = _f.CreateClient();
        var bad = await c.PostAsJsonAsync("/public/push/subscribe", new { token = "hello", cellId = Cell });
        Assert.Equal(HttpStatusCode.BadRequest, bad.StatusCode);
        var unknown = await c.PostAsJsonAsync("/public/push/subscribe", new { token = TokenB, cellId = "nope" });
        Assert.Equal(HttpStatusCode.BadRequest, unknown.StatusCode);
        (await c.PostAsJsonAsync("/public/push/subscribe", new { token = TokenB, cellId = Cell, language = "yo" })).EnsureSuccessStatusCode();
        var removed = await (await c.PostAsJsonAsync("/public/push/unsubscribe", new { token = TokenB })).Content.ReadFromJsonAsync<JsonElement>();
        Assert.True(removed.GetProperty("removed").GetBoolean());
        Assert.DoesNotContain(typeof(PushSubscription).GetProperties(), p => p.Name.Contains("Lat") || p.Name.Contains("Lon"));
    }

    [Fact]
    public async Task Alarms_are_pushed_once_and_dead_tokens_are_removed()
    {
        using var scope = _f.Services.CreateScope();
        var now = DateTimeOffset.UtcNow;
        await scope.ServiceProvider.GetRequiredService<OutlookService>().Import(Outlook(now.AddMinutes(-5), "amber", "red"));
        var expo = new Expo();
        var push = Push(scope, expo);
        Assert.Null(await push.Subscribe(new(TokenA, Cell, "pcm")));

        var r = await push.SendDue();
        Assert.Equal(2, r.Sent);                                     // tomorrow amber (final) + day 3 raised to red
        var titles = expo.Batches.Single().EnumerateArray().Select(m => m.GetProperty("title").GetString()).ToList();
        Assert.Contains(titles, t => t!.StartsWith("Amber flood level for"));
        Assert.Contains(titles, t => t!.Contains("don go up to Red"));
        Assert.All(expo.Batches.Single().EnumerateArray(), m => Assert.Equal(TokenA, m.GetProperty("to").GetString()));

        Assert.Equal(0, (await push.SendDue()).Sent);                 // nothing new: nothing sent

        var failing = new Expo { Status = HttpStatusCode.ServiceUnavailable, Reply = _ => new { errors = new[] { new { code = "X" } } } };
        Assert.Null(await push.Subscribe(new(TokenB, Cell, "en")));
        var f = await Push(scope, failing).SendDue();
        Assert.Equal(0, f.Sent);
        Assert.NotEmpty(f.Errors);                                    // nothing recorded as told: retried next run
        Assert.Equal(2, (await Push(scope, expo).SendDue()).Sent);

        var gone = new Expo { Reply = _ => new { data = new[] { new { status = "error", message = "gone", details = new { error = "DeviceNotRegistered" } } } } };
        await push.Subscribe(new(TokenB, "88589c9805fffff", "en"));
        var db = scope.ServiceProvider.GetRequiredService<GroundDb>();
        var sub = await db.PushSubscriptions.FindAsync(TokenB);
        sub!.Told = "{}";                                             // make one alarm due again for B only
        await db.SaveChangesAsync();
        var g = await Push(scope, gone).SendDue();
        Assert.Equal(1, g.Removed);
        Assert.Null(await db.PushSubscriptions.FindAsync(TokenB));
    }

    [Fact]
    public void Rules_match_the_app()
    {
        OutlookService.LevelDto L(string date, string level, int lead) =>
            new(Cell, "flood", date, level, null, 0.5f, lead == 1 ? "final" : "medium", lead, false);
        var told = new Dictionary<string, string> { ["flood|2026-12-24"] = "amber" };
        var a = PushService.AlertsFor([L("2026-12-24", "amber", 1)], told);
        Assert.Equal("tomorrow", a.Single().Kind);                    // the night-before alarm is never suppressed
        Assert.Empty(PushService.AlertsFor([L("2026-12-25", "watch", 3)], new Dictionary<string, string>()));
        Assert.Equal("lowered", PushService.AlertsFor([L("2026-12-24", "none", 3)], told).Single().Kind);
    }

    [Fact]
    public void Heat_alarms_need_probability()
    {
        OutlookService.LevelDto H(string level, float? p, bool op = false, int lead = 1) =>
            new(Cell, "heat", "2026-12-24", level, null, p, lead == 1 ? "final" : "medium", lead, op);
        var none = new Dictionary<string, string>();
        Assert.Empty(PushService.AlertsFor([H("yellow", 0.15f)], none));             // a common, low-chance heat Warning
        Assert.Equal("tomorrow", PushService.AlertsFor([H("yellow", 0.25f)], none).Single().Kind);
        Assert.Single(PushService.AlertsFor([H("yellow", 0.05f, op: true)], none));  // an operator's warning always alarms
        Assert.Single(PushService.AlertsFor([H("yellow", null)], none));             // no probability: err on the side of alarming
        var told = new Dictionary<string, string> { ["heat|2026-12-24"] = "yellow" };
        Assert.Empty(PushService.AlertsFor([H("yellow", 0.1f, lead: 3)], told));    // same level, lower chance: no repeat "lowered"
        Assert.Equal("lowered", PushService.AlertsFor([H("watch", 0.1f, lead: 3)], told).Single().Kind);
        Assert.Single(PushService.AlertsFor([new(Cell, "flood", "2026-12-24", "yellow", null, 0.05f, "final", 1, false)], none));
    }
}
