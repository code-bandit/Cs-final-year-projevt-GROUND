using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;

namespace Ground.Api.Domain;

public record CheckItem(string Name, bool Ok, string Detail);

public record CheckResult(bool Passed, List<CheckItem> Items)
{
    public int Failed => Items.Count(i => !i.Ok);
}

/// <summary>
/// The automatic first review of a warning text (D-036). It checks what a rule can check reliably:
/// the placeholders, that the hazard and level are named in that language, that firm warnings sound firm
/// and watch texts say the forecast is uncertain, that people are told what to do, length and sentence
/// length, Yoruba tone marks, links or stray numbers, and that the three languages agree on agencies and
/// numbers. It cannot judge whether Yoruba or Pidgin is natural or whether residents understand it; that
/// stays with one fluent reviewer and the comprehension tests (RQ5). A passing check counts as one of the
/// two approvals a text needs; a failing one does not block two human reviewers from approving it.
/// </summary>
public static class MessageCheck
{
    public const string Reviewer = "automatic check";
    public const int MaxLength = 320;
    // Sentence length in characters, not words: Yoruba is written with many short words, so a word limit
    // would hold it to a stricter standard than English for the same message.
    public const int MaxSentenceChars = 160;

    static readonly Dictionary<(string Lang, string Hazard), string[]> HazardWords = new()
    {
        [("en", "flood")] = ["flood"], [("pcm", "flood")] = ["flood"], [("yo", "flood")] = ["ikun omi"],
        [("en", "heat")] = ["heat"], [("pcm", "heat")] = ["heat"], [("yo", "heat")] = ["ooru"],
    };
    static readonly Dictionary<(string Lang, string Level), string[]> LevelWords = new()
    {
        [("en", "yellow")] = ["yellow"], [("pcm", "yellow")] = ["yellow"], [("yo", "yellow")] = ["ofeefee"],
        [("en", "amber")] = ["amber"], [("pcm", "amber")] = ["amber"], [("yo", "amber")] = ["osan"],
        [("en", "red")] = ["red"], [("pcm", "red")] = ["red"], [("yo", "red")] = ["pupa"],
        [("en", "watch")] = ["watch"], [("pcm", "watch")] = ["watch"], [("yo", "watch")] = ["isora"],
    };
    static readonly Dictionary<string, string[]> Uncertain = new()
    {
        ["en"] = ["uncertain", "not sure", "may change"], ["pcm"] = ["no too sure", "no sure", "fit change"],
        ["yo"] = ["ko daju", "le yipada"],
    };
    // Things people are told to do. Yoruba plural imperatives start with "ẹ" ("ẹ má ṣe", "ẹ yẹra", "kí ẹ sì").
    static readonly Dictionary<string, string> ActionPattern = new()
    {
        ["en"] = @"\b(avoid|keep|move|do not|don't|drink|rest|check|stay|cool|get|follow|plan|be prepared|take|go|call)\b",
        ["pcm"] = @"\b(no waka|no enter|no cross|no do|avoid|keep|carry|make|dey drink|drink|rest|check|comot|use|go|follow|clear|open|plan|do)\b",
        ["yo"] = @"(^|[\s,.:;])(e|ki e si)\s+\w+",
    };
    static readonly string[] Agencies = ["LASEMA", "NEMA", "NiMet", "112", "767"];

