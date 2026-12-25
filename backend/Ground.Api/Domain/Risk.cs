using System.Text.Json;
using System.Text.Json.Serialization;

namespace Ground.Api.Domain;

/// <summary>
/// Risk categories for residents (D-043): the calibrated probability of a level or warning, put into one of five
/// bands per hazard (configs/risk_bands.json). The API is the only place this is decided; the app, the chatbot and
/// the push alarms all use the category it sends. A missing, NaN or out-of-range probability, or an "unknown" level,
/// is "unavailable", never "none": no data is not the same as no risk.
/// </summary>
public sealed class RiskBands
{
    public const string None = "none", Low = "low", Moderate = "moderate", High = "high", VeryHigh = "very_high",
                        Unavailable = "unavailable";
    /// <summary>Ordered from least to most severe ("unavailable" ranks below everything).</summary>
    public static readonly string[] Order = [None, Low, Moderate, High, VeryHigh];
    public static int Rank(string? category) => Array.IndexOf(Order, category ?? "");   // -1 for unavailable/unknown

    public record Band([property: JsonPropertyName("low")] double Low, [property: JsonPropertyName("moderate")] double Moderate,
                       [property: JsonPropertyName("high")] double High, [property: JsonPropertyName("very_high")] double VeryHigh);

    public Dictionary<string, Band> Hazards { get; init; } = new()
    {
        ["flood"] = new(0.10, 0.25, 0.50, 0.80),
        ["heat"] = new(0.25, 0.50, 0.70, 0.90),
    };
    public string AlertFrom { get; init; } = Moderate;

    /// <summary>The bands in use. Set once at start-up from configs/risk_bands.json; the defaults equal that file.</summary>
    public static RiskBands Current { get; set; } = new();

    record FileShape([property: JsonPropertyName("hazards")] Dictionary<string, Band> Hazards,
                     [property: JsonPropertyName("alert_from")] string? AlertFrom);

    public static RiskBands Load(string path)
    {
        var f = JsonSerializer.Deserialize<FileShape>(File.ReadAllText(path)) ?? throw new InvalidDataException("empty risk bands file");
        foreach (var (h, b) in f.Hazards)
            if (!(0 < b.Low && b.Low < b.Moderate && b.Moderate < b.High && b.High < b.VeryHigh && b.VeryHigh <= 1))
                throw new InvalidDataException($"risk bands for {h} must rise strictly within (0, 1]");
        var alertFrom = f.AlertFrom ?? Moderate;
        if (Rank(alertFrom) < 0) throw new InvalidDataException($"alert_from must be one of {string.Join(", ", Order)}");
        return new RiskBands { Hazards = f.Hazards, AlertFrom = alertFrom };
    }

    public string Classify(string hazard, double? probability, string? level = null)
    {
        if (level == "unknown" || probability is not { } p || double.IsNaN(p) || p < 0 || p > 1
            || !Hazards.TryGetValue(hazard, out var b))
            return Unavailable;
        p = Math.Round(p, 6);              // stored as float: 0.9f is 0.89999998, which must still count as 0.9
        return p >= b.VeryHigh ? VeryHigh : p >= b.High ? High : p >= b.Moderate ? Moderate : p >= b.Low ? Low : None;
    }

    /// <summary>Category for an alarm decision: an operator-activated warning counts as at least High.</summary>
    public string ForAlarm(string hazard, double? probability, string? level, bool operatorWarning)
    {
        var c = Classify(hazard, probability, level);
        if (!operatorWarning) return c;
        var op = level == "red" ? VeryHigh : High;
        return Rank(c) >= Rank(op) ? c : op;
    }

    public bool Alarms(string category) => Rank(category) >= Rank(AlertFrom);

    /// <summary>Resident-facing words: the category name (card headline) and its status line.</summary>
    public static readonly Dictionary<string, Dictionary<string, (string Name, string Status)>> Words = new()
    {
        ["en"] = new()
        {
            [None] = ("No expected risk", "No alert"), [Low] = ("Low", "No alert"), [Moderate] = ("Moderate", "Monitor"),
            [High] = ("High", "Warning"), [VeryHigh] = ("Very high", "Severe warning"),
            [Unavailable] = ("Prediction unavailable", "No prediction"),
        },
        ["pcm"] = new()
        {
            [None] = ("No risk wey we expect", "No alert"), [Low] = ("Small", "No alert"), [Moderate] = ("Medium", "Dey watch am"),
            [High] = ("High", "Warning"), [VeryHigh] = ("Very high", "Serious warning"),
            [Unavailable] = ("No prediction", "No prediction"),
        },
        ["yo"] = new()
        {
            [None] = ("Kò sí ewu tí a retí", "Kò sí ìkìlọ̀"), [Low] = ("Kékeré", "Kò sí ìkìlọ̀"), [Moderate] = ("Àárín", "Ẹ máa ṣọ́ra"),
            [High] = ("Gíga", "Ìkìlọ̀"), [VeryHigh] = ("Gíga púpọ̀", "Ìkìlọ̀ líle"),
            [Unavailable] = ("Kò sí àsọtẹ́lẹ̀", "Kò sí àsọtẹ́lẹ̀"),
        },
    };

    public static string Name(string lang, string category) =>
        (Words.GetValueOrDefault(lang) ?? Words["en"]).GetValueOrDefault(category).Name ?? category;

    /// <summary>What the API sends with an outlook: thresholds, the alarm category and the words for this language.</summary>
    public record Info(Dictionary<string, Band> Thresholds, string AlertFrom, Dictionary<string, string> Names,
                       Dictionary<string, string> Statuses);

    public Info Describe(string lang)
    {
        var w = Words.GetValueOrDefault(lang) ?? Words["en"];
        return new Info(Hazards, AlertFrom, w.ToDictionary(kv => kv.Key, kv => kv.Value.Name), w.ToDictionary(kv => kv.Key, kv => kv.Value.Status));
    }
}
