using System.Collections.Concurrent;

namespace Ground.Api.Domain;

/// <summary>
/// Brute-force protection for dashboard sign-in (QA D-02). Failed sign-ins are counted per username and per client
/// address over a sliding window; once either reaches its limit, further attempts are refused with 429 until old
/// failures age out. A successful sign-in clears the username's count. Kept in memory: a restart clears it, which
/// is acceptable for one small server.
/// </summary>
public class LoginLimiter(TimeProvider clock, int perUser = 5, int perClient = 20, TimeSpan? window = null)
{
    readonly ConcurrentDictionary<string, Queue<DateTimeOffset>> _fails = new();
    public TimeSpan Window { get; } = window ?? TimeSpan.FromMinutes(15);

    static string U(string? user) => "u:" + (user ?? "").Trim().ToLowerInvariant();
    static string C(string client) => "c:" + client;

    int Count(string key)
    {
        if (!_fails.TryGetValue(key, out var q)) return 0;
        var cutoff = clock.GetUtcNow() - Window;
        lock (q)
        {
            while (q.Count > 0 && q.Peek() < cutoff) q.Dequeue();
            return q.Count;
        }
    }

    void Add(string key)
    {
        var q = _fails.GetOrAdd(key, _ => new Queue<DateTimeOffset>());
        lock (q) q.Enqueue(clock.GetUtcNow());
    }

    public bool Blocked(string? user, string client) => Count(U(user)) >= perUser || Count(C(client)) >= perClient;
    public void Failed(string? user, string client) { Add(U(user)); Add(C(client)); }
    public void Succeeded(string? user) => _fails.TryRemove(U(user), out _);
}
