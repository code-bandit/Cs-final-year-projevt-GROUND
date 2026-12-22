using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Ground.Api.Data;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Domain;

/// <summary>One row of configs/message_templates.csv.</summary>
public record Template(string TemplateId, string Hazard, string Level, string Severity, bool Uncertain,
                       string Language, string Text)
{
    /// <summary>Approvals are bound to this hash, so editing the text voids them.</summary>
    public string TextHash => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(Text.Normalize(NormalizationForm.FormC)))).ToLowerInvariant();
}

/// <summary>
/// The reviewed template table of handbook §11.4: template × language (en, pcm, yo) × severity ×
/// uncertain flag. Texts live in a versioned CSV; approvals live in the database. Loading checks that
/// every template exists in all three languages and uses only the known placeholders.
/// </summary>
public class TemplateCatalog
{
    public static readonly string[] Languages = { "en", "pcm", "yo" };
    static readonly HashSet<string> Placeholders = new() { "area", "start", "end" };
    public IReadOnlyList<Template> All { get; }

    public TemplateCatalog(IReadOnlyList<Template> rows)
    {
        var problems = new List<string>();
        foreach (var g in rows.GroupBy(r => r.TemplateId))
        {
            var langs = g.Select(r => r.Language).ToHashSet();
            foreach (var l in Languages.Where(l => !langs.Contains(l)))
                problems.Add($"{g.Key}: missing language {l}");
            if (g.Count() != langs.Count)
                problems.Add($"{g.Key}: a language appears twice");
        }
        foreach (var r in rows)
        {
            foreach (Match m in Regex.Matches(r.Text, @"\{(\w+)\}"))
                if (!Placeholders.Contains(m.Groups[1].Value))
                    problems.Add($"{r.TemplateId}/{r.Language}: unknown placeholder {{{m.Groups[1].Value}}}");
            if (r.Uncertain != (r.Level == "watch"))
                problems.Add($"{r.TemplateId}: only watch templates are for uncertain cases");
        }
        if (problems.Count > 0)
            throw new InvalidDataException("message templates: " + string.Join("; ", problems));
        All = rows;
    }

    public static TemplateCatalog Load(string path)
    {
        var lines = Csv.Parse(File.ReadAllText(path, Encoding.UTF8));
        var head = lines[0];
        int Col(string name) => Array.IndexOf(head, name) is var i and >= 0 ? i : throw new InvalidDataException($"column {name} missing");
        return new TemplateCatalog(lines.Skip(1).Where(r => r.Length > 1).Select(r => new Template(
            r[Col("template_id")], r[Col("hazard")], r[Col("level")], r[Col("severity")],
            r[Col("uncertain")] == "true", r[Col("language")], r[Col("text")])).ToList());
    }

    public Template? Find(string templateId, string language) =>
        All.FirstOrDefault(t => t.TemplateId == templateId && t.Language == language);

    /// <summary>Which template a situation needs: an uncertain set always gets the watch template,
    /// never a firm one (§11.4).</summary>
    public static string TemplateIdFor(string hazard, string severity, short[]? conformalSet)
    {
        var uncertain = conformalSet is null || conformalSet.Length != 1;
        return uncertain ? $"{hazard}-watch-any" : $"{hazard}-warning-{severity}";
    }
}

/// <summary>Minimal RFC 4180 reader (quoted fields, doubled quotes, commas and newlines inside quotes).</summary>
public static class Csv
{
    public static List<string[]> Parse(string text)
    {
        var rows = new List<string[]>();
        var row = new List<string>();
        var f = new StringBuilder();
        var q = false;
        for (var i = 0; i < text.Length; i++)
        {
            var c = text[i];
            if (q)
            {
                if (c == '"' && i + 1 < text.Length && text[i + 1] == '"') { f.Append('"'); i++; }
                else if (c == '"') q = false;
                else f.Append(c);
            }
            else if (c == '"') q = true;
            else if (c == ',') { row.Add(f.ToString()); f.Clear(); }
            else if (c == '\n' || c == '\r')
            {
                if (c == '\r' && i + 1 < text.Length && text[i + 1] == '\n') i++;
                row.Add(f.ToString()); f.Clear();
                rows.Add(row.ToArray()); row.Clear();
            }
            else f.Append(c);
        }
        if (f.Length > 0 || row.Count > 0) { row.Add(f.ToString()); rows.Add(row.ToArray()); }
        return rows;
    }
}

public record TemplateStatus(Template Template, string Status, List<TemplateApproval> Approvals,
                             List<ComprehensionTest> Tests, CheckResult Check);

public record RenderedMessage(string Language, string TemplateId, string Status, string? Text);

/// <summary>
/// Approval and rendering. A template text is usable only when it has two approvals of that exact text and
/// nobody asked for changes to it since. The automatic check (D-036) counts as one approval when it passes
/// (and `autoCheckCounts` is on), so one fluent reviewer completes it; otherwise two different reviewers are
/// needed. Nothing here sends a message anywhere: Phase 1 shows messages to operators on the dashboard only.
/// </summary>
public class MessageService(GroundDb db, TemplateCatalog catalog, TimeProvider clock, bool autoCheckCounts = true)
{
    public const int RequiredApprovals = 2;
    static readonly Dictionary<string, string> AreaFallback = new()
    {
        ["en"] = "your area", ["pcm"] = "your area", ["yo"] = "agbègbè yín",
    };
    static readonly TimeZoneInfo Lagos = FindLagos();

