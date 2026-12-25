using System.Globalization;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.RegularExpressions;
using Ground.Api.Data;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Domain;

public record PushSubscribeRequest(string Token, string CellId, string? Language);
public record PushUnsubscribeRequest(string Token);
public record WebPushKeysDto(string P256dh, string Auth);
public record WebSubscribeRequest(string Endpoint, WebPushKeysDto Keys, string CellId, string? Language);

/// <summary>
/// Outlook alarms by push (D-034), through Expo's push service (FCM on Android, APNs on iOS). A subscription is an
/// anonymous Expo push token, the resident's area (one ~0.7 km² cell, chosen on the phone) and a language: no
/// coordinates, name or number. The rules match the app's local alarms (mobile/src/outlook.ts) and follow the
/// resident risk categories (D-043): the evening before a day at the alarm category (configs/risk_bands.json
/// alert_from, Moderate) or above; a later day rising to it; a day coming back down. Lower categories never alarm;
/// an operator-activated warning always does.
/// </summary>
public class PushService(GroundDb db, OutlookService outlook, IHttpClientFactory http, IConfiguration config, TimeProvider clock,
                         ILogger<PushService> log, WebPushKeys? vapid = null)
{
    public const string ExpoUrl = "https://exp.host/--/api/v2/push/send";
    static readonly Regex TokenFormat = new(@"^(ExponentPushToken|ExpoPushToken)\[[A-Za-z0-9_\-]{10,}\]$");
    /// <summary>The category an alarm is about: the level's risk, raised to High (Very high for Red) when an operator
    /// activated a warning. Replaces the Yellow-level rule and D-041's heat minimum (D-043).</summary>
    public static string AlarmCategory(OutlookService.LevelDto l) =>
        RiskBands.Current.ForAlarm(l.Hazard, l.Probability, l.Level, l.OperatorWarning);

    public static bool Alarming(OutlookService.LevelDto l) => RiskBands.Current.Alarms(AlarmCategory(l));

    public static string? Problem(PushSubscribeRequest r) =>
        r.Token is null || !TokenFormat.IsMatch(r.Token) ? "not an Expo push token"
        : string.IsNullOrWhiteSpace(r.CellId) ? "cellId is required"
        : null;

    public async Task<string?> Subscribe(PushSubscribeRequest r, CancellationToken ct = default)
    {
        if (Problem(r) is { } p) return p;
        if (!await db.Cells.AnyAsync(c => c.CellId == r.CellId, ct)) return "unknown area";
        var lang = r.Language is "pcm" or "yo" ? r.Language : "en";
        var now = clock.GetUtcNow();
        var s = await db.PushSubscriptions.FindAsync([r.Token], ct);
        if (s is null)
            db.PushSubscriptions.Add(new PushSubscription { Token = r.Token, CellId = r.CellId, Language = lang, CreatedAt = now, UpdatedAt = now });
        else
        {
            if (s.CellId != r.CellId) s.Told = "{}";          // a new area starts with nothing told
            s.CellId = r.CellId; s.Language = lang; s.UpdatedAt = now;
        }
        await db.SaveChangesAsync(ct);
        return null;
    }

    /// <summary>A browser subscription from the home-screen web app (D-035).</summary>
    public async Task<string?> SubscribeWeb(WebSubscribeRequest r, CancellationToken ct = default)
    {
        if (!WebPushCrypto.AllowedEndpoint(r.Endpoint ?? "")) return "not a known push service";
        try
        {
            if (B64.Decode(r.Keys?.P256dh ?? "").Length != 65 || B64.Decode(r.Keys?.Auth ?? "").Length != 16) return "bad keys";
        }
        catch (FormatException) { return "bad keys"; }
        if (!await db.Cells.AnyAsync(c => c.CellId == r.CellId, ct)) return "unknown area";
        var lang = r.Language is "pcm" or "yo" ? r.Language : "en";
        var now = clock.GetUtcNow();
        var s = await db.PushSubscriptions.FindAsync([r.Endpoint], ct);
        if (s is null)
            db.PushSubscriptions.Add(s = new PushSubscription { Token = r.Endpoint!, Kind = "web", CreatedAt = now, CellId = r.CellId });
        if (s.CellId != r.CellId) s.Told = "{}";
        s.CellId = r.CellId; s.Language = lang; s.UpdatedAt = now; s.P256dh = r.Keys!.P256dh; s.Auth = r.Keys.Auth;
        await db.SaveChangesAsync(ct);
        return null;
    }

    public async Task<bool> Unsubscribe(string token, CancellationToken ct = default)
    {
        var s = await db.PushSubscriptions.FindAsync([token], ct);
        if (s is null) return false;
        db.PushSubscriptions.Remove(s);
        await db.SaveChangesAsync(ct);
        return true;
    }

    /// <param name="Level">The alarm category (D-043; older subscriptions may hold an old level name, read as no alarm).</param>
    public record Alert(string Key, string Kind, string Hazard, string Date, string Level);

    /// <summary>Same rules as alertsFor in mobile/src/outlook.ts.</summary>
    public static List<Alert> AlertsFor(IEnumerable<OutlookService.LevelDto> levels, IReadOnlyDictionary<string, string> told)
    {
        var out_ = new List<Alert>();
        foreach (var l in levels.OrderBy(l => l.Date).ThenBy(l => l.Hazard))
        {
            var key = $"{l.Hazard}|{l.Date}";
            var finalKey = $"final|{key}";
            var before = told.GetValueOrDefault(finalKey) ?? told.GetValueOrDefault(key);
            var cat = AlarmCategory(l);
            int now = RiskBands.Rank(cat), was = RiskBands.Rank(before);
            var on = RiskBands.Current.Alarms(cat);
            var wasOn = before is not null && RiskBands.Current.Alarms(before);
            if (l.LeadDays <= 1 && l.Confidence == "final")
            {
                if (on && told.GetValueOrDefault(finalKey) != cat)
                    out_.Add(new Alert(finalKey, "tomorrow", l.Hazard, l.Date, cat));
                else if (!on && wasOn && before != cat)
                    out_.Add(new Alert(finalKey, "lowered", l.Hazard, l.Date, cat));
            }
            else if (on && now > was)
                out_.Add(new Alert(key, "raised", l.Hazard, l.Date, cat));
            else if (wasOn && !on && before != cat)
                out_.Add(new Alert(key, "lowered", l.Hazard, l.Date, cat));
        }
        return out_;
    }

    static readonly Dictionary<string, Dictionary<string, string>> Words = new()
    {
        ["en"] = new() { ["flood"] = "flood", ["heat"] = "heat",
            ["none"] = "none", ["low"] = "low", ["moderate"] = "moderate", ["high"] = "high", ["very_high"] = "very high",
            ["unavailable"] = "unknown",
            ["tomorrow"] = "{0} {1} risk for {2} on {3}", ["raised"] = "{1} risk raised to {0} for {2} on {3}",
            ["lowered"] = "{1} risk lowered to {0} for {2} on {3}",
            ["body"] = "Automatic forecast, not checked by an operator. Open GROUND for advice. Emergency: 112 or 767." },
        ["pcm"] = new() { ["flood"] = "flood", ["heat"] = "heat",
            ["none"] = "none", ["low"] = "small", ["moderate"] = "medium", ["high"] = "high", ["very_high"] = "very high",
            ["unavailable"] = "unknown",
            ["tomorrow"] = "{0} {1} risk for {2} on {3}", ["raised"] = "{1} risk don go up to {0} for {2} on {3}",
            ["lowered"] = "{1} risk don come down to {0} for {2} on {3}",
            ["body"] = "Na machine forecast, nobody check am. Open GROUND for advice. Emergency: 112 or 767." },
        ["yo"] = new() { ["flood"] = "ìkún omi", ["heat"] = "ooru",
            ["none"] = "kò sí", ["low"] = "kékeré", ["moderate"] = "àárín", ["high"] = "gíga", ["very_high"] = "gíga púpọ̀",
            ["unavailable"] = "àìmọ̀",
            ["tomorrow"] = "Ewu {1} {0} fún {2} ní {3}", ["raised"] = "Ewu {1} ti gòkè sí {0} fún {2} ní {3}",
            ["lowered"] = "Ewu {1} ti wálẹ̀ sí {0} fún {2} ní {3}",
            ["body"] = "Ẹ̀rọ ló sọ àsọtẹ́lẹ̀ yìí; ẹnikẹ́ni kò tíì yẹ̀ ẹ́ wò. Ẹ ṣí GROUND fún ìmọ̀ràn. Pàjáwìrì: 112 tàbí 767." },
    };

    public static (string Title, string Body) Text(string lang, Alert a, string area)
    {
        var w = Words.GetValueOrDefault(lang) ?? Words["en"];
        var level = w.GetValueOrDefault(a.Level) ?? CultureInfo.InvariantCulture.TextInfo.ToTitleCase(a.Level);
        var day = DateTime.ParseExact(a.Date, "yyyy-MM-dd", CultureInfo.InvariantCulture).ToString("ddd d MMM", CultureInfo.InvariantCulture);
        var title = string.Format(w[a.Kind], level, w[a.Hazard], area, day);
        return (char.ToUpperInvariant(title[0]) + title[1..], w["body"]);
    }

    /// <summary>One encrypted web push; returns the push service's HTTP status (0 on a network error).</summary>
    async Task<int> SendWeb(HttpClient client, PushSubscription s, string title, string body, Alert a, CancellationToken ct)
    {
        try
        {
            var payload = JsonSerializer.SerializeToUtf8Bytes(new { title, body, data = new { date = a.Date, hazard = a.Hazard } });
            var content = new ByteArrayContent(WebPushCrypto.Encrypt(payload, B64.Decode(s.P256dh!), B64.Decode(s.Auth!)));
            content.Headers.ContentType = new("application/octet-stream");
            content.Headers.ContentEncoding.Add("aes128gcm");
            using var req = new HttpRequestMessage(HttpMethod.Post, s.Token) { Content = content };
            req.Headers.TryAddWithoutValidation("TTL", (12 * 3600).ToString());
            req.Headers.TryAddWithoutValidation("Urgency", "high");
            req.Headers.TryAddWithoutValidation("Authorization",
                WebPushCrypto.Vapid(vapid!, s.Token, config["Push:VapidSubject"] ?? "mailto:ground@example.org", clock.GetUtcNow()));
            using var resp = await client.SendAsync(req, ct);
            return (int)resp.StatusCode;
        }
        catch (Exception e) when (!ct.IsCancellationRequested)
        {
            log.LogWarning(e, "web push failed");
            return 0;
        }
    }

    public record SendResult(int Subscriptions, int Sent, int Removed, List<string> Errors);

    /// <summary>Compare the latest outlook with what each subscription was last told and push the differences.</summary>
    public async Task<SendResult> SendDue(CancellationToken ct = default)
    {
        var subs = await db.PushSubscriptions.ToListAsync(ct);
        var errors = new List<string>();
        if (subs.Count == 0) return new(0, 0, 0, errors);
        var o = await outlook.Latest("en", ct);
        if (o.IssuedAt is null) return new(subs.Count, 0, 0, errors);
        var names = await db.Cells.ToDictionaryAsync(c => c.CellId, c => c.AreaName, ct);
        var byCell = o.Levels.GroupBy(l => l.CellId).ToDictionary(g => g.Key, g => g.ToList());
        var keep = o.Days.Select(d => d.Date).ToHashSet();

        var messages = new List<(PushSubscription Sub, Alert Alert, object Msg)>();
        var web = new List<(PushSubscription Sub, Alert Alert, string Title, string Body)>();
        foreach (var s in subs)
        {
            var told = JsonSerializer.Deserialize<Dictionary<string, string>>(s.Told) ?? new();
            var area = names.GetValueOrDefault(s.CellId) ?? $"area {s.CellId[^6..^3]}";
            foreach (var a in AlertsFor(byCell.GetValueOrDefault(s.CellId) ?? [], told).Take(4))
            {
                var (title, body) = Text(s.Language, a, area);
                if (s.Kind == "web") { web.Add((s, a, title, body)); continue; }
                messages.Add((s, a, new { to = s.Token, title, body, sound = "default", priority = "high", channelId = "outlook",
                                          ttl = 12 * 3600, data = new { date = a.Date, hazard = a.Hazard } }));
            }
        }

        var sent = 0;
        var dead = new HashSet<string>();
        var delivered = new HashSet<(string Token, string Key)>();
        var client = http.CreateClient("expo-push");
        if (web.Count > 0 && vapid is null)
        {
            errors.Add("web push keys missing: web subscriptions skipped");
            web.Clear();
        }
        foreach (var batch in messages.Chunk(100))
        {
            try
            {
                using var req = new HttpRequestMessage(HttpMethod.Post, config["Push:Url"] ?? ExpoUrl)
                    { Content = JsonContent.Create(batch.Select(b => b.Msg).ToArray()) };
                if (config["Push:AccessToken"] is { Length: > 0 } token)
                    req.Headers.Authorization = new("Bearer", token);
                using var resp = await client.SendAsync(req, ct);
                var body = await resp.Content.ReadFromJsonAsync<JsonElement>(ct);
                if (!resp.IsSuccessStatusCode || !body.TryGetProperty("data", out var data))
                {
                    errors.Add($"Expo push HTTP {(int)resp.StatusCode}: {body}");
                    continue;
                }
                var tickets = data.EnumerateArray().ToList();
                for (var i = 0; i < batch.Length && i < tickets.Count; i++)
                {
                    var t = tickets[i];
                    if (t.GetProperty("status").GetString() == "ok")
                    {
                        sent++;
                        delivered.Add((batch[i].Sub.Token, batch[i].Alert.Key));
                        continue;
                    }
                    var code = t.TryGetProperty("details", out var d) && d.TryGetProperty("error", out var e) ? e.GetString() : null;
                    if (code == "DeviceNotRegistered") dead.Add(batch[i].Sub.Token);
                    else errors.Add($"{code ?? "error"}: {(t.TryGetProperty("message", out var m) ? m.GetString() : "")}");
                }
            }
            catch (Exception e) when (!ct.IsCancellationRequested)
            {
                errors.Add($"Expo push failed: {e.Message}");      // nothing recorded as told: retried next run
            }
        }

        foreach (var (sub, a, title, body) in web)
        {
            if (dead.Contains(sub.Token)) continue;
            var status = await SendWeb(client, sub, title, body, a, ct);
            if (status is 200 or 201 or 202) { sent++; delivered.Add((sub.Token, a.Key)); }
            else if (status is 404 or 410) dead.Add(sub.Token);
            else errors.Add($"web push HTTP {status}");
        }

        var now = clock.GetUtcNow();
        foreach (var s in subs)
        {
            if (dead.Contains(s.Token)) { db.PushSubscriptions.Remove(s); continue; }
            var told = JsonSerializer.Deserialize<Dictionary<string, string>>(s.Told) ?? new();
            foreach (var a in messages.Where(m => m.Sub == s).Select(m => m.Alert).Concat(web.Where(w => w.Sub == s).Select(w => w.Alert))
                         .Where(a => delivered.Contains((s.Token, a.Key))))
                told[a.Key] = a.Level;
            foreach (var k in told.Keys.Where(k => !keep.Contains(k.Split('|')[^1])).ToList())
                told.Remove(k);                                       // forget days that are over
            s.Told = JsonSerializer.Serialize(told);
            if (messages.Any(m => m.Sub == s) || web.Any(w => w.Sub == s)) s.LastSentAt = now;
        }
        await db.SaveChangesAsync(ct);
        foreach (var e in errors.Take(5)) log.LogWarning("push: {Error}", e);
        return new(subs.Count, sent, dead.Count, errors);
    }
}

/// <summary>Pushes due alarms every Push:IntervalMinutes (default 30): after each evening outlook, and soon after an
/// operator activates a warning (which raises the outlook level).</summary>
public class PushJob(IServiceScopeFactory scopes, IConfiguration config, ILogger<PushJob> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        var every = TimeSpan.FromMinutes(config.GetValue("Push:IntervalMinutes", 30));
        while (!stop.IsCancellationRequested)
        {
            try
            {
                using var scope = scopes.CreateScope();
                var r = await scope.ServiceProvider.GetRequiredService<PushService>().SendDue(stop);
                if (r.Sent > 0 || r.Removed > 0)
                    log.LogInformation("push: {Sent} sent to {Subs} subscriptions, {Removed} removed", r.Sent, r.Subscriptions, r.Removed);
            }
            catch (Exception e) when (e is not OperationCanceledException)
            {
                log.LogError(e, "push run failed");
            }
            await Task.Delay(every, stop);
        }
    }
}

/// <summary>Per-client limit on subscription changes.</summary>
public class PushLimiter(TimeProvider clock, int perHour) : ReportLimiter(clock, perHour);