    public static CheckResult Run(Template t, IEnumerable<Template> sameTemplate)
    {
        var items = new List<CheckItem>();
        var plain = Strip(t.Text);
        void Add(string name, bool ok, string detail) => items.Add(new CheckItem(name, ok, detail));

        // 1. placeholders
        var missing = new[] { "area", "start", "end" }.Where(p => Regex.Matches(t.Text, $@"\{{{p}\}}").Count != 1).ToList();
        Add("Placeholders", missing.Count == 0,
            missing.Count == 0 ? "{area}, {start} and {end} each appear once" : $"needs exactly one of: {string.Join(", ", missing.Select(m => "{" + m + "}"))}");

        // 2. hazard named in this language
        var hz = HazardWords.GetValueOrDefault((t.Language, t.Hazard), []);
        Add("Names the hazard", hz.Any(w => plain.Contains(w)),
            hz.Any(w => plain.Contains(w)) ? $"mentions {t.Hazard}" : $"should say \"{string.Join("\" or \"", hz)}\"");

        // 3. level named (the colour for warnings, "watch" for uncertain texts)
        // Warnings carry the colour in brackets, "(amber)" / "(ọsàn)": matching only the bracket avoids Yoruba
        // "ọ̀sán" (afternoon), which looks like "ọsàn" (orange) once tone marks are stripped.
        var level = t.Level == "watch" ? "watch" : t.Severity;
        string Pat(string w) => level == "watch" ? $@"\b{Regex.Escape(w)}\b" : $@"\(\s*{Regex.Escape(w)}\s*\)";
        var lw = LevelWords.GetValueOrDefault((t.Language, level), []);
        var others = LevelWords.Where(kv => kv.Key.Lang == t.Language && kv.Key.Level != level && kv.Key.Level != "watch")
            .SelectMany(kv => kv.Value).Where(w => Regex.IsMatch(plain, $@"\(\s*{Regex.Escape(w)}\s*\)")).ToList();
        var named = lw.Any(w => Regex.IsMatch(plain, Pat(w)));
        Add("Names the level", named && others.Count == 0,
            !named ? $"should name the level (\"{string.Join("\" or \"", lw)}\")"
                   : others.Count > 0 ? $"also mentions another level: {string.Join(", ", others)}" : $"says {level}");

        // 4. certainty matches: watch texts say they are uncertain, warnings don't
        var unsure = Uncertain[t.Language].Any(plain.Contains);
        Add("Certainty matches the level", t.Uncertain ? unsure : !unsure,
            t.Uncertain ? (unsure ? "says the forecast is uncertain" : "a watch text must say the forecast is uncertain")
                        : (unsure ? "a firm warning should not say the forecast is uncertain" : "firm wording"));

        // 5. tells people what to do
        var actions = Regex.Matches(plain, ActionPattern[t.Language]).Count;
        Add("Tells people what to do", actions >= 2, actions >= 2 ? $"{actions} actions" : "give at least two clear actions");

        // 6. length and sentence length
        Add("Short enough", t.Text.Length <= MaxLength, $"{t.Text.Length} of {MaxLength} characters");
        var longest = Regex.Split(t.Text, @"[.:!?]\s").Max(s => s.Length);
        Add("Short sentences", longest <= MaxSentenceChars, $"longest sentence has {longest} characters (limit {MaxSentenceChars})");

        // 7. Yoruba tone marks survive (a keyboard or copy-paste can strip them, which changes meanings)
        if (t.Language == "yo")
        {
            var share = ToneShare(t.Text);
            Add("Yoruba tone marks", share >= 0.25, $"{share:P0} of vowels carry tone or under-dot marks (at least 25% expected)");
        }

        // 8. no links or stray numbers (only the emergency numbers may appear)
        var stray = Regex.Matches(t.Text, @"https?://|www\.|\b\d{3,}\b").Select(m => m.Value).Where(v => v is not ("112" or "767")).ToList();
        Add("No links or stray numbers", stray.Count == 0, stray.Count == 0 ? "none" : $"found {string.Join(", ", stray)}");

        // 9. agrees with the other languages on agencies and numbers
        var siblings = sameTemplate.Where(x => x.Language != t.Language).ToList();
        var mine = Agencies.Where(a => t.Text.Contains(a)).ToHashSet();
        var differ = siblings.SelectMany(s => Agencies.Where(a => s.Text.Contains(a) != mine.Contains(a)).Select(a => $"{a} ({s.Language})"))
            .Distinct().ToList();
        Add("Matches the other languages", differ.Count == 0,
            differ.Count == 0 ? "same agencies and numbers in every language" : $"differs on {string.Join(", ", differ)}");

        return new CheckResult(items.All(i => i.Ok), items);
    }

    /// <summary>Lower case, tone and under-dot marks removed, so "Ìkìlọ̀ ìkún omi" -> "ikilo ikun omi".</summary>
    public static string Strip(string s)
    {
        var sb = new StringBuilder();
        foreach (var ch in s.Normalize(NormalizationForm.FormD))
            if (CharUnicodeInfo.GetUnicodeCategory(ch) != UnicodeCategory.NonSpacingMark)
                sb.Append(ch);
        return sb.ToString().Normalize(NormalizationForm.FormC).ToLowerInvariant();
    }

    static double ToneShare(string s)
    {
        int vowels = 0, marked = 0;
        var d = s.Normalize(NormalizationForm.FormD);
        for (var i = 0; i < d.Length; i++)
        {
            if ("aeiouAEIOU".IndexOf(d[i]) < 0) continue;
            vowels++;
            if (i + 1 < d.Length && CharUnicodeInfo.GetUnicodeCategory(d[i + 1]) == UnicodeCategory.NonSpacingMark) marked++;
        }
        return vowels == 0 ? 0 : (double)marked / vowels;
    }
}
