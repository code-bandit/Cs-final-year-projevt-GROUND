using System.Collections.Concurrent;
using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;
using Ground.Api.Data;

namespace Ground.Api.Domain;

public record ReportRequest(double Lat, double Lon, DateTimeOffset? ObservedAt, short Severity, string? PlaceText,
                            string? Description, string? Hazard);

/// <summary>Checks, privacy masking and evidence export for resident reports (D-030).</summary>
public static class Reports
{
    // The pilot plus a margin; reports from elsewhere are refused, not stored.
    public const double MinLat = 6.46, MaxLat = 6.56, MinLon = 3.36, MaxLon = 3.42;
    static readonly Regex Phone = new(@"(\+?\d[\d\s\-]{6,}\d)", RegexOptions.Compiled);
    static readonly Regex Email = new(@"[\w.+-]+@[\w-]+\.[\w.]+", RegexOptions.Compiled);
    static readonly Regex Handle = new(@"(?<!\w)@\w{2,}", RegexOptions.Compiled);
    static readonly Regex Link = new(@"https?://\S+", RegexOptions.Compiled);

    public static string Mask(string? text)
    {
        var t = (text ?? "").Trim();
        if (t.Length > 500) t = t[..500];
        t = Email.Replace(t, "[email]");
        t = Link.Replace(t, "[link]");
        t = Handle.Replace(t, "[handle]");
        return Phone.Replace(t, "[phone]");
    }

    public static string? Problem(ReportRequest r, DateTimeOffset now)
    {
        if (r.Lat is < MinLat or > MaxLat || r.Lon is < MinLon or > MaxLon)
            return "the report must be inside the Yaba–Bariga pilot area";
        if (r.Severity is < 1 or > 3)
            return "severity must be 1 (nuisance), 2 (road impassable) or 3 (water in buildings)";
        if ((r.Hazard ?? "flood") != "flood")
            return "only flood reports are collected";
        var t = r.ObservedAt ?? now;
        if (t > now.AddMinutes(10) || t < now.AddDays(-7))
            return "the time seen must be within the last 7 days";
        return null;
    }

    public static CitizenReport From(ReportRequest r, DateTimeOffset now) => new()
    {
        ReportId = Guid.NewGuid(), Hazard = "flood",
        Lat = Math.Round(r.Lat, 3), Lon = Math.Round(r.Lon, 3),          // about 100 m
        PlaceText = Mask(r.PlaceText).Replace("\n", " "), Description = Mask(r.Description),
        ObservedAt = r.ObservedAt ?? now, ReceivedAt = now, Severity = r.Severity, Status = ReportStatus.New,
    };

    /// <summary>Accepted reports as rows of ml/data_templates/evidence_template.csv.</summary>
    public static string EvidenceCsv(IEnumerable<CitizenReport> rows)
    {
        var sb = new StringBuilder("source_type,source_name,source_group,url,published_at,event_start,event_end,time_precision," +
                                   "place_text,lat,lon,location_precision,severity,quality,notes\n");
        // QA D-13: a field that starts with = + - @ (or tab / CR) is prefixed with ' so a spreadsheet shows it as text
        // instead of running it as a formula.
        static string Q(string s) =>
            "\"" + (s.Length > 0 && "=+-@\t\r".Contains(s[0]) ? "'" + s : s).Replace("\"", "\"\"") + "\"";
        foreach (var r in rows)
            sb.AppendLine(string.Join(',', "other", "GROUND app", "resident_report", $"ground-report:{r.ReportId}",
                r.ReceivedAt.UtcDateTime.ToString("yyyy-MM-ddTHH:mm:ssZ"), r.ObservedAt.UtcDateTime.ToString("yyyy-MM-ddTHH:mm:ssZ"), "",
                "hour", Q(r.PlaceText), r.Lat.ToString(CultureInfo.InvariantCulture), r.Lon.ToString(CultureInfo.InvariantCulture),
                "street", r.Severity, "low", Q($"resident report reviewed by {r.ReviewedBy}: {r.ReviewNote}")));
        return sb.ToString();
    }
}

/// <summary>A small per-client limit on report submissions (in memory; one API instance).</summary>
public class ReportLimiter(TimeProvider clock, int perHour = 10)
{
    readonly ConcurrentDictionary<string, Queue<DateTimeOffset>> _seen = new();

    public bool Allow(string client)
    {
        var now = clock.GetUtcNow();
        var q = _seen.GetOrAdd(client, _ => new Queue<DateTimeOffset>());
        lock (q)
        {
            while (q.Count > 0 && q.Peek() < now.AddHours(-1)) q.Dequeue();
            if (q.Count >= perHour) return false;
            q.Enqueue(now);
            return true;
        }
    }
}
