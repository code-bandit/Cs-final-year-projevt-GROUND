using System.Text;
using Ground.Api.Data;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Domain;

/// <summary>
/// Human names for the cells (D-037), from configs/area_names.csv (built by `pipeline area-names` from
/// OpenStreetMap neighbourhood points). Applied at start-up and after every import, so the app, alarms and
/// warning messages say "Akoka North" rather than a cell id. A missing file changes nothing.
/// </summary>
public class AreaNames
{
    public IReadOnlyDictionary<string, string> ByCell { get; }

    public AreaNames(IReadOnlyDictionary<string, string> byCell) => ByCell = byCell;

    public static AreaNames Load(string path)
    {
        if (!File.Exists(path))
            return new AreaNames(new Dictionary<string, string>());
        var rows = Csv.Parse(File.ReadAllText(path, Encoding.UTF8));
        var head = rows[0];
        int id = Array.IndexOf(head, "cell_id"), name = Array.IndexOf(head, "area_name");
        if (id < 0 || name < 0)
            throw new InvalidDataException($"{path}: needs columns cell_id and area_name");
        return new AreaNames(rows.Skip(1).Where(r => r.Length > Math.Max(id, name) && r[name].Trim() != "")
            .ToDictionary(r => r[id], r => r[name].Trim()));
    }

    /// <summary>Sets AreaName on every known cell that has a name in the table; returns how many changed.</summary>
    public async Task<int> Apply(GroundDb db, CancellationToken ct = default)
    {
        if (ByCell.Count == 0)
            return 0;
        var changed = 0;
        foreach (var c in await db.Cells.ToListAsync(ct))
            if (ByCell.TryGetValue(c.CellId, out var n) && c.AreaName != n) { c.AreaName = n; changed++; }
        if (changed > 0)
            await db.SaveChangesAsync(ct);
        return changed;
    }
}
