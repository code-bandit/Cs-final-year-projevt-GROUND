using System.Text.Json;
using System.Text.Json.Serialization;
using Ground.Api.Data;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Domain;

/// <summary>
/// Two-week outlook (D-033): imports the evening job's file (`python -m ground.pipeline outlook`) and serves
/// the latest levels to the resident app. Every evening's issue is kept, so a level's changes can be shown
/// (previous level) and audited. An operator-activated warning overrides the automatic level when stronger.
/// </summary>
public class OutlookService(GroundDb db, TimeProvider clock)
{
    public static readonly string[] Levels = ["unknown", "none", "watch", "yellow", "amber", "red"];
    public static int Rank(string level) => Math.Max(0, Array.IndexOf(Levels, level));

    static long _imports;
    /// <summary>Counts outlook and prediction imports made by this process, so <see cref="OutlookCache"/> sees new
    /// issues and cells at once.</summary>
    public static long Imports => Interlocked.Read(ref _imports);
    public static void MarkImported() => Interlocked.Increment(ref _imports);

    public static readonly Dictionary<string, string> Notice = new()
    {
        ["en"] = "Automatic outlook from GROUND's research models, not checked by an operator. Days further ahead are less " +
                 "certain and can change. Not an official warning service: follow LASEMA, NEMA and NiMet.",
        ["pcm"] = "Na GROUND research model dey give this outlook by itself; nobody check am yet. The days wey far no too sure " +
                  "and fit change. E no be official warning: follow LASEMA, NEMA and NiMet.",
        ["yo"] = "Àwòṣe ìwádìí GROUND ló ṣe àsọtẹ́lẹ̀ yìí fúnra rẹ̀; ẹnikẹ́ni kò tíì yẹ̀ ẹ́ wò. Àwọn ọjọ́ tó jìnnà kò dájú tó, " +
                 "wọ́n sì lè yí padà. Kì í ṣe ìkìlọ̀ ìjọba: ẹ tẹ̀lé LASEMA, NEMA àti NiMet.",
    };

    /// <summary>Shown to residents when the evening job had to run with reduced inputs (QA D-01): the issue's notes
    /// say so, e.g. observed satellite rainfall was unavailable and recent rain came from the forecast.</summary>
    public static readonly Dictionary<string, string> ReducedData = new()
    {
        ["en"] = "This outlook was made without observed (satellite) rainfall for the past days: recent rain was estimated " +
                 "from the forecast, so the levels are less reliable than usual.",
        ["pcm"] = "Dem make this outlook without the rain wey satellite see for the past days: dem guess the rain wey don fall " +
                  "from the forecast, so the levels no too sure like before.",
        ["yo"] = "A ṣe àsọtẹ́lẹ̀ yìí láìsí òjò tí sátẹ́láìtì rí ní ọjọ́ díẹ̀ sẹ́yìn: a fojú díwọ̀n òjò tó ti rọ̀ láti inú " +
                 "àsọtẹ́lẹ̀ ojú ọjọ́, nítorí náà àwọn ìpele kò dájú tó bí ti tẹ́lẹ̀.",
    };

    public static string? DataNotice(string? notes, string lang) =>
        notes is not null && notes.Contains("antecedent rain from the forecast only", StringComparison.OrdinalIgnoreCase)
            ? ReducedData[ReducedData.ContainsKey(lang) ? lang : "en"] : null;

    public record FileCell([property: JsonPropertyName("cell_id")] string CellId, [property: JsonPropertyName("lat")] double Lat,
                           [property: JsonPropertyName("lon")] double Lon, [property: JsonPropertyName("area")] string? Area = null);
    public record FileDay([property: JsonPropertyName("day")] int Day, [property: JsonPropertyName("date")] string Date,
                          [property: JsonPropertyName("window_start")] DateTimeOffset WindowStart,
                          [property: JsonPropertyName("window_end")] DateTimeOffset WindowEnd,
                          [property: JsonPropertyName("lead_days")] int LeadDays,
                          [property: JsonPropertyName("confidence")] string Confidence);
    public record FileLevel([property: JsonPropertyName("cell_id")] string CellId, [property: JsonPropertyName("hazard")] string Hazard,
                            [property: JsonPropertyName("day")] int Day, [property: JsonPropertyName("level")] string Level,
                            [property: JsonPropertyName("probability")] double? Probability,
                            [property: JsonPropertyName("category")] string Category);
    public record OutlookFile([property: JsonPropertyName("kind")] string Kind,
                              [property: JsonPropertyName("issued_at")] DateTimeOffset IssuedAt,
                              [property: JsonPropertyName("model_versions")] Dictionary<string, string> ModelVersions,
                              [property: JsonPropertyName("feature_version")] string FeatureVersion,
                              [property: JsonPropertyName("notes")] List<string>? Notes,
                              [property: JsonPropertyName("cells")] List<FileCell> Cells,
                              [property: JsonPropertyName("days")] List<FileDay> Days,
                              [property: JsonPropertyName("levels")] List<FileLevel> Levels);

