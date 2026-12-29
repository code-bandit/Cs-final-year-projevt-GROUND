using System.Text.Json;
using System.Text.Json.Serialization;
using Ground.Api.Data;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Domain;

/// <summary>
/// Loads one prediction run written by the Python job (the contract between ml/ and the API):
///
///   { issue_time, window_start, window_end, model_version, feature_version, freshness,
///     cells: [{cell_id, area_name}], predictions: [{cell_id, score, probability, conformal_set,
///     empty_set, risk_category, drivers, data_freshness}], labels: [...] }
///
/// Everything goes in one transaction. A prediction that already exists for (cell, issue time,
/// model version) is skipped, so re-importing a run changes nothing (§11.1). High-risk predictions
/// become drafts through the WarningService; nothing is ever activated here.
/// </summary>
public class ImportService(GroundDb db, WarningService warnings, TimeProvider clock)
{
    public record RunFile(
        [property: JsonPropertyName("issue_time")] DateTimeOffset IssueTime,
        [property: JsonPropertyName("window_start")] DateTimeOffset WindowStart,
        [property: JsonPropertyName("window_end")] DateTimeOffset WindowEnd,
        [property: JsonPropertyName("model_version")] string ModelVersion,
        [property: JsonPropertyName("feature_version")] string FeatureVersion,
        [property: JsonPropertyName("freshness")] JsonElement Freshness,
        [property: JsonPropertyName("cells")] List<CellRow> Cells,
        [property: JsonPropertyName("predictions")] List<PredictionRow> Predictions,
        [property: JsonPropertyName("labels")] List<LabelRow>? Labels,
        [property: JsonPropertyName("hazard")] string? Hazard = null);   // absent in older files = flood

    public record CellRow([property: JsonPropertyName("cell_id")] string CellId,
                          [property: JsonPropertyName("grid_version")] string GridVersion,
                          [property: JsonPropertyName("area_name")] string? AreaName);

    public record PredictionRow(
        [property: JsonPropertyName("cell_id")] string CellId,
        [property: JsonPropertyName("score")] float Score,
        [property: JsonPropertyName("probability")] float? Probability,
        [property: JsonPropertyName("conformal_set")] short[]? ConformalSet,
        [property: JsonPropertyName("empty_set")] bool EmptySet,
        [property: JsonPropertyName("risk_category")] string RiskCategory,
        [property: JsonPropertyName("drivers")] JsonElement Drivers,
        [property: JsonPropertyName("data_freshness")] JsonElement DataFreshness);

    public record LabelRow(
        [property: JsonPropertyName("cell_id")] string CellId,
        [property: JsonPropertyName("window_start")] DateTimeOffset WindowStart,
        [property: JsonPropertyName("window_end")] DateTimeOffset WindowEnd,
        [property: JsonPropertyName("label")] short? Label,
        [property: JsonPropertyName("negative_basis")] string? NegativeBasis,
        [property: JsonPropertyName("method")] string Method,
        [property: JsonPropertyName("evidence_ids")] long[]? EvidenceIds,
        [property: JsonPropertyName("protocol_version")] string ProtocolVersion);

    static readonly string[] Categories = { "low", "review", "high", "insufficient_data" };
    static readonly string[] Hazards = { "flood", "heat" };