    static TimeZoneInfo FindLagos()
    {
        try { return TimeZoneInfo.FindSystemTimeZoneById("Africa/Lagos"); }
        catch (TimeZoneNotFoundException) { return TimeZoneInfo.CreateCustomTimeZone("WAT", TimeSpan.FromHours(1), "WAT", "WAT"); }
    }

    public async Task<List<TemplateStatus>> Statuses()
    {
        var approvals = await db.TemplateApprovals.ToListAsync();
        var tests = await db.ComprehensionTests.ToListAsync();
        return catalog.All.Select(t =>
        {
            var a = approvals.Where(x => x.TemplateId == t.TemplateId && x.Language == t.Language && x.TextHash == t.TextHash)
                .OrderBy(x => x.At).ToList();
            var ct = tests.Where(x => x.TemplateId == t.TemplateId && x.Language == t.Language && x.TextHash == t.TextHash).ToList();
            var check = MessageCheck.Run(t, catalog.All.Where(x => x.TemplateId == t.TemplateId));
            return new TemplateStatus(t, StatusOf(a, autoCheckCounts && check.Passed), a, ct, check);
        }).ToList();
    }

    static string StatusOf(List<TemplateApproval> a, bool checkPassed)
    {
        // The latest decision per reviewer counts; a human asking for changes always wins over the check.
        var latest = a.GroupBy(x => x.Reviewer).Select(g => g.OrderBy(x => x.At).Last()).ToList();
        if (latest.Any(x => x.Decision == "changes"))
            return "changes requested";
        var approvals = latest.Count(x => x.Decision == "approve") + (checkPassed ? 1 : 0);
        return approvals >= RequiredApprovals ? "approved" : "awaiting review";
    }

    public async Task<TemplateApproval> Review(string templateId, string language, string reviewer, string decision, string comment)
    {
        var t = catalog.Find(templateId, language) ?? throw new LifecycleException(404, "no such template");
        if (decision is not ("approve" or "changes"))
            throw new LifecycleException(400, "decision must be 'approve' or 'changes'");
        if (reviewer == MessageCheck.Reviewer)
            throw new LifecycleException(400, "that reviewer name is reserved for the automatic check");
        if (decision == "changes" && string.IsNullOrWhiteSpace(comment))
            throw new LifecycleException(400, "say what needs changing");
        var old = await db.TemplateApprovals.SingleOrDefaultAsync(x => x.TemplateId == templateId && x.Language == language &&
                                                                       x.TextHash == t.TextHash && x.Reviewer == reviewer);
        if (old is not null)
            db.TemplateApprovals.Remove(old);               // a reviewer's newer decision replaces their older one
        var a = new TemplateApproval
        {
            TemplateId = templateId, Language = language, TextHash = t.TextHash, Reviewer = reviewer,
            Decision = decision, Comment = comment ?? "", At = clock.GetUtcNow(),
        };
        db.TemplateApprovals.Add(a);
        await db.SaveChangesAsync();
        return a;
    }

    public async Task<ComprehensionTest> RecordTest(string templateId, string language, string by, int tested, int understood, string notes)
    {
        var t = catalog.Find(templateId, language) ?? throw new LifecycleException(404, "no such template");
        if (tested < 1 || understood < 0 || understood > tested)
            throw new LifecycleException(400, "understood must be between 0 and the number tested");
        var r = new ComprehensionTest
        {
            TemplateId = templateId, Language = language, TextHash = t.TextHash, Tested = tested,
            Understood = understood, Notes = notes ?? "", RecordedBy = by, At = clock.GetUtcNow(),
        };
        db.ComprehensionTests.Add(r);
        await db.SaveChangesAsync();
        return r;
    }

    /// <summary>The message for a warning in every language; a language without an approved text says
    /// so instead of falling back to an unreviewed one.</summary>
    public async Task<List<RenderedMessage>> ForWarning(Warning w)
    {
        var id = TemplateCatalog.TemplateIdFor(w.Hazard, w.Severity, w.ConformalSet);
        var statuses = await Statuses();
        var cell = await db.Cells.FindAsync(w.CellId);
        var pred = await db.Predictions.FindAsync(w.PredictionId);
        var start = pred?.WindowStart ?? w.ExpiresAt.AddHours(-24);
        var end = w.ExpiresAt;
        return TemplateCatalog.Languages.Select(lang =>
        {
            var s = statuses.FirstOrDefault(x => x.Template.TemplateId == id && x.Template.Language == lang);
            if (s is null)
                return new RenderedMessage(lang, id, "missing", null);
            if (s.Status != "approved")
                return new RenderedMessage(lang, id, s.Status, null);
            var text = s.Template.Text
                .Replace("{area}", cell?.AreaName ?? AreaFallback[lang])
                .Replace("{start}", Local(start))
                .Replace("{end}", Local(end));
            return new RenderedMessage(lang, id, "approved", text);
        }).ToList();
    }

    static string Local(DateTimeOffset t) =>
        TimeZoneInfo.ConvertTime(t, Lagos).ToString("dd/MM HH:mm", CultureInfo.InvariantCulture);
}