    public static OutlookFile Read(string path) =>
        JsonSerializer.Deserialize<OutlookFile>(File.ReadAllText(path)) ?? throw new InvalidDataException("empty outlook file");

    /// <summary>Loads one issue in one transaction; an issue already loaded is skipped (returns false).</summary>
    public async Task<bool> Import(OutlookFile f)
    {
        if (f.Kind != "outlook")
            throw new InvalidDataException($"not an outlook file (kind '{f.Kind}')");
        var issued = f.IssuedAt.ToUniversalTime();
        if (await db.OutlookIssues.AnyAsync(i => i.IssuedAt == issued))
            return false;
        var days = f.Days.ToDictionary(d => d.Day);
        foreach (var l in f.Levels)
        {
            if (l.Hazard is not ("flood" or "heat")) throw new InvalidDataException($"unknown hazard '{l.Hazard}'");
            if (!Levels.Contains(l.Level)) throw new InvalidDataException($"unknown level '{l.Level}'");
            if (!days.ContainsKey(l.Day)) throw new InvalidDataException($"level for day {l.Day}, which the file does not define");
            if (l.Probability is { } pr && !(pr >= 0 && pr <= 1))       // also refuses NaN (QA D-07)
                throw new InvalidDataException($"probability {pr} for {l.CellId} {l.Hazard} day {l.Day} is outside 0–1");
        }
        await using var tx = await db.Database.BeginTransactionAsync();
        var known = await db.Cells.ToDictionaryAsync(c => c.CellId);
        foreach (var c in f.Cells)
        {
            if (!known.TryGetValue(c.CellId, out var cell))
                db.Cells.Add(cell = new Cell { CellId = c.CellId, GridVersion = "" });
            cell.CentroidLat = c.Lat;
            cell.CentroidLon = c.Lon;
            if (!string.IsNullOrWhiteSpace(c.Area))
                cell.AreaName = c.Area;
        }
        var issue = new OutlookIssue
        {
            IssuedAt = issued, ModelVersions = JsonSerializer.Serialize(f.ModelVersions), FeatureVersion = f.FeatureVersion,
            Notes = string.Join("\n", f.Notes ?? []), ImportedAt = clock.GetUtcNow(),
        };
        db.OutlookIssues.Add(issue);
        await db.SaveChangesAsync();
        db.OutlookLevels.AddRange(f.Levels.Select(l =>
        {
            var d = days[l.Day];
            return new OutlookLevel
            {
                IssueId = issue.IssueId, CellId = l.CellId, Hazard = l.Hazard, Day = (short)l.Day, Date = d.Date,
                WindowStart = d.WindowStart.ToUniversalTime(), WindowEnd = d.WindowEnd.ToUniversalTime(),
                LeadDays = (short)d.LeadDays, Confidence = d.Confidence, Level = l.Level,
                Probability = l.Probability is null ? null : (float)l.Probability, Category = l.Category,
            };
        }));
        await db.SaveChangesAsync();
        await tx.CommitAsync();
        MarkImported();
        return true;
    }

