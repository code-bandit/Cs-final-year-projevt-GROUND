using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Ground.Api.Data;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Domain;

/// <summary>
/// Grounded outlook answers for the advisor (D-042). Questions about an area's flood or heat outlook ("will Akoka
/// flood this week?", "compare Yaba and Onike", "why is my area yellow?") are answered from the latest stored
/// 14-day outlook, never by a language model: every level, chance, confidence band, date and model version in the
/// answer is read from the database, the issue time is always given, an out-of-date outlook is flagged, and chance
/// (the model's probability) is kept separate from confidence (how settled the forecast is for that lead).
/// </summary>
public static class OutlookAdvisor
{
    /// <summary>An outlook older than this is reported as out of date (the job runs every evening).</summary>
    public static readonly TimeSpan Stale = TimeSpan.FromHours(36);

    static readonly string[] Directions = ["north east", "north west", "south east", "south west", "north", "south", "east", "west"];
    static readonly HashSet<string> FloodWords = ["flood", "flooding", "floods", "rain", "rainfall", "water", "omi", "ikun", "drain", "erosion"];
    static readonly HashSet<string> HeatWords = ["heat", "hot", "heatwave", "temperature", "ooru", "sun", "gbona", "warm"];
    static readonly HashSet<string> OutlookWords = ["risk", "outlook", "forecast", "tomorrow", "today", "tonight", "week", "weekend",
        "days", "likely", "chance", "probability", "percent", "confidence", "compare", "predict", "prediction", "expected", "ola",
        "ose", "next", "christmas", "level", "levels"];
    static readonly HashSet<string> FollowUp = ["and", "about", "then", "there", "monday", "tuesday", "wednesday", "thursday",
        "friday", "saturday", "sunday"];
    static readonly HashSet<string> WhyWords = ["why", "reason", "reasons", "because", "cause", "wetin", "kilode", "idi"];
    static readonly HashSet<string> ConceptWords = ["mean", "meaning", "means", "difference", "explain", "understand", "tumo"];
    /// <summary>Intents where safety advice must win even if an area is named (someone may be in danger now).</summary>
    static readonly HashSet<string> Urgent = ["flood_home", "heat_stroke", "electricity", "emergency_contacts"];

    static readonly HashSet<string> Advice = ["warning_meaning", "how_estimates", "what_ground", "privacy", "greeting",
        "before_rain", "heat_safe", "heat_at_risk", "heat_danger", "flood_moving", "heat_exhaustion", "after_flood", "report_flood"];

    public record Area(string Label, List<string> CellIds);

    public static string Norm(string s) => " " + IntentModel.Normalise(s) + " ";
    static HashSet<string> Tokens(string s) => IntentModel.Normalise(s).Split(' ', StringSplitOptions.RemoveEmptyEntries).ToHashSet();

    /// <summary>The place an area name belongs to: "North-East of Makoko (2)" → "Makoko", "Ebute-Metta West" → "Ebute-Metta".</summary>
    public static string BasePlace(string name)
    {
        var s = Regex.Replace(name, @"\(\d+\)", " ");
        s = Regex.Replace(s, @"\b(North|South)?-?(East|West)?\s+of\s+", " ", RegexOptions.IgnoreCase);
        s = Regex.Replace(s, @"\s+(North|South)(-(East|West))?$|\s+(East|West)$", "", RegexOptions.IgnoreCase);
        return Regex.Replace(s, @"\s+", " ").Trim();
    }

