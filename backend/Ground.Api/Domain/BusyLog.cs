namespace Ground.Api.Domain;

/// <summary>Counts requests turned away by the public request limit (503) and logs the count: the first refusal after a
/// quiet minute at once, then the refusals since then once a minute, so overload is visible to the operator without
/// one log line per refused request (load test 29 Dec 2026).</summary>
public sealed class BusyLog : IDisposable
{
    static readonly long Every = TimeSpan.FromMinutes(1).Ticks;
    readonly TimeProvider _clock;
    readonly ILogger<BusyLog> _log;
    readonly ITimer _timer;
    long _pending, _total, _lastTicks;

    public BusyLog(TimeProvider clock, ILogger<BusyLog> log)
    {
        _clock = clock;
        _log = log;
        _timer = clock.CreateTimer(_ => Flush(), null, TimeSpan.FromMinutes(1), TimeSpan.FromMinutes(1));
    }

    public long Total => Interlocked.Read(ref _total);

    public void Rejected()
    {
        Interlocked.Increment(ref _total);
        Interlocked.Increment(ref _pending);
        var now = _clock.GetUtcNow().UtcTicks;
        var last = Interlocked.Read(ref _lastTicks);
        if (last != 0 && now - last < Every)
            return;                                       // the timer reports these
        if (Interlocked.CompareExchange(ref _lastTicks, now, last) == last)
            Report();
    }

    /// <summary>Logs the refusals not yet reported, if any (called by the timer every minute).</summary>
    public void Flush()
    {
        if (Interlocked.Read(ref _pending) == 0)
            return;
        Interlocked.Exchange(ref _lastTicks, _clock.GetUtcNow().UtcTicks);
        Report();
    }

    void Report()
    {
        var count = Interlocked.Exchange(ref _pending, 0);
        if (count > 0)
            _log.LogWarning("public request limit: {Count} requests refused with 503 since the last report ({Total} since start)",
                count, Total);
    }

    public void Dispose() => _timer.Dispose();
}
