using Ground.Api.Data;
using Microsoft.AspNetCore.Identity;
using Microsoft.EntityFrameworkCore;

namespace Ground.Api.Domain;

/// <summary>
/// Development only: creates the users listed in configuration and imports the demo run written by
/// `python -m ground.pipeline dashboard-demo` (real features, a placeholder score, model version
/// "demo-not-a-model"). Never runs against PostgreSQL.
/// </summary>
public static class DemoSeed
{
    public static async Task Run(GroundDb db, IConfiguration cfg, WarningService warnings)
    {
        var hasher = new PasswordHasher<AppUser>();
        foreach (var u in cfg.GetSection("Demo:Users").GetChildren())
        {
            var name = u["Username"]!;
            if (await db.Users.FindAsync(name) is null)
            {
                var user = new AppUser { Username = name, Role = u["Role"]! };
                user.PasswordHash = hasher.HashPassword(user, u["Password"]!);
                db.Users.Add(user);
            }
        }
        await db.SaveChangesAsync();

        var file = cfg["Demo:RunFile"];
        if (string.IsNullOrEmpty(file) || !File.Exists(file) || await db.Predictions.AnyAsync())
            return;
        var import = new ImportService(db, warnings, TimeProvider.System);
        var (n, _, drafts) = await import.Import(ImportService.Read(file));
        Console.WriteLine($"demo: imported {n} predictions, {drafts} draft warnings from {file}");
    }
}