    /// <summary>Areas named in the text, in order: a whole place ("Akoka": all its cells) or one named cell ("Akoka South").</summary>
    public static List<Area> FindAreas(string text, IEnumerable<OutlookService.CellDto> cells)
    {
        var named = cells.Where(c => !string.IsNullOrWhiteSpace(c.Area)).ToList();
        var bases = named.GroupBy(c => BasePlace(c.Area!)).ToDictionary(g => g.Key, g => g.Select(c => c.CellId).ToList());
        var q = Norm(text);
        var found = new List<(int At, Area A)>();
        foreach (var c in named.OrderByDescending(c => c.Area!.Length))
        {
            var key = Norm(c.Area!);
            var at = q.IndexOf(key, StringComparison.Ordinal);
            if (at < 0 || bases.ContainsKey(c.Area!)) continue;            // a cell named exactly like its place means the place
            found.Add((at, new Area(c.Area!, [c.CellId])));
            q = q[..at] + new string(' ', key.Length) + q[(at + key.Length)..];
        }
        foreach (var (place, ids) in bases.OrderByDescending(b => b.Key.Length))
        {
            var key = Norm(place);
            var at = q.IndexOf(key, StringComparison.Ordinal);
            if (at < 0) continue;
            found.Add((at, new Area(place, ids)));
            q = q[..at] + new string(' ', key.Length) + q[(at + key.Length)..];
        }
        return found.OrderBy(f => f.At).Select(f => f.A).ToList();
    }

    public static List<string> Hazards(string text)
    {
        var t = Tokens(text);
        bool f = t.Overlaps(FloodWords), h = t.Overlaps(HeatWords);
        return f == h ? ["flood", "heat"] : f ? ["flood"] : ["heat"];
    }

    /// <summary>Answer from the stored outlook, or null when the question is not about the outlook.</summary>
    public static async Task<AdvisorAnswer?> TryAnswer(GroundDb db, TimeProvider clock, string question, string lang,
                                                      AdvisorRequest req, IntentMatch? match, CancellationToken ct)
    {
        if (match is { Confident: true } && Urgent.Contains(match.Intent))
            return null;
        var tokens = Tokens(question);
        var outlook = await new OutlookService(db, clock).Latest(lang, ct);
        var areas = FindAreas(question, outlook.Cells);
        var concept = tokens.Overlaps(["probability", "chance", "percent", "confidence", "sure"]) && tokens.Overlaps(ConceptWords);
        if (concept && areas.Count == 0)
            return Make(T[lang].Concept, lang, outlook, null, null);
        // Advice questions the intent model is sure about ("what does Amber mean?", "how do you estimate risk?") stay
        // with the reviewed answers unless an area is named.
        var advice = match is { Confident: true } && Advice.Contains(match.Intent);
        var asksOutlook = areas.Count > 0 || match is { Intent: "outlook", Confident: true }
                          || !advice && tokens.Overlaps(OutlookWords)
                          || !advice && tokens.Overlaps(WhyWords) && (req.CellId is not null || req.Area is not null)
                          // a short follow-up in a conversation about an area: "and the heat?", "what about Sunday?"
                          || !string.IsNullOrWhiteSpace(req.Area) && tokens.Count <= 6
                             && (tokens.Overlaps(FloodWords) || tokens.Overlaps(HeatWords) || tokens.Overlaps(FollowUp));
        if (!asksOutlook)
            return null;

        // Follow-up questions use the area of the conversation, then the resident's saved area.
        if (areas.Count == 0 && !string.IsNullOrWhiteSpace(req.Area))
            areas = FindAreas(req.Area, outlook.Cells);
        if (areas.Count == 0 && req.CellId is { } cid && outlook.Cells.FirstOrDefault(c => c.CellId == cid) is { } saved)
            areas = [new Area(saved.Area ?? "your area", [saved.CellId])];

        var t = T[lang];
        if (outlook.IssuedAt is null || outlook.Levels.Count == 0)
            return Make(t.NoOutlook, lang, outlook, null, null);
        if (areas.Count == 0)
        {
            var places = outlook.Cells.Where(c => c.Area is not null).Select(c => BasePlace(c.Area!)).Distinct().Take(8);
            return Make(t.WhichArea(string.Join(", ", places)), lang, outlook, null, null);
        }

        var hazards = Hazards(question);
        var now = clock.GetUtcNow();
        var issue = await db.OutlookIssues.OrderByDescending(i => i.IssuedAt).FirstOrDefaultAsync(ct);
        var versions = issue is null ? "" : string.Join(", ", JsonSerializer.Deserialize<Dictionary<string, string>>(issue.ModelVersions)!
            .Where(kv => hazards.Contains(kv.Key)).Select(kv => kv.Value));
        var sb = new StringBuilder();

        if (areas.Count > 1)
        {
            sb.AppendLine(t.Compare);
            foreach (var h in hazards)
                foreach (var a in areas)
                {
                    var days = Days(outlook, a, h);
                    var top = days.OrderByDescending(d => OutlookService.Rank(d.Level)).ThenByDescending(d => d.P ?? 0).First();
                    sb.AppendLine("• " + t.CompareLine(a.Label, t.Hazard[h], Level(lang, top.Level), Date(top.Date), Pct(top.P)));
                }
        }
        else
        {
            var a = areas[0];
            foreach (var h in hazards)
            {
                var days = Days(outlook, a, h);
                if (days.Count == 0) continue;
                sb.AppendLine(t.Heading(t.Hazard[h], a.Label) + (a.CellIds.Count > 1 ? " " + t.Parts(a.CellIds.Count) : ""));
                var first = days[0];
                sb.AppendLine("• " + t.First(Date(first.Date), Level(lang, first.Level), Pct(first.P), t.Conf(first.Confidence)));
                var top = days.OrderByDescending(d => OutlookService.Rank(d.Level)).ThenByDescending(d => d.P ?? 0).First();
                if (OutlookService.Rank(top.Level) <= OutlookService.Rank("none"))
                    sb.AppendLine("• " + t.AllClear(days.Count));
                else
                {
                    sb.AppendLine("• " + t.Highest(days.Count, Level(lang, top.Level), Date(top.Date), Pct(top.P), t.Conf(top.Confidence)));
                    var warn = days.Where(d => OutlookService.Rank(d.Level) >= OutlookService.Rank("yellow")).Take(6)
                        .Select(d => $"{Date(d.Date)} {Level(lang, d.Level)}").ToList();
                    if (warn.Count > 0) sb.AppendLine("• " + t.Raised + string.Join(", ", warn));
                }
                var watch = days.Count(d => d.Level == "watch");
                if (watch > 0) sb.AppendLine("• " + t.WatchDays(watch, days.Count));
                if (days.Any(d => d.Operator))
                    sb.AppendLine("• " + t.Operator);
            }
            if (tokens.Overlaps(WhyWords))
                sb.AppendLine(await Why(db, now, a, hazards, t, ct));
        }

        var issued = outlook.IssuedAt.Value;
        sb.AppendLine();
        sb.AppendLine(t.Basis(issued.ToOffset(TimeSpan.FromHours(1)).ToString("d MMM HH:mm", CultureInfo.InvariantCulture), versions));
        if (now - issued > Stale)
            sb.AppendLine(t.Old);
        if (outlook.DataNotice is { } reduced)
            sb.AppendLine(reduced);
        sb.Append(t.ChanceVsConfidence);
        var label = areas.Count == 1 ? areas[0].Label : null;
        var cell = areas.Count == 1 && areas[0].CellIds.Count == 1 ? areas[0].CellIds[0] : null;
        return Make(sb.ToString().Trim(), lang, outlook, label, cell);
    }

