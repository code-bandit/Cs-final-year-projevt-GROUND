using System.Collections.Concurrent;

namespace Ground.Api.Domain;

/// QA D-03: a sign-in cookie is only honoured while its session id is in this store. Signing out removes it,
/// so a copied cookie stops working at once instead of living on until it expires (8 hours).
/// Kept in memory on purpose: no schema change on the live database, and a restart simply signs everyone out.
public sealed class SessionStore(TimeProvider clock)
{
    public const string Claim = "ground:sid";
    readonly ConcurrentDictionary<string, DateTimeOffset> _active = new();

    public string Start(TimeSpan lifetime)
    {
        var now = clock.GetUtcNow();
        foreach (var (k, exp) in _active)
            if (exp <= now) _active.TryRemove(k, out _);
        var sid = Guid.NewGuid().ToString("N");
        _active[sid] = now + lifetime;
        return sid;
    }

    public bool IsActive(string? sid) =>
        sid is not null && _active.TryGetValue(sid, out var exp) && exp > clock.GetUtcNow();

    public void End(string? sid)
    {
        if (sid is not null) _active.TryRemove(sid, out _);
    }

    public int Count => _active.Count;
}
