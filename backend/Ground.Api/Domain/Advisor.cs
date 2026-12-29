using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Anthropic;
using Anthropic.Models.Beta.Messages;
using Ground.Api.Data;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Domain;

/// <param name="Area">The area the conversation is about (follow-up questions), from the last answer.</param>
public record AdvisorRequest(string Question, string? Language, string? CellId, string? Area = null);
public record AdvisorSource(string Title, string File);

/// <param name="Engine">intent (trained model, reviewed answer), search (passage search, reviewed answer),
/// none (nothing matched), local (open model on our server), claude, or outlook (built from the stored outlook, D-042).</param>
public record AdvisorAnswer(string Answer, string Language, List<AdvisorSource> Sources, bool Generated, string Notice,
                            string Engine = "intent", string? Intent = null, double? Confidence = null,
                            string? Area = null, string? CellId = null);

public record Passage(string File, string Title, string Text, string? Id = null);

/// <summary>
/// The advisor's English knowledge base (D-031): every "## Title {#id}" section of configs/advisor/*.md is one
/// passage (README.md and files starting with "_" are not). Retrieval is plain term overlap (BM25-style
/// weights): the corpus is small and fixed, and every answer can be traced to the passages listed with it.
/// </summary>
public class AdvisorKnowledge
{
    static readonly HashSet<string> Stop = new(("a an and are as at be by can do does for from how i if in is it my of on or " +
        "should the to was what when where which who will with you your me we our this that there they").Split(' '));
    static readonly Regex Heading = new(@"^##\s+(.+?)(?:\s*\{#([a-z_]+)\})?\s*$");
    readonly List<(Passage p, Dictionary<string, int> tf, int len)> _docs = new();
    readonly Dictionary<string, int> _df = new();
    double _avgLen;

    public IReadOnlyList<Passage> Passages => _docs.Select(d => d.p).ToList();

    public static AdvisorKnowledge Load(string dir)
    {
        var k = new AdvisorKnowledge();
        foreach (var p in ReadDir(dir, includeReplies: false))
            k.Add(p);
        return k;
    }

    /// <summary>Every section of the .md files in one folder (not sub-folders).</summary>
    public static IEnumerable<Passage> ReadDir(string dir, bool includeReplies)
    {
        if (!Directory.Exists(dir))
            yield break;
        foreach (var file in Directory.GetFiles(dir, "*.md").OrderBy(f => f))
        {
            var name = Path.GetFileName(file);
            if (name == "README.md" || !includeReplies && name.StartsWith('_'))
                continue;
            string? title = null, id = null;
            var body = new StringBuilder();
            foreach (var line in File.ReadAllLines(file).Append("## end"))
            {
                var m = Heading.Match(line);
                if (!m.Success)
                {
                    if (title is not null) body.AppendLine(line);
                    continue;
                }
                if (title is not null && body.ToString().Trim().Length > 0)
                    yield return new Passage(name, title, body.ToString().Trim(), id);
                title = m.Groups[1].Value.Trim();
                id = m.Groups[2].Success ? m.Groups[2].Value : null;
                body.Clear();
            }
        }
    }

    public static List<string> Terms(string text) =>
        Regex.Matches(text.ToLowerInvariant(), @"[\p{L}\p{N}]+").Select(m => m.Value)
            .Where(t => t.Length > 1 && !Stop.Contains(t)).Select(Stem).ToList();

    static string Stem(string t) => t.Length > 4 && t.EndsWith("ing") ? t[..^3] : t.Length > 3 && t.EndsWith('s') ? t[..^1] : t;

    public void Add(Passage p)
    {
        var terms = Terms(p.Title + " " + p.Title + " " + p.Text);
        var tf = terms.GroupBy(t => t).ToDictionary(g => g.Key, g => g.Count());
        foreach (var t in tf.Keys) _df[t] = _df.GetValueOrDefault(t) + 1;
        _docs.Add((p, tf, terms.Count));
        _avgLen = _docs.Average(d => d.len);
    }