    public record DayDto(string Date, DateTimeOffset WindowStart, DateTimeOffset WindowEnd, int LeadDays, string Confidence);
    public record CellDto(string CellId, string? Area, double? Lat, double? Lon);
    /// <param name="Risk">Resident-facing category from the probability (D-043, <see cref="RiskBands"/>).</param>
    /// <param name="PreviousRisk">The category the previous evening's issue gave the same window, if any.</param>
    public record LevelDto(string CellId, string Hazard, string Date, string Level, string? Previous, float? Probability,
                           string Confidence, int LeadDays, bool OperatorWarning, string Risk = RiskBands.Unavailable,
                           string? PreviousRisk = null);
    /// <param name="DataNotice">Set when the issue was made with reduced inputs (QA D-01); null otherwise.</param>
    /// <param name="Stale">True when the latest issue is older than <see cref="StaleAfter"/> (the evening run failed).</param>
    /// <param name="Risk">The bands, alarm category and category words used for this response (D-043).</param>
    public record OutlookDto(DateTimeOffset? IssuedAt, string Notice, string Language, List<DayDto> Days, List<CellDto> Cells,
                             List<LevelDto> Levels, string? DataNotice = null, bool Stale = false, RiskBands.Info? Risk = null);

    /// <summary>An outlook older than this is out of date (the job runs every evening).</summary>
    public static readonly TimeSpan StaleAfter = TimeSpan.FromHours(36);

    /// <summary>The latest issue's levels for windows not yet over, each with the level the previous issue gave the
    /// same window (null if it had none), raised to any active operator warning that overlaps the window.</summary>
    public async Task<OutlookDto> Latest(string? lang, CancellationToken ct = default)
    {
        var language = Notice.ContainsKey(lang ?? "") ? lang! : "en";
        var now = clock.GetUtcNow();
        var cells = (await db.Cells.ToListAsync(ct)).OrderBy(c => c.CellId)
            .Select(c => new CellDto(c.CellId, c.AreaName, c.CentroidLat, c.CentroidLon)).ToList();
        // Only the two newest issues, chosen in the database (issue times are stored as sortable numbers in SQLite);
        // loading every issue grew by one row each night (load test 29 Dec 2026).
        var issues = await db.OutlookIssues.OrderByDescending(i => i.IssuedAt).Take(2).ToListAsync(ct);
        if (issues.Count == 0)
            return new OutlookDto(null, Notice[language], language, [], cells, [], Risk: RiskBands.Current.Describe(language));

        var latest = (await db.OutlookLevels.Where(l => l.IssueId == issues[0].IssueId).ToListAsync(ct))
            .Where(l => l.WindowEnd > now).ToList();
        var previous = issues.Count > 1
            ? (await db.OutlookLevels.Where(l => l.IssueId == issues[1].IssueId).ToListAsync(ct))
                .ToDictionary(l => (l.CellId, l.Hazard, l.WindowStart), l => (l.Level, l.Probability))
            : new();
        var active = (await db.Warnings.Where(w => w.Status == WarningStatus.Active).ToListAsync(ct))
            .Where(w => w.ExpiresAt > now).ToList();

        var levels = latest.OrderBy(l => l.Day).ThenBy(l => l.CellId).ThenBy(l => l.Hazard).Select(l =>
        {
            var w = active.Where(a => a.CellId == l.CellId && a.Hazard == l.Hazard && a.ExpiresAt > l.WindowStart
                                      && (a.IssuedAt ?? now) < l.WindowEnd)
                .OrderByDescending(a => Rank(a.Severity)).FirstOrDefault();
            var level = w is not null && Rank(w.Severity) > Rank(l.Level) ? w.Severity : l.Level;
            var bands = RiskBands.Current;
            string? prevLevel = null, prevRisk = null;
            if (previous.TryGetValue((l.CellId, l.Hazard, l.WindowStart), out var prev))
                (prevLevel, prevRisk) = (prev.Level, bands.Classify(l.Hazard, prev.Probability, prev.Level));
            return new LevelDto(l.CellId, l.Hazard, l.Date, level, prevLevel, l.Probability, l.Confidence, l.LeadDays, w is not null,
                                bands.Classify(l.Hazard, l.Probability, l.Level), prevRisk);
        }).ToList();
        var days = latest.GroupBy(l => l.Day).OrderBy(g => g.Key)
            .Select(g => g.First()).Select(l => new DayDto(l.Date, l.WindowStart, l.WindowEnd, l.LeadDays, l.Confidence)).ToList();
        return new OutlookDto(issues[0].IssuedAt, Notice[language], language, days, cells, levels,
                              DataNotice(issues[0].Notes, language), now - issues[0].IssuedAt > StaleAfter,
                              RiskBands.Current.Describe(language));
    }
}