    public async Task<(int predictions, int skipped, int drafts)> Import(RunFile run, CancellationToken ct = default)
    {
        foreach (var p in run.Predictions)
        {
            if (!Categories.Contains(p.RiskCategory))
                throw new InvalidDataException($"unknown risk_category {p.RiskCategory} for {p.CellId}");
            if (p.Probability is { } pr && !(pr >= 0 && pr <= 1))       // also refuses NaN (QA D-07)
                throw new InvalidDataException($"probability {pr} for {p.CellId} is outside 0–1");
        }
        var hazard = run.Hazard ?? "flood";
        if (!Hazards.Contains(hazard))
            throw new InvalidDataException($"unknown hazard {hazard}");
        if (run.WindowEnd - run.WindowStart != TimeSpan.FromHours(24) || run.WindowStart != run.IssueTime)
            throw new InvalidDataException("the window must be [issue_time, issue_time + 24 h) (§2)");

        var now = clock.GetUtcNow();
        var newPredictions = new List<Prediction>();
        var skipped = 0;
        await using (var tx = await db.Database.BeginTransactionAsync(ct))
        {
            var known = await db.Cells.ToDictionaryAsync(c => c.CellId, ct);
            foreach (var c in run.Cells)
            {
                if (!known.TryGetValue(c.CellId, out var cell))
                    db.Cells.Add(new Cell { CellId = c.CellId, GridVersion = c.GridVersion, AreaName = c.AreaName });
                else if (!string.IsNullOrWhiteSpace(c.AreaName))
                    cell.AreaName = c.AreaName;               // names can be added after a cell first appears (D-037)
            }
            var r = new PredictionRun
            {
                IssueTime = run.IssueTime, Hazard = hazard, ModelVersion = run.ModelVersion, FeatureVersion = run.FeatureVersion,
                StartedAt = now, Status = "running", Freshness = run.Freshness.GetRawText(),
            };
            db.Runs.Add(r);
            var existing = await db.Predictions.Where(p => p.IssueTime == run.IssueTime && p.Hazard == hazard && p.ModelVersion == run.ModelVersion)
                .Select(p => p.CellId).ToListAsync(ct);
            foreach (var p in run.Predictions)
            {
                if (existing.Contains(p.CellId)) { skipped++; continue; }
                var e = new Prediction
                {
                    CellId = p.CellId, Hazard = hazard, IssueTime = run.IssueTime, WindowStart = run.WindowStart, WindowEnd = run.WindowEnd,
                    ModelVersion = run.ModelVersion, FeatureVersion = run.FeatureVersion, Score = p.Score,
                    Probability = p.Probability, ConformalSet = p.ConformalSet, EmptySet = p.EmptySet,
                    RiskCategory = p.RiskCategory, Drivers = p.Drivers.GetRawText(),
                    DataFreshness = p.DataFreshness.ValueKind == JsonValueKind.Undefined ? "{}" : p.DataFreshness.GetRawText(),
                    CreatedAt = now,
                };
                db.Predictions.Add(e);
                newPredictions.Add(e);
            }
            foreach (var l in run.Labels ?? new())
            {
                var dup = await db.Labels.AnyAsync(x => x.CellId == l.CellId && x.WindowStart == l.WindowStart &&
                                                        x.Hazard == hazard && x.Method == l.Method &&
                                                        x.ProtocolVersion == l.ProtocolVersion, ct);
                if (!dup)
                    db.Labels.Add(new Label
                    {
                        CellId = l.CellId, WindowStart = l.WindowStart, WindowEnd = l.WindowEnd, Hazard = hazard, Value = l.Label,
                        NegativeBasis = l.NegativeBasis, Method = l.Method, EvidenceIds = l.EvidenceIds ?? Array.Empty<long>(),
                        ProtocolVersion = l.ProtocolVersion,
                    });
            }
            r.Rows = newPredictions.Count;
            r.Status = "succeeded";
            r.FinishedAt = clock.GetUtcNow();
            await db.SaveChangesAsync(ct);
            await tx.CommitAsync(ct);
            OutlookService.MarkImported();                 // new cells: the public cell list is rebuilt (OutlookCache)
        }
        var drafts = 0;
        foreach (var p in newPredictions)
            if (await warnings.DraftFromPrediction(p, ct) is not null)
                drafts++;
        return (newPredictions.Count, skipped, drafts);
    }

    public static RunFile Read(string path) =>
        JsonSerializer.Deserialize<RunFile>(File.ReadAllText(path))
        ?? throw new InvalidDataException($"empty run file {path}");
}
