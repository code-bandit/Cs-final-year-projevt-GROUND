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
        "ose", "lose", "ewu", "next", "christmas", "level", "levels"];
    static readonly HashSet<string> FollowUp = ["and", "about", "then", "there", "monday", "tuesday", "wednesday", "thursday",
        "friday", "saturday", "sunday"];
    static readonly HashSet<string> WhyWords = ["why", "reason", "reasons", "because", "cause", "caused", "causes", "causing",
        "factor", "factors", "contributed", "contributing", "drivers", "driving", "wetin", "kilode", "idi"];
    static readonly HashSet<string> IssueWords = ["generated", "issued", "updated", "made", "published", "produced", "created",
        "released", "run", "computed", "calculated"];
    static readonly HashSet<string> ChanceWords = ["probability", "chance", "percent", "confidence", "sure", "band", "certainty",
        "anfaani", "idaniloju"];
    /// <summary>Words that mean someone may be in danger now: safety advice wins even over an outlook question.</summary>
    static readonly HashSet<string> EmergencyWords = ["trapped", "help", "emergency", "drowning", "drown", "inside", "entering",
        "entered", "enter", "collapsed", "faint", "fainted", "unconscious", "dizzy", "shock", "electrocuted", "wire", "wires",
        "cable", "cables", "sparking", "ambulance", "rescue", "urgent", "dying"];
    // QA D-06: things the advisor cannot know. It says so instead of answering with the outlook.
    static readonly HashSet<string> SocialWords = ["post", "posts", "posted", "posting", "tweet", "tweets", "tweeted", "twitter",
        "threads", "instagram", "facebook", "whatsapp", "tiktok", "social", "trending"];
    static readonly HashSet<string> CasualtyWords = ["died", "dead", "deaths", "death", "casualties", "casualty", "killed",
        "injured", "displaced", "victims", "affected", "homeless"];
    static readonly HashSet<string> RoadWords = ["road", "roads", "street", "streets", "bridge", "bridges", "junction", "expressway"];
    static readonly HashSet<string> NowWords = ["which", "currently", "now", "list", "right", "live", "presently", "at", "moment"];
    /// <summary>QA D-05: known places outside the Yaba–Bariga pilot, so the advisor says "not covered" instead of guessing.</summary>
    static readonly string[] OutsidePilot = ["Victoria Island", "Lagos Island", "Port Harcourt", "Ikeja", "Lekki", "Ikoyi",
        "Surulere", "Ikorodu", "Ajah", "Apapa", "Oshodi", "Agege", "Festac", "Mushin", "Gbagada", "Maryland", "Ketu", "Isolo",
        "Ojo", "Alimosho", "Epe", "Badagry", "Ojota", "Ogba", "Magodo", "Ikotun", "Egbeda", "Ogudu", "Anthony", "Palmgrove",
        "Abuja", "Ibadan", "Kano", "Abeokuta", "Ota"];
    /// <summary>QA D-04: phrases asking what to do. They go to the reviewed safety answers, not the outlook.</summary>
    static readonly string[] AdviceCues = [" precaution", " prepare ", " prepared ", " preparation", " what should i do ",
        " what can i do ", " what do i do ", " what should we do ", " how can i stay safe ", " how do i stay safe ",
        " stay safe ", " keep safe ", " protect myself ", " protect my ", " safety tips ", " wetin i go do ", " wetin i fit do ",
        " wetin make i do ", " wetin we go do ", " ki ni mo le se ", " kini mo le se ", " ki ni ki n se ", " kini ki n se "];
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

    /// <summary>
    /// QA D-04: "what precautions should I take?", "what should I do when my area has a high flood risk?" get the reviewed
    /// safety answer (flood: before_rain, heat: heat_safe), unless the intent model is already sure of a safety intent.
    /// Null when the question is not asking what to do.
    /// </summary>
    public static string? AdviceIntent(string question, IntentMatch? match)
    {
        var q = Norm(question);
        if (!AdviceCues.Any(c => q.Contains(c, StringComparison.Ordinal)))
            return null;
        if (match is { Confident: true } && (Urgent.Contains(match.Intent)
            || match.Intent is "flood_moving" or "heat_exhaustion" or "after_flood" or "heat_at_risk" or "heat_danger"
                or "before_rain" or "heat_safe" or "report_flood"))
            return match.Intent;
        return Hazards(question) is ["heat"] ? "heat_safe" : "before_rain";
    }

    /// <summary>A known Lagos (or Nigerian) place outside the pilot named in the text, if any.</summary>
    public static string? OutsidePlace(string text)
    {
        var q = Norm(text);
        return OutsidePilot.FirstOrDefault(p => q.Contains(Norm(p), StringComparison.Ordinal));
    }

    static readonly string[] Months = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];

    /// <summary>A calendar date named in the question ("15 March 2027", "March 15", "2026-12-29"), or null.</summary>
    public static DateOnly? AskedDate(string question, DateOnly reference)
    {
        var q = IntentModel.Normalise(question);
        int? y = null, m = null, d = null;
        var mo = @"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*";
        if (Regex.Match(q, @"\b(\d{4}) (\d{1,2}) (\d{1,2})\b") is { Success: true } iso)
            (y, m, d) = (int.Parse(iso.Groups[1].Value), int.Parse(iso.Groups[2].Value), int.Parse(iso.Groups[3].Value));
        else if (Regex.Match(q, @"\b(\d{1,2})(?:st|nd|rd|th)? (?:of )?" + mo + @"(?: (\d{4}))?\b") is { Success: true } a)
            (d, m, y) = (int.Parse(a.Groups[1].Value), Array.IndexOf(Months, a.Groups[2].Value) + 1,
                         a.Groups[3].Success ? int.Parse(a.Groups[3].Value) : null);
        else if (Regex.Match(q, @"\b" + mo + @" (\d{1,2})(?:st|nd|rd|th)?(?: (\d{4}))?\b") is { Success: true } b)
            (m, d, y) = (Array.IndexOf(Months, b.Groups[1].Value) + 1, int.Parse(b.Groups[2].Value),
                         b.Groups[3].Success ? int.Parse(b.Groups[3].Value) : null);
        if (m is null || d is null || m < 1 || m > 12 || d < 1 || d > DateTime.DaysInMonth(y ?? reference.Year, m.Value))
            return null;
        var date = new DateOnly(y ?? reference.Year, m.Value, d.Value);
        if (y is null && date < reference.AddDays(-60))
            date = date.AddYears(1);                           // "5 January" asked in late December means next year
        return date;
    }

    public static List<string> Hazards(string text)
    {
        var t = Tokens(text);
        bool f = t.Overlaps(FloodWords), h = t.Overlaps(HeatWords);
        return f == h ? ["flood", "heat"] : f ? ["flood"] : ["heat"];
    }

    /// <summary>Answer from the stored outlook, or null when the question is not about the outlook.</summary>
    /// <param name="cache">The API's outlook cache: questions read the outlook the app shows instead of rebuilding it
    /// for every question (load test 29 Dec 2026). Null builds it fresh (tests with their own clock).</param>
    public static async Task<AdvisorAnswer?> TryAnswer(GroundDb db, TimeProvider clock, string question, string lang,
                                                      AdvisorRequest req, IntentMatch? match, CancellationToken ct,
                                                      OutlookCache? cache = null)
    {
        var tokens = Tokens(question);
        // Safety first when someone may be in danger; a plain outlook question with a confused intent guess
        // ("flood risk in Ikeja" read as electricity) still gets the outlook path (QA D-05).
        if (match is { Confident: true } && Urgent.Contains(match.Intent)
            && (tokens.Overlaps(EmergencyWords) || !tokens.Overlaps(OutlookWords) && !tokens.Overlaps(FloodWords) && !tokens.Overlaps(HeatWords)))
            return null;
        var outlook = cache is null ? await new OutlookService(db, clock).Latest(lang, ct)
                                    : await cache.GetDto(lang, db, new OutlookService(db, clock), ct);
        var areas = FindAreas(question, outlook.Cells);
        var x = X[lang];

        // QA D-06: questions it cannot answer from the outlook. Say so plainly.
        if (tokens.Overlaps(SocialWords))
            return Make(x.NoSocial, lang, outlook, null, null, "no_social_data");
        if (tokens.Overlaps(CasualtyWords) || Norm(question).Contains(" how many people ") || Norm(question).Contains(" number of people "))
            return Make(x.NoCasualties, lang, outlook, null, null, "no_casualty_data");
        if (tokens.Overlaps(RoadWords) && tokens.Overlaps(NowWords))
            return Make(x.NoRoads(areas.Count > 0 ? areas[0].Label : null), lang, outlook, null, null, "no_road_data");
        // QA D-05: a place outside the pilot.
        if (areas.Count == 0 && OutsidePlace(question) is { } outside)
        {
            var places = outlook.Cells.Where(c => c.Area is not null).Select(c => BasePlace(c.Area!)).Distinct().Take(10);
            return Make(x.Outside(outside, string.Join(", ", places)), lang, outlook, null, null, "outside_pilot");
        }
        // QA D-04: "when was this prediction generated?"
        if (tokens.Contains("when") && tokens.Overlaps(IssueWords) || Norm(question).Contains(" what time ") && tokens.Overlaps(IssueWords))
        {
            if (outlook.IssuedAt is not { } at)
                return Make(T[lang].NoOutlook, lang, outlook, null, null);
            var iss = await db.OutlookIssues.OrderByDescending(i => i.IssuedAt).FirstOrDefaultAsync(ct);
            var v = iss is null ? "" : string.Join(", ", JsonSerializer.Deserialize<Dictionary<string, string>>(iss.ModelVersions)!.Values.Distinct());
            var txt = x.IssueTime(at.ToOffset(TimeSpan.FromHours(1)).ToString("d MMM yyyy HH:mm", CultureInfo.InvariantCulture), v);
            if (clock.GetUtcNow() - at > Stale) txt += "\n" + T[lang].Old;
            if (outlook.DataNotice is { } dn) txt += "\n" + dn;
            return Make(txt, lang, outlook, null, null, "issue_time");
        }
        var concept = tokens.Overlaps(ChanceWords) && (tokens.Overlaps(ConceptWords)
                      || tokens.Contains("what") && tokens.Count <= 7 && !tokens.Overlaps(FloodWords) && !tokens.Overlaps(HeatWords));
        if (concept && areas.Count == 0)
            return Make(T[lang].Concept, lang, outlook, null, null, "concept");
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
        // QA D-06: a named date outside the outlook gets "the outlook only covers …", never another day's numbers.
        var dates = outlook.Levels.Select(l => l.Date).Distinct().Order().ToList();
        DateOnly? asked = DateOnly.TryParse(dates[0], CultureInfo.InvariantCulture, out var d0) ? AskedDate(question, d0) : null;
        if (asked is { } ad && !dates.Contains(ad.ToString("yyyy-MM-dd")))
            return Make(x.OutOfRange(ad.ToString("ddd d MMM yyyy", CultureInfo.GetCultureInfo("en-GB")), Date(dates[0]), Date(dates[^1])),
                        lang, outlook, areas.Count == 1 ? areas[0].Label : null, null, "out_of_range");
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
                    var top = days.OrderByDescending(d => RiskBands.Rank(d.Risk)).ThenByDescending(d => d.P ?? 0).First();
                    sb.AppendLine("• " + t.CompareLine(a.Label, t.Hazard[h], Risk(lang, top.Risk), Date(top.Date), Pct(top.P)));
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
                if (asked is { } one)
                {
                    var day = days.FirstOrDefault(d => d.Date == one.ToString("yyyy-MM-dd"));
                    if (day is not null)
                        sb.AppendLine("• " + t.First(Date(day.Date), Risk(lang, day.Risk), Pct(day.P), t.Conf(day.Confidence)));
                    if (day is { Operator: true }) sb.AppendLine("• " + t.Operator);
                    continue;
                }
                var first = days[0];
                sb.AppendLine("• " + t.First(Date(first.Date), Risk(lang, first.Risk), Pct(first.P), t.Conf(first.Confidence)));
                var top = days.OrderByDescending(d => RiskBands.Rank(d.Risk)).ThenByDescending(d => d.P ?? 0).First();
                if (RiskBands.Rank(top.Risk) <= RiskBands.Rank(RiskBands.None))
                    sb.AppendLine("• " + t.AllClear(days.Count));
                else
                {
                    sb.AppendLine("• " + t.Highest(days.Count, Risk(lang, top.Risk), Date(top.Date), Pct(top.P), t.Conf(top.Confidence)));
                    var warn = days.Where(d => RiskBands.Current.Alarms(d.Risk)).Take(6)
                        .Select(d => $"{Date(d.Date)} {Risk(lang, d.Risk)}").ToList();
                    if (warn.Count > 0) sb.AppendLine("• " + t.Raised + string.Join(", ", warn));
                }
                var missing = days.Count(d => d.Risk == RiskBands.Unavailable);
                if (missing > 0) sb.AppendLine("• " + t.WatchDays(missing, days.Count));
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

    record Day(string Date, string Level, float? P, string Confidence, bool Operator, string Risk);

    /// <summary>Per date, the highest level over the area's cells (and its chance).</summary>
    static List<Day> Days(OutlookService.OutlookDto o, Area a, string hazard) =>
        o.Levels.Where(l => l.Hazard == hazard && a.CellIds.Contains(l.CellId)).GroupBy(l => l.Date).OrderBy(g => g.Key)
            .Select(g => g.OrderByDescending(l => RiskBands.Rank(l.Risk)).ThenByDescending(l => l.Probability ?? 0).First())
            .Select(l => new Day(l.Date, l.Level, l.Probability, l.Confidence, l.OperatorWarning, l.Risk)).ToList();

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

    static AdvisorAnswer Make(string text, string lang, OutlookService.OutlookDto o, string? area, string? cell,
                              string intent = "outlook_data")
    {
        var src = o.IssuedAt is { } i
            ? [new AdvisorSource($"GROUND outlook issued {i.ToOffset(TimeSpan.FromHours(1)):d MMM HH:mm}", "outlook")]
            : new List<AdvisorSource>();
        return new AdvisorAnswer(text + T[lang].Review, lang, src, false, OutlookService.Notice[lang], "outlook", intent, null, area, cell);
    }

    static string Date(string iso) =>
        DateTime.TryParse(iso, CultureInfo.InvariantCulture, DateTimeStyles.None, out var d)
            ? d.ToString("ddd d MMM", CultureInfo.GetCultureInfo("en-GB")) : iso;
    static string Pct(float? p) => p is null ? "–" : p < 0.01 ? "under 1%" : $"{Math.Round(p.Value * 100):0}%";
    static string Level(string lang, string level) => T[lang].Levels.GetValueOrDefault(level, level);
    /// <summary>The resident risk category name (D-043), the same words the app shows.</summary>
    static string Risk(string lang, string risk) => RiskBands.Name(lang, risk);

    record Texts(Dictionary<string, string> Hazard, Dictionary<string, string> Levels, Dictionary<string, string> Confs,
                 Func<string, string, string> Heading, Func<int, string> Parts, Func<string, string, string, string, string> First,
                 Func<int, string, string, string, string, string> Highest, Func<int, string> AllClear, string Raised, Func<int, int, string> WatchDays, string Operator,
                 string Compare, Func<string, string, string, string, string, string> CompareLine, Func<string, string, string> Basis,
                 string Old, string ChanceVsConfidence, string NoOutlook, Func<string, string> WhichArea, string Concept,
                 Func<string, string, string> Reasons, string NoReasons, string Review)
    {
        public string Conf(string c) => Confs.GetValueOrDefault(c, c);
    }

    record Extra(string NoSocial, string NoCasualties, Func<string?, string> NoRoads, Func<string, string, string> Outside,
                 Func<string, string, string> IssueTime, Func<string, string, string, string> OutOfRange);

    static readonly Dictionary<string, Extra> X = new()
    {
        ["en"] = new(
            "I don't have live social media posts, so I can't tell you what people have posted. This chat does not read X, Threads or other social media. GROUND's reviewers look at selected public posts only after an event, as evidence for checking the model.",
            "I don't have figures for people affected, injured, displaced or killed. GROUND estimates the risk of flood and heat impact for small areas; it does not count casualties. For official figures, see LASEMA (call 767 or 112) or NEMA.",
            a => "I don't have live road conditions, so I can't tell you about flooding or blockages on particular roads right now. GROUND gives a risk level for each small area and day, not the state of individual roads." +
                 (a is null ? "" : $" I can tell you the flood outlook for {a}.") + " If you see a flooded road, you can report it in the app.",
            (p, list) => $"{p} is outside GROUND's pilot area, so I don't have an outlook for it. GROUND only covers the Yaba–Bariga pilot area in Lagos: {list}.",
            (when, v) => $"The current outlook was issued {when} Lagos time" + (v == "" ? "." : $" (model {v}).") +
                         " GROUND issues a new 14-day outlook every evening at about 20:15.",
            (d, a, b) => $"GROUND's outlook only covers {a} to {b}, so I don't have a level for {d}. Ask again closer to the date."),
        ["pcm"] = new(
            "I no get social media post wey dey live, so I no fit tell you wetin people post. This chat no dey read X, Threads or any social media. GROUND reviewers dey check some public post only after wahala don happen, to check the model.",
            "I no get the number of people wey flood or heat touch, wey wound, wey comot from house or wey die. GROUND dey estimate the risk for small areas; e no dey count people. For official number, check LASEMA (call 767 or 112) or NEMA.",
            a => "I no get live road condition, so I no fit talk which road flood don cover or block now. GROUND dey give risk level for each small area and day, no be for each road." +
                 (a is null ? "" : $" I fit tell you the flood outlook for {a}.") + " If you see road wey flood cover, you fit report am for the app.",
            (p, list) => $"{p} no dey inside GROUND pilot area, so I no get outlook for am. GROUND only cover the Yaba–Bariga pilot area for Lagos: {list}.",
            (when, v) => $"The outlook wey dey now come out {when} Lagos time" + (v == "" ? "." : $" (model {v}).") +
                         " GROUND dey bring new 14-day outlook every evening around 20:15.",
            (d, a, b) => $"GROUND outlook only cover {a} reach {b}, so I no get level for {d}. Ask again when the day near."),
        ["yo"] = new(
            "Mi ò ní àwọn ìfiránṣẹ́ orí ẹ̀rọ ayélujára (social media) tó ń lọ lọ́wọ́, nítorí náà mi ò lè sọ ohun tí àwọn ènìyàn kọ. Ìjíròrò yìí kò ka X, Threads tàbí social media mìíràn.",
            "Mi ò ní iye àwọn ènìyàn tí ọ̀ràn kàn, tí ó farapa, tí ó sá kúrò nílé tàbí tí ó kú. GROUND ń ṣírò ewu fún àwọn agbègbè kékeré; kì í ka iye ènìyàn. Fún iye tó jẹ́ ti ìjọba, ẹ wo LASEMA (ẹ pe 767 tàbí 112) tàbí NEMA.",
            a => "Mi ò ní ipò àwọn ọ̀nà lọ́wọ́lọ́wọ́, nítorí náà mi ò lè sọ ọ̀nà tí omi ti bò báyìí. GROUND ń fún ní ìpele ewu fún agbègbè kékeré àti ọjọ́ kọ̀ọ̀kan, kì í ṣe fún ọ̀nà kọ̀ọ̀kan." +
                 (a is null ? "" : $" Mo lè sọ àsọtẹ́lẹ̀ ìkún omi fún {a}.") + " Tí ẹ bá rí ọ̀nà tí omi bò, ẹ lè fi ìròyìn ránṣẹ́ nínú áàpù.",
            (p, list) => $"{p} kò sí nínú agbègbè àkọ́kọ́ GROUND, nítorí náà mi ò ní àsọtẹ́lẹ̀ fún un. GROUND bo agbègbè Yaba–Bariga nìkan ní Èkó: {list}.",
            (when, v) => $"Àsọtẹ́lẹ̀ tó wà báyìí jáde ní {when} (àkókò Èkó)" + (v == "" ? "." : $" (àwòṣe {v}).") +
                         " GROUND ń gbé àsọtẹ́lẹ̀ ọjọ́ 14 tuntun jáde ní gbogbo ìrọ̀lẹ́ ní nǹkan bí 20:15.",
            (d, a, b) => $"Àsọtẹ́lẹ̀ GROUND bo {a} sí {b} nìkan, nítorí náà mi ò ní ìpele fún {d}. Ẹ tún béèrè nígbà tí ọjọ́ náà bá sún mọ́."),
    };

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
            n => $"No expected risk on any of the next {n} days.", "Days to monitor or act on: ",
            (w, n) => $"No prediction for {w} of the {n} days; that does not mean no risk.",
            "This includes a warning approved by a GROUND operator.",
            "Highest risk in the next 14 days:", (a, h, l, d, p) => $"{a}, {h.ToLowerInvariant()}: {l} on {d} (chance {p})",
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
            n => $"No risk wey we expect for any of the next {n} days.", "Days wey you go watch or act: ",
            (w, n) => $"No prediction for {w} out of the {n} days; e no mean say risk no dey.",
            "E get warning wey GROUND operator don approve.",
            "The highest risk for the next 14 days:", (a, h, l, d, p) => $"{a}, {h.ToLowerInvariant()}: {l} on {d} (chance {p})",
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
            n => $"Kò sí ewu tí a retí ní ọjọ́ {n} tó ń bọ̀.", "Àwọn ọjọ́ tí ẹ ó máa ṣọ́ra: ",
            (w, n) => $"Kò sí àsọtẹ́lẹ̀ fún ọjọ́ {w} nínú ọjọ́ {n}; èyí kò túmọ̀ sí pé kò sí ewu.",
            "Ìkìlọ̀ kan wà tí òṣìṣẹ́ GROUND ti fọwọ́ sí.",
            "Ewu tó ga jù lọ ní ọjọ́ 14 tó ń bọ̀:", (a, h, l, d, p) => $"{a}, {h.ToLowerInvariant()}: {l} ní {d} (àǹfààní {p})",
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