    public List<Passage> Search(string query, int k = 4)
    {
        const double k1 = 1.2, b = 0.75;
        var q = Terms(query).Distinct().ToList();
        var n = _docs.Count;
        return _docs.Select(d =>
            {
                var s = 0.0;
                foreach (var t in q)
                {
                    if (!d.tf.TryGetValue(t, out var f)) continue;
                    var idf = Math.Log(1 + (n - _df[t] + 0.5) / (_df[t] + 0.5));
                    s += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * d.len / _avgLen));
                }
                return (d.p, s);
            })
            .Where(x => x.s > 0).OrderByDescending(x => x.s).Take(k).Select(x => x.p).ToList();
    }
}

/// <summary>
/// The reviewed answers in every language (configs/advisor/*.md for English, pcm/ and yo/ for the others,
/// including the fixed replies in _replies.md), keyed by section id, plus the trained intent model (D-032).
/// </summary>
public class AdvisorAnswers
{
    public static readonly string[] Languages = ["en", "pcm", "yo"];
    readonly Dictionary<string, Dictionary<string, Passage>> _byLang = new();
    public IntentModel? Model { get; }

    public AdvisorAnswers(IEnumerable<(string Lang, Passage P)> passages, IntentModel? model)
    {
        foreach (var (lang, p) in passages.Where(x => x.P.Id is not null))
        {
            if (!_byLang.TryGetValue(lang, out var d)) _byLang[lang] = d = new();
            d[p.Id!] = p;
        }
        Model = model;
    }

    public static AdvisorAnswers Load(string dir)
    {
        var all = Languages.SelectMany(lang =>
            AdvisorKnowledge.ReadDir(lang == "en" ? dir : Path.Combine(dir, lang), includeReplies: true).Select(p => (lang, p)));
        return new AdvisorAnswers(all.ToList(), IntentModel.TryLoad(Path.Combine(dir, "intent_model.json")));
    }

    /// <summary>The section in the wanted language, else English; null when it does not exist.</summary>
    public (Passage P, string Lang)? Get(string id, string lang)
    {
        if (_byLang.TryGetValue(lang, out var d) && d.TryGetValue(id, out var p)) return (p, lang);
        if (_byLang.TryGetValue("en", out var en) && en.TryGetValue(id, out var pe)) return (pe, "en");
        return null;
    }
}

