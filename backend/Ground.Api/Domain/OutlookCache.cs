using System.Collections.Concurrent;
using System.Text.Json;
using Ground.Api.Data;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Domain;

/// <summary>
/// QA D-09: the public outlook (about 285 KB of JSON) is built once per language and reused for a short time instead
/// of being rebuilt for every request; under load that rebuild was what pushed memory to about 685 MB on a 887 MB server.
/// An entry is dropped when a newer outlook issue appears, when an operator changes a warning or a reviewer changes
/// message wording in this process (<see cref="Invalidate"/>), or after <see cref="Ttl"/>.
/// <para>Load test 29 Dec 2026 (reports/load_10k): every request also asked the database for the latest issue id.
/// An import in this process is now seen at once (<see cref="OutlookService.Imports"/>); one by the nightly job, which
/// runs in another process, within <see cref="IssueCheck"/>. The same cache keeps the public cell list and warnings
/// (<see cref="Remember{T}"/>) and gives the advisor the built outlook instead of a rebuild for every question.</para>
/// </summary>
public sealed class OutlookCache(TimeProvider clock)
{
    public static readonly TimeSpan Ttl = TimeSpan.FromSeconds(60);
    /// <summary>How often to look for an outlook issue imported by another process (the nightly job).</summary>
    public static readonly TimeSpan IssueCheck = TimeSpan.FromSeconds(5);
    static readonly JsonSerializerOptions Web = new(JsonSerializerDefaults.Web);

    sealed record Entry(DateTimeOffset At, OutlookService.OutlookDto Dto, string Json);
    sealed record Seen(DateTimeOffset At, long Issue, long Imports, long Version);

    readonly ConcurrentDictionary<string, Entry> _entries = new();
    readonly ConcurrentDictionary<string, (DateTimeOffset At, object Value)> _small = new();
    readonly SemaphoreSlim _build = new(1, 1);
    long _version;
    volatile Seen? _seen;

    public void Invalidate()
    {
        Interlocked.Increment(ref _version);
        _seen = null;
        _entries.Clear();
        _small.Clear();
    }

    /// <summary>The outlook JSON served to the app.</summary>
    public async Task<string> Get(string? lang, GroundDb db, OutlookService outlook, CancellationToken ct) =>
        (await Latest(lang, db, outlook, ct)).Json;

    /// <summary>The same outlook as an object, for the advisor. Shared between requests: read it, never change it.</summary>
    public async Task<OutlookService.OutlookDto> GetDto(string? lang, GroundDb db, OutlookService outlook, CancellationToken ct) =>
        (await Latest(lang, db, outlook, ct)).Dto;

    /// <summary>A small public response kept for <paramref name="ttl"/>, dropped by <see cref="Invalidate"/> and by an
    /// import in this process; one by another process is seen after at most <paramref name="ttl"/>. Keys must
    /// come from a fixed set (never from raw request input), so the cache cannot grow without bound.</summary>
    public async Task<T> Remember<T>(string key, TimeSpan ttl, Func<Task<T>> build) where T : class
    {
        var k = $"{key}:{Interlocked.Read(ref _version)}:{OutlookService.Imports}";
        if (_small.TryGetValue(k, out var e) && clock.GetUtcNow() - e.At < ttl && e.Value is T hit)
            return hit;
        var value = await build();
        _small[k] = (clock.GetUtcNow(), value);
        return value;
    }

    async Task<long> LatestIssue(GroundDb db, CancellationToken ct)
    {
        var now = clock.GetUtcNow();
        var imports = OutlookService.Imports;
        var version = Interlocked.Read(ref _version);
        var s = _seen;
        if (s is not null && now - s.At < IssueCheck && s.Imports == imports && s.Version == version)
            return s.Issue;
        var issue = await db.OutlookIssues.MaxAsync(i => (long?)i.IssueId, ct) ?? 0;
        _seen = new Seen(now, issue, imports, version);
        return issue;
    }

    async Task<Entry> Latest(string? lang, GroundDb db, OutlookService outlook, CancellationToken ct)
    {
        var language = OutlookService.Notice.ContainsKey(lang ?? "") ? lang! : "en";
        var issue = await LatestIssue(db, ct);
        var key = $"{language}:{issue}:{Interlocked.Read(ref _version)}";
        if (_entries.TryGetValue(key, out var e) && clock.GetUtcNow() - e.At < Ttl)
            return e;
        await _build.WaitAsync(ct);                       // one build at a time: a burst waits for it, not 200 copies
        try
        {
            if (_entries.TryGetValue(key, out e) && clock.GetUtcNow() - e.At < Ttl)
                return e;
            var dto = await outlook.Latest(language, ct);
            var entry = new Entry(clock.GetUtcNow(), dto, JsonSerializer.Serialize(dto, Web));
            foreach (var k in _entries.Keys.Where(k => k != key && k.StartsWith(language + ":")))
                _entries.TryRemove(k, out _);
            _entries[key] = entry;
            return entry;
        }
        finally { _build.Release(); }
    }
}