    record Day(string Date, string Level, float? P, string Confidence, bool Operator);

    /// <summary>Per date, the highest level over the area's cells (and its chance).</summary>
    static List<Day> Days(OutlookService.OutlookDto o, Area a, string hazard) =>
        o.Levels.Where(l => l.Hazard == hazard && a.CellIds.Contains(l.CellId)).GroupBy(l => l.Date).OrderBy(g => g.Key)
            .Select(g => g.OrderByDescending(l => OutlookService.Rank(l.Level)).ThenByDescending(l => l.Probability ?? 0).First())
            .Select(l => new Day(l.Date, l.Level, l.Probability, l.Confidence, l.OperatorWarning)).ToList();

    static async Task<string> Why(GroundDb db, DateTimeOffset now, Area a, List<string> hazards, Texts t, CancellationToken ct)
    {
        var since = now.AddDays(-3);
        var preds = (await db.Predictions.Where(p => a.CellIds.Contains(p.CellId) && hazards.Contains(p.Hazard)).ToListAsync(ct))
            .Where(p => p.WindowEnd > since).OrderByDescending(p => p.Probability ?? 0).ToList();
        foreach (var p in preds)
        {
            var texts = new List<string>();
            try
            {
                foreach (var d in JsonDocument.Parse(p.Drivers).RootElement.EnumerateArray())
                    if (d.ValueKind == JsonValueKind.Object && d.TryGetProperty("text", out var x) && x.GetString() is { Length: > 0 } s)
                        texts.Add(s);
                    else if (d.ValueKind == JsonValueKind.String && d.GetString() is { Length: > 0 } s2)
                        texts.Add(s2);
            }
            catch (JsonException) { }
            if (texts.Count > 0)
                return "• " + t.Reasons(Date(p.WindowStart.ToOffset(TimeSpan.FromHours(1)).ToString("yyyy-MM-dd")), string.Join("; ", texts.Take(3)));
        }
        return "• " + t.NoReasons;
    }