/// <summary>
/// Answers residents' questions (D-031, D-032). By default ("intent" mode) every answer is a reviewed section:
/// the trained intent model picks it, passage search is the fallback, and a fixed reply says when neither
/// matches. "local" (an open model served by Ollama on our own machine) and "claude" modes write an answer
/// from the same reviewed passages and active warnings, and fall back to the reviewed answer on any failure.
/// </summary>
public class AdvisorService(AdvisorKnowledge kb, AdvisorAnswers answers, GroundDb db, TimeProvider clock, IConfiguration config,
                            IHttpClientFactory http, ILogger<AdvisorService> log, OutlookCache? outlookCache = null)
{
    public const string Notice = "Answers come from GROUND's safety notes, which are still being checked. " +
                                 "Not official advice: in an emergency call 112 or 767.";
    static readonly Dictionary<string, string> LanguageNames = new()
    {
        ["en"] = "English", ["pcm"] = "Nigerian Pidgin", ["yo"] = "Yoruba",
    };
    /// <summary>Intents answered with fixed replies or live warnings, never by a generator.</summary>
    static readonly HashSet<string> Fixed = ["greeting", "out_of_scope", "warning_status", "outlook"];

    const string SystemPrompt = """
        You are the GROUND advisor, part of a university research app about flood and heat risk in Yaba and Bariga, Lagos.
        Answer residents' questions using only the passages and warnings given in the user turn. If they do not contain the
        answer, say you do not have that information and suggest calling 112 or 767 in an emergency, or following LASEMA and
        NEMA. Never invent warnings, phone numbers, places, times or medical doses. If the question describes an emergency
        happening now (someone trapped, swept away, unconscious, confused in the heat, an electric shock), start with: call
        112 or 767 now. Keep answers short and practical: at most about 120 words, plain sentences, no markdown headings.
        Write the whole answer in the language requested. GROUND is experimental and is not an official warning service; say
        so if the person seems to rely on it for official decisions.
        """;

    public string Mode => (config["Advisor:Mode"] ?? "intent").ToLowerInvariant();

    public async Task<AdvisorAnswer> Ask(AdvisorRequest req, CancellationToken ct = default)
    {
        var lang = LanguageNames.ContainsKey(req.Language ?? "") ? req.Language! : "en";
        var question = Reports.Mask(req.Question);
        var match = answers.Model?.Predict(question);
        // "What should I do / what precautions?" goes to the reviewed safety answers (QA D-04).
        if (OutlookAdvisor.AdviceIntent(question, match) is { } adviceIntent)
            match = new IntentMatch(adviceIntent, Math.Max(match?.P ?? 0, 0.9), true);
        // Outlook questions are answered from the stored outlook records, never generated (D-042).
        else if (await OutlookAdvisor.TryAnswer(db, clock, question, lang, req, match, ct, outlookCache) is { } fromOutlook)
            return fromOutlook;
        var warnings = await ActiveWarnings(req.CellId, lang, ct);
        var reviewed = Reviewed(question, match, warnings, lang);

        if (Mode is not ("local" or "claude") || reviewed.Intent is not null && Fixed.Contains(reviewed.Intent))
            return reviewed;
        if (Mode == "local" && !(config["Advisor:Local:Languages"] ?? "en,pcm").Split(',').Contains(lang))
            return reviewed;                         // small open models write poor Yoruba: keep the reviewed text

        var passages = new List<Passage>();
        if (match is { Confident: true } && answers.Get(match.Intent, "en") is { } top)
            passages.Add(top.P);
        passages.AddRange(kb.Search(question, 3).Where(p => passages.All(q => q.Id != p.Id)));
        if (passages.Count == 0 && warnings.Count == 0)
            return reviewed;

        var context = new StringBuilder();
        context.AppendLine("<warnings>");
        context.AppendLine(warnings.Count == 0 ? "No active GROUND warnings for this area." : string.Join("\n", warnings));
        context.AppendLine("</warnings>");
        foreach (var p in passages.Take(3))
            context.AppendLine($"<passage title=\"{p.Title}\">\n{p.Text}\n</passage>");
        var user = $"{context}\nAnswer in {LanguageNames[lang]}.\n<question>\n{question}\n</question>";

        var text = Mode == "local" ? await Local(user, ct) : await Claude(user, ct);
        if (string.IsNullOrWhiteSpace(text))
            return reviewed;
        if (lang != "en")
            text += lang == "yo" ? "\n\n(Ìtumọ̀ ẹ̀rọ ni èyí; a kò tíì ṣàyẹ̀wò rẹ̀.)" : "\n\n(Na machine write am; person never check am yet.)";
        var sources = passages.Take(3).Select(p => new AdvisorSource(p.Title, p.File)).ToList();
        return new AdvisorAnswer(text.Trim(), lang, sources, true, Notice, Mode, match?.Intent, match?.P);
    }

    /// <summary>The reviewed answer: trained intent model, then passage search, then the fixed "can't answer" reply.</summary>
    AdvisorAnswer Reviewed(string question, IntentMatch? match, List<string> warnings, string lang)
    {
        AdvisorAnswer Make(string text, string l, List<AdvisorSource> src, string engine, string? intent) =>
            new(text, l, src, false, Notice + (l == lang ? "" : " (This answer is not yet available in your language.)"),
                engine, intent, match?.P);

        AdvisorAnswer Reply(string id, string engine, string? extra = null, string? intent = null)
        {
            var r = answers.Get(id, lang);
            var text = r is null ? "" : r.Value.P.Text;
            if (extra is not null) text = text + "\n\n" + extra;
            return Make(text.Trim(), r?.Lang ?? "en", [], engine, intent ?? id);
        }

        if (match is { Confident: true })
        {
            if (match.Intent == "warning_status")
                return warnings.Count == 0
                    ? Reply("no_warning", "intent", intent: "warning_status")
                    : Reply("warning_intro", "intent", string.Join("\n", warnings), "warning_status");
            if (match.Intent is "greeting" or "out_of_scope" or "outlook")
                return Reply(match.Intent, "intent");
            if (answers.Get(match.Intent, lang) is { } a)
                return Make(a.P.Text, a.Lang, [new AdvisorSource(a.P.Title, a.P.File)], "intent", match.Intent);
        }

        var found = kb.Search(question, 1);
        if (found.Count > 0)
        {
            var p = found[0];
            var t = p.Id is not null ? answers.Get(p.Id, lang) : null;
            var (text, title, file, l) = t is { } x ? (x.P.Text, x.P.Title, x.P.File, x.Lang) : (p.Text, p.Title, p.File, "en");
            return Make(text, l, [new AdvisorSource(title, file)], "search", p.Id);
        }
        return Reply("out_of_scope", "none");
    }

    async Task<string?> Local(string user, CancellationToken ct)
    {
        var url = (config["Advisor:Local:Url"] ?? "http://localhost:11434").TrimEnd('/');
        var model = config["Advisor:Local:Model"] ?? "qwen2.5:3b";
        try
        {
            var client = http.CreateClient("advisor-local");
            var resp = await client.PostAsJsonAsync($"{url}/api/chat", new
            {
                model,
                stream = false,
                options = new { temperature = 0.2, num_predict = 300 },
                messages = new object[] { new { role = "system", content = SystemPrompt }, new { role = "user", content = user } },
            }, ct);
            resp.EnsureSuccessStatusCode();
            var body = await resp.Content.ReadFromJsonAsync<JsonElement>(ct);
            return body.GetProperty("message").GetProperty("content").GetString();
        }
        catch (Exception e) when (!ct.IsCancellationRequested)
        {
            log.LogWarning(e, "local advisor model at {Url} failed; returning the reviewed answer", url);
            return null;
        }
    }

    async Task<string?> Claude(string user, CancellationToken ct)
    {
        var key = config["Anthropic:ApiKey"] ?? Environment.GetEnvironmentVariable("ANTHROPIC_API_KEY");
        if (string.IsNullOrEmpty(key))
            return null;
        try
        {
            var client = new AnthropicClient { ApiKey = key };
            var response = await client.Beta.Messages.Create(new MessageCreateParams
            {
                Model = config["Advisor:Model"] ?? "claude-opus-5-5",
                MaxTokens = 2048,
                Betas = ["server-side-fallback-2026-07-01"],
                Fallbacks = new Default(),
                OutputConfig = new BetaOutputConfig { Effort = Effort.Low },
                System = SystemPrompt,
                Messages = [new BetaUserMessageParam { Content = user }],
            }, ct);
            if (response.StopReason == "refusal")
                return null;
            return string.Join("\n", response.Content.Select(c => c.Value).OfType<BetaTextBlock>().Select(t => t.Text)).Trim();
        }
        catch (Exception e)
        {
            log.LogWarning(e, "advisor call failed; returning the reviewed answer");
            return null;
        }
    }

    async Task<List<string>> ActiveWarnings(string? cellId, string lang, CancellationToken ct)
    {
        var now = clock.GetUtcNow();
        var q = db.Warnings.Where(w => w.Status == WarningStatus.Active);
        if (!string.IsNullOrEmpty(cellId))
            q = q.Where(w => w.CellId == cellId);
        var rows = (await q.ToListAsync(ct)).Where(w => w.ExpiresAt > now).ToList();
        var names = await db.Cells.ToDictionaryAsync(c => c.CellId, c => c.AreaName, ct);
        return rows.Select(w =>
        {
            var area = names.GetValueOrDefault(w.CellId) ?? "an area of the pilot";
            var until = w.ExpiresAt.ToOffset(TimeSpan.FromHours(1)).ToString("dd/MM HH:mm");
            return lang switch
            {
                "pcm" => $"{w.Severity} {w.Hazard} warning dey for {area} till {until} (Lagos time).",
                "yo" => $"Ìkìlọ̀ {(w.Hazard == "heat" ? "ooru" : "ìkún omi")} ({w.Severity}) fún {area} títí di {until} (àkókò Èkó).",
                _ => $"Active {w.Severity} {w.Hazard} warning for {area} until {until} Lagos time.",
            };
        }).ToList();
    }
}

/// <summary>Per-client limit on advisor questions.</summary>
public class AdvisorLimiter(TimeProvider clock, int perHour) : ReportLimiter(clock, perHour);
