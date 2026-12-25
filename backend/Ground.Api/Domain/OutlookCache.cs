using System.Collections.Concurrent;
using System.Text.Json;
using Ground.Api.Data;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Domain;

/// <summary>
/// QA D-09: the public outlook (about 285 KB of JSON) is built once per language and reused for a short time instead
/// of being rebuilt for every request; under load that rebuild was what pushed memory to about 685 MB on a 887 MB server.
/// An entry is dropped when a newer outlook issue appears (the nightly import runs in another process, so the latest
/// issue id is part of the key), when an operator changes a warning in this process, or after <see cref="Ttl"/>.
/// </summary>
public sealed class OutlookCache(TimeProvider clock)
{
    public static readonly TimeSpan Ttl = TimeSpan.FromSeconds(60);
    static readonly JsonSerializerOptions Web = new(JsonSerializerDefaults.Web);
    readonly ConcurrentDictionary<string, (DateTimeOffset At, string Json)> _entries = new();
    readonly SemaphoreSlim _build = new(1, 1);
    long _version;

    public void Invalidate() { Interlocked.Increment(ref _version); _entries.Clear(); }

    public async Task<string> Get(string? lang, GroundDb db, OutlookService outlook, CancellationToken ct)
    {
        var language = OutlookService.Notice.ContainsKey(lang ?? "") ? lang! : "en";
        var issue = await db.OutlookIssues.MaxAsync(i => (long?)i.IssueId, ct) ?? 0;
        var key = $"{language}:{issue}:{Interlocked.Read(ref _version)}";
        var now = clock.GetUtcNow();
        if (_entries.TryGetValue(key, out var e) && now - e.At < Ttl)
            return e.Json;
        await _build.WaitAsync(ct);                       // one build at a time: a burst waits for it, not 200 copies
        try
        {
            if (_entries.TryGetValue(key, out e) && clock.GetUtcNow() - e.At < Ttl)
                return e.Json;
            var json = JsonSerializer.Serialize(await outlook.Latest(language, ct), Web);
            foreach (var k in _entries.Keys.Where(k => k != key && k.StartsWith(language + ":")))
                _entries.TryRemove(k, out _);
            _entries[key] = (clock.GetUtcNow(), json);
            return json;
        }
        finally { _build.Release(); }
    }
}