    static AdvisorAnswer Make(string text, string lang, OutlookService.OutlookDto o, string? area, string? cell)
    {
        var src = o.IssuedAt is { } i
            ? [new AdvisorSource($"GROUND outlook issued {i.ToOffset(TimeSpan.FromHours(1)):d MMM HH:mm}", "outlook")]
            : new List<AdvisorSource>();
        return new AdvisorAnswer(text + T[lang].Review, lang, src, false, OutlookService.Notice[lang], "outlook", "outlook_data", null, area, cell);
    }

    static string Date(string iso) =>
        DateTime.TryParse(iso, CultureInfo.InvariantCulture, DateTimeStyles.None, out var d)
            ? d.ToString("ddd d MMM", CultureInfo.GetCultureInfo("en-GB")) : iso;
    static string Pct(float? p) => p is null ? "–" : p < 0.01 ? "under 1%" : $"{Math.Round(p.Value * 100):0}%";
    static string Level(string lang, string level) => T[lang].Levels.GetValueOrDefault(level, level);

    record Texts(Dictionary<string, string> Hazard, Dictionary<string, string> Levels, Dictionary<string, string> Confs,
                 Func<string, string, string> Heading, Func<int, string> Parts, Func<string, string, string, string, string> First,
                 Func<int, string, string, string, string, string> Highest, Func<int, string> AllClear, string Raised, Func<int, int, string> WatchDays, string Operator,
                 string Compare, Func<string, string, string, string, string, string> CompareLine, Func<string, string, string> Basis,
                 string Old, string ChanceVsConfidence, string NoOutlook, Func<string, string> WhichArea, string Concept,
                 Func<string, string, string> Reasons, string NoReasons, string Review)
    {
        public string Conf(string c) => Confs.GetValueOrDefault(c, c);
    }

    static readonly Dictionary<string, string> LevelsEn = new()
        { ["unknown"] = "No data", ["none"] = "No alert", ["watch"] = "Watch", ["yellow"] = "Yellow", ["amber"] = "Amber", ["red"] = "Red" };

