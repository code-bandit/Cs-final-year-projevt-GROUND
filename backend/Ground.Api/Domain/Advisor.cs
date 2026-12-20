using System.Text;
using System.Text.RegularExpressions;
using Anthropic;
using Anthropic.Models.Beta.Messages;
using Ground.Api.Data;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Domain;

public record AdvisorRequest(string Question, string? Language, string? CellId);
public record AdvisorSource(string Title, string File);
public record AdvisorAnswer(string Answer, string Language, List<AdvisorSource> Sources, bool Generated, string Notice);

public record Passage(string File, string Title, string Text);

/// <summary>
/// The advisor's knowledge base (D-031): every "## " section of configs/advisor/*.md is one passage.
/// Retrieval is plain term overlap (BM25-style weights): the corpus is small and fixed, and every
/// answer can be traced to the passages listed with it.
/// </summary>
public class AdvisorKnowledge
{
    static readonly HashSet<string> Stop = new(("a an and are as at be by can do does for from how i if in is it my of on or " +
        "should the to was what when where which who will with you your me we our this that there they").Split(' '));
    readonly List<(Passage p, Dictionary<string, int> tf, int len)> _docs = new();
    readonly Dictionary<string, int> _df = new();
    double _avgLen;

    public IReadOnlyList<Passage> Passages => _docs.Select(d => d.p).ToList();

    public static AdvisorKnowledge Load(string dir)
    {
        var k = new AdvisorKnowledge();
        if (!Directory.Exists(dir))
            return k;
        foreach (var file in Directory.GetFiles(dir, "*.md").Where(f => !f.EndsWith("README.md")).OrderBy(f => f))
        {
            string? title = null;
            var body = new StringBuilder();
            void Flush()
            {
                if (title is not null && body.Length > 0)
                    k.Add(new Passage(Path.GetFileName(file), title, body.ToString().Trim()));
                body.Clear();
            }
            foreach (var line in File.ReadAllLines(file))
            {
                if (line.StartsWith("## ")) { Flush(); title = line[3..].Trim(); }
                else if (title is not null) body.AppendLine(line);
            }
            Flush();
        }
        return k;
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

/// <summary>Answers residents' questions from the knowledge base and the active warnings only (D-031).</summary>
public class AdvisorService(AdvisorKnowledge kb, GroundDb db, TimeProvider clock, IConfiguration config, ILogger<AdvisorService> log)
{
    public const string Notice = "Answers come from GROUND's safety notes, which are still being checked. " +
                                 "Not official advice: in an emergency call 112 or 767.";
    static readonly Dictionary<string, string> LanguageNames = new()
    {
        ["en"] = "English", ["pcm"] = "Nigerian Pidgin", ["yo"] = "Yoruba",
    };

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

    public async Task<AdvisorAnswer> Ask(AdvisorRequest req, CancellationToken ct = default)
    {
        var lang = LanguageNames.ContainsKey(req.Language ?? "") ? req.Language! : "en";
        var question = Reports.Mask(req.Question);
        var passages = kb.Search(question);
        var warnings = await ActiveWarnings(req.CellId, ct);
        var sources = passages.Select(p => new AdvisorSource(p.Title, p.File)).ToList();

        var key = config["Anthropic:ApiKey"] ?? Environment.GetEnvironmentVariable("ANTHROPIC_API_KEY");
        if (string.IsNullOrEmpty(key) || passages.Count == 0 && warnings.Count == 0)
            return Offline(passages, warnings, lang, sources);

        var context = new StringBuilder();
        context.AppendLine("<warnings>");
        context.AppendLine(warnings.Count == 0 ? "No active GROUND warnings for this area." : string.Join("\n", warnings));
        context.AppendLine("</warnings>");
        foreach (var p in passages)
            context.AppendLine($"<passage title=\"{p.Title}\">\n{p.Text}\n</passage>");
        var user = $"{context}\nAnswer in {LanguageNames[lang]}.\n<question>\n{question}\n</question>";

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
                return Offline(passages, warnings, lang, sources);
            var text = string.Join("\n", response.Content.Select(c => c.Value).OfType<BetaTextBlock>().Select(t => t.Text)).Trim();
            if (text.Length == 0)
                return Offline(passages, warnings, lang, sources);
            if (lang != "en")
                text += lang == "yo" ? "\n\n(Ìtumọ̀ ẹ̀rọ ni èyí; a kò tíì ṣàyẹ̀wò rẹ̀.)" : "\n\n(Na machine translate am; person never check am yet.)";
            return new AdvisorAnswer(text, lang, sources, true, Notice);
        }
        catch (Exception e)
        {
            log.LogWarning(e, "advisor call failed; returning the retrieved passages");
            return Offline(passages, warnings, lang, sources);
        }
    }

    AdvisorAnswer Offline(List<Passage> passages, List<string> warnings, string lang, List<AdvisorSource> sources)
    {
        var sb = new StringBuilder();
        if (warnings.Count > 0)
            sb.AppendLine(string.Join("\n", warnings)).AppendLine();
        if (passages.Count == 0)
            sb.Append("I don't have information on that. In an emergency call 112 or 767.");
        foreach (var p in passages.Take(2))
            sb.AppendLine(p.Title).AppendLine(p.Text).AppendLine();
        return new AdvisorAnswer(sb.ToString().Trim(), "en", sources, false, Notice +
                                 (lang == "en" ? "" : " (Only English is available without the AI service.)"));
    }

    async Task<List<string>> ActiveWarnings(string? cellId, CancellationToken ct)
    {
        var now = clock.GetUtcNow();
        var q = db.Warnings.Where(w => w.Status == WarningStatus.Active);
        if (!string.IsNullOrEmpty(cellId))
            q = q.Where(w => w.CellId == cellId);
        var rows = (await q.ToListAsync(ct)).Where(w => w.ExpiresAt > now).ToList();
        var names = await db.Cells.ToDictionaryAsync(c => c.CellId, c => c.AreaName, ct);
        return rows.Select(w => $"Active {w.Severity} {w.Hazard} warning for {names.GetValueOrDefault(w.CellId) ?? "an area of the pilot"} " +
                                $"until {w.ExpiresAt.ToOffset(TimeSpan.FromHours(1)):dd/MM HH:mm} Lagos time.").ToList();
    }
}

/// <summary>Per-client limit on advisor questions (each one may call a paid API).</summary>
public class AdvisorLimiter(TimeProvider clock, int perHour) : ReportLimiter(clock, perHour);
