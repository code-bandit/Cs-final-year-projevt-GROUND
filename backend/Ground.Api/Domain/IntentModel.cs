using System.Globalization;
using System.Text;
using System.Text.Json;

namespace Ground.Api.Domain;

public record IntentMatch(string Intent, double P, bool Confident);

/// <summary>
/// The advisor's trained intent model (D-032), exported by `python -m ground.pipeline advisor-train`
/// as configs/advisor/intent_model.json. Feature extraction and scoring mirror
/// ml/src/ground/advisor/intents.py exactly; the export's "checks" let tests confirm that.
/// </summary>
public class IntentModel
{
    public string Version { get; private init; } = "";
    public double Threshold { get; private init; }
    public IReadOnlyList<string> Classes => _classes;
    public IReadOnlyList<(string Text, string Intent, double P)> Checks { get; private init; } = [];

    string[] _classes = [];
    Dictionary<string, int> _vocab = new();
    double[] _idf = [];
    double[][] _coef = [];
    double[] _intercept = [];
    int _minN, _maxN;

    public static IntentModel? TryLoad(string path) => File.Exists(path) ? Load(path) : null;

    public static IntentModel Load(string path)
    {
        using var doc = JsonDocument.Parse(File.ReadAllText(path));
        var r = doc.RootElement;
        var ng = r.GetProperty("features").GetProperty("char_ngram");
        var m = new IntentModel
        {
            Version = r.GetProperty("version").GetString()!,
            Threshold = r.GetProperty("threshold").GetDouble(),
            Checks = r.GetProperty("checks").EnumerateArray()
                .Select(c => (c.GetProperty("text").GetString()!, c.GetProperty("intent").GetString()!, c.GetProperty("p").GetDouble())).ToList(),
            _classes = r.GetProperty("classes").EnumerateArray().Select(c => c.GetString()!).ToArray(),
            _vocab = r.GetProperty("vocab").EnumerateObject().ToDictionary(p => p.Name, p => p.Value.GetInt32()),
            _idf = r.GetProperty("idf").EnumerateArray().Select(v => v.GetDouble()).ToArray(),
            _intercept = r.GetProperty("intercept").EnumerateArray().Select(v => v.GetDouble()).ToArray(),
            _coef = r.GetProperty("coef").EnumerateArray().Select(row => row.EnumerateArray().Select(v => v.GetDouble()).ToArray()).ToArray(),
            _minN = ng[0].GetInt32(),
            _maxN = ng[1].GetInt32(),
        };
        return m;
    }

    /// <summary>Lower-case, strip accents and tone marks, keep letters and digits only.</summary>
    public static string Normalise(string text)
    {
        var sb = new StringBuilder();
        foreach (var c in text.Normalize(NormalizationForm.FormKD))
        {
            if (CharUnicodeInfo.GetUnicodeCategory(c) == UnicodeCategory.NonSpacingMark) continue;
            sb.Append(char.IsLetterOrDigit(c) ? char.ToLowerInvariant(c) : ' ');
        }
        return string.Join(' ', sb.ToString().Split(' ', StringSplitOptions.RemoveEmptyEntries));
    }

    public List<string> Features(string text)
    {
        var words = Normalise(text).Split(' ', StringSplitOptions.RemoveEmptyEntries);
        var f = words.Select(w => "w:" + w).ToList();
        for (var i = 0; i + 1 < words.Length; i++) f.Add($"b:{words[i]}_{words[i + 1]}");
        foreach (var w in words)
        {
            var p = $" {w} ";
            for (var n = _minN; n <= _maxN; n++)
                for (var i = 0; i + n <= p.Length; i++)
                    f.Add("c:" + p.Substring(i, n));
        }
        return f;
    }

    /// <summary>Class probabilities, in the order of <see cref="Classes"/>.</summary>
    public double[] Probabilities(string text)
    {
        var x = new Dictionary<int, double>();
        foreach (var g in Features(text).GroupBy(f => f))
            if (_vocab.TryGetValue(g.Key, out var j))
                x[j] = (1 + Math.Log(g.Count())) * _idf[j];
        var norm = Math.Sqrt(x.Values.Sum(v => v * v));
        var z = new double[_classes.Length];
        for (var k = 0; k < z.Length; k++)
        {
            var s = _intercept[k];
            if (norm > 0)
                foreach (var (j, v) in x) s += _coef[k][j] * v / norm;
            z[k] = s;
        }
        var max = z.Max();
        var e = z.Select(v => Math.Exp(v - max)).ToArray();
        var sum = e.Sum();
        return e.Select(v => v / sum).ToArray();
    }

    public IntentMatch Predict(string text)
    {
        var p = Probabilities(text);
        var k = Array.IndexOf(p, p.Max());
        return new IntentMatch(_classes[k], p[k], p[k] >= Threshold);
    }
}