    static readonly Dictionary<string, Texts> T = new()
    {
        ["en"] = new(
            new() { ["flood"] = "Flood", ["heat"] = "Heat" }, LevelsEn,
            new() { ["final"] = "final", ["medium"] = "medium", ["low"] = "low", ["very_low"] = "very low" },
            (h, a) => $"{h} outlook for {a}:", n => $"(highest of its {n} map cells)",
            (d, l, p, c) => $"{d}: {l} (chance {p}, confidence {c}).",
            (n, l, d, p, c) => $"Highest in the next {n} days: {l} on {d} (chance {p}, confidence {c}).",
            n => $"No alert on any of the next {n} days.", "Warning days (Yellow or above): ",
            (w, n) => $"Watch (possible but uncertain) on {w} of the {n} days.",
            "This includes a warning approved by a GROUND operator.",
            "Highest level in the next 14 days:", (a, h, l, d, p) => $"{a}, {h.ToLowerInvariant()}: {l} on {d} (chance {p})",
            (when, v) => $"From GROUND's outlook issued {when} Lagos time" + (v == "" ? "." : $" (model {v})."),
            "This outlook is out of date: the evening update has not arrived. Treat it with caution.",
            "Chance is the model's estimated probability of impact that day. Confidence (final, medium, low, very low) is how settled the forecast is, and it drops for days further ahead. They are different things.",
            "No outlook has been published yet, so I can't give levels for any area.",
            p => $"Which area do you mean? Name it, for example: {p}. Or choose your area on the Outlook tab and ask again.",
            "Chance (probability) is GROUND's estimate of how likely flood or heat impact is in an area on a given day, for example 30%. It is not a promise: on many 30% days nothing happens. Confidence is separate: it says how settled the forecast is. Tomorrow's level is final; days 2–3 are medium, days 4–7 low and later days very low, because weather forecasts become less reliable further ahead. A high chance with low confidence can still change in the next evening's update.",
            (d, r) => $"Main reasons in the latest daily prediction ({d}): {r}.",
            "The 14-day outlook does not store reasons for each day. In general GROUND's flood level rises with forecast rain, recent rain, low-lying ground and paved surfaces, and its heat level with the forecast wet-bulb and maximum temperature.",
            ""),
        ["pcm"] = new(
            new() { ["flood"] = "Flood", ["heat"] = "Heat" }, LevelsEn,
            new() { ["final"] = "final", ["medium"] = "medium", ["low"] = "low", ["very_low"] = "very low" },
            (h, a) => $"{h} outlook for {a}:", n => $"(the highest for the {n} map cells)",
            (d, l, p, c) => $"{d}: {l} (chance {p}, confidence {c}).",
            (n, l, d, p, c) => $"The highest for the next {n} days: {l} on {d} (chance {p}, confidence {c}).",
            n => $"No alert for any of the next {n} days.", "Warning days (Yellow or pass am): ",
            (w, n) => $"Watch (e fit happen but e no sure) for {w} out of the {n} days.",
            "E get warning wey GROUND operator don approve.",
            "The highest level for the next 14 days:", (a, h, l, d, p) => $"{a}, {h.ToLowerInvariant()}: {l} on {d} (chance {p})",
            (when, v) => $"From GROUND outlook wey come out {when} Lagos time" + (v == "" ? "." : $" (model {v})."),
            "This outlook don old: the evening update never land. Use am with care.",
            "Chance na how likely the model think say wahala go happen that day. Confidence (final, medium, low, very low) na how sure the forecast be, and e dey drop for days wey far. Dem no be the same thing.",
            "No outlook don come out yet, so I no fit give level for any area.",
            p => $"Which area you mean? Call the name, like: {p}. Or choose your area for Outlook tab come ask again.",
            "Chance (probability) na GROUND estimate of how likely flood or heat wahala go happen for one area for one day, like 30%. E no be promise: plenty 30% days nothing go happen. Confidence different: e dey show how sure the forecast be. Tomorrow level na final; day 2–3 na medium, day 4–7 low, and the days wey far pass na very low, because weather forecast no too sure as the day dey far. High chance with low confidence fit still change for the next evening update.",
            (d, r) => $"The main reasons for the latest daily prediction ({d}): {r}.",
            "The 14-day outlook no dey keep reasons for each day. Normally GROUND flood level dey go up with rain wey dem forecast, rain wey don fall, low ground and cemented ground; heat level dey go up with the wet-bulb and the highest temperature wey dem forecast.",
            "\n\n(Na template write this Pidgin; person never check am yet.)"),
        ["yo"] = new(
            new() { ["flood"] = "Ìkún omi", ["heat"] = "Ooru" },
            new() { ["unknown"] = "Kò sí dátà", ["none"] = "Kò sí ìkìlọ̀", ["watch"] = "Watch", ["yellow"] = "Yellow", ["amber"] = "Amber", ["red"] = "Red" },
            new() { ["final"] = "final", ["medium"] = "medium", ["low"] = "low", ["very_low"] = "very low" },
            (h, a) => $"Àsọtẹ́lẹ̀ {h.ToLowerInvariant()} fún {a}:", n => $"(èyí tó ga jù nínú àwọn apá {n})",
            (d, l, p, c) => $"{d}: {l} (àǹfààní {p}, ìdánilójú {c}).",
            (n, l, d, p, c) => $"Èyí tó ga jù lọ ní ọjọ́ {n} tó ń bọ̀: {l} ní {d} (àǹfààní {p}, ìdánilójú {c}).",
            n => $"Kò sí ìkìlọ̀ ní ọjọ́ {n} tó ń bọ̀.", "Àwọn ọjọ́ ìkìlọ̀ (Yellow tàbí jù bẹ́ẹ̀ lọ): ",
            (w, n) => $"Watch (ó lè ṣẹlẹ̀ ṣùgbọ́n kò dájú) ní ọjọ́ {w} nínú ọjọ́ {n}.",
            "Ìkìlọ̀ kan wà tí òṣìṣẹ́ GROUND ti fọwọ́ sí.",
            "Ìpele tó ga jù lọ ní ọjọ́ 14 tó ń bọ̀:", (a, h, l, d, p) => $"{a}, {h.ToLowerInvariant()}: {l} ní {d} (àǹfààní {p})",
            (when, v) => $"Láti inú àsọtẹ́lẹ̀ GROUND ti {when} (àkókò Èkó)" + (v == "" ? "." : $" (àwòṣe {v})."),
            "Àsọtẹ́lẹ̀ yìí ti pẹ́: ìmúdójúìwọ̀n ìrọ̀lẹ́ kò dé. Ẹ ṣọ́ra.",
            "Àǹfààní ni bí àwòṣe ṣe rò pé ó ṣeé ṣe kí nǹkan ṣẹlẹ̀ lọ́jọ́ náà. Ìdánilójú (final, medium, low, very low) ni bí àsọtẹ́lẹ̀ ṣe dájú tó; ó ń dínkù fún àwọn ọjọ́ tó jìnnà. Wọn kì í ṣe ohun kan náà.",
            "Kò tíì sí àsọtẹ́lẹ̀ kankan, nítorí náà mi ò lè fún yín ní ìpele fún agbègbè kankan.",
            p => $"Agbègbè wo ni ẹ ń sọ? Ẹ dárúkọ rẹ̀, fún àpẹẹrẹ: {p}. Tàbí ẹ yan agbègbè yín ní apá Outlook kí ẹ tún béèrè.",
            "Àǹfààní (probability) ni ìṣirò GROUND nípa bí ó ṣe ṣeé ṣe kí ìkún omi tàbí ooru ṣàkóbá fún agbègbè kan lọ́jọ́ kan, bíi 30%. Kì í ṣe ìlérí: ní ọ̀pọ̀ ọjọ́ 30%, kò sí ohun tó ń ṣẹlẹ̀. Ìdánilójú yàtọ̀: ó ń sọ bí àsọtẹ́lẹ̀ ṣe dájú tó. Ìpele ọ̀la jẹ́ final; ọjọ́ 2–3 jẹ́ medium, ọjọ́ 4–7 low, àwọn ọjọ́ tó jìnnà jù very low, nítorí àsọtẹ́lẹ̀ ojú ọjọ́ kì í dájú tó bí ọjọ́ ṣe ń jìnnà.",
            (d, r) => $"Ìdí pàtàkì nínú àsọtẹ́lẹ̀ ojoojúmọ́ tó kẹ́yìn ({d}): {r}.",
            "Àsọtẹ́lẹ̀ ọjọ́ 14 kò tọ́jú ìdí fún ọjọ́ kọ̀ọ̀kan. Ní gbogbogbòò, ìpele ìkún omi ń ga pẹ̀lú òjò tí a sọtẹ́lẹ̀, òjò tó ti rọ̀, ilẹ̀ tó rẹlẹ̀ àti ilẹ̀ tí a ti fi sìmẹ́ǹtì bò; ìpele ooru ń ga pẹ̀lú wet-bulb àti ìwọ̀n ooru tó ga jù tí a sọtẹ́lẹ̀.",
            "\n\n(Ẹ̀rọ ló kọ ọ̀rọ̀ Yorùbá yìí láti inú àwòṣe; a kò tíì ṣàyẹ̀wò rẹ̀.)"),
    };
}
