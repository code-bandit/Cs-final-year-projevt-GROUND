using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.ChangeTracking;

namespace Ground.Api.Data;

public class GroundDb(DbContextOptions<GroundDb> options) : DbContext(options)
{
    public DbSet<Cell> Cells => Set<Cell>();
    public DbSet<PredictionRun> Runs => Set<PredictionRun>();
    public DbSet<Prediction> Predictions => Set<Prediction>();
    public DbSet<Warning> Warnings => Set<Warning>();
    public DbSet<WarningEvent> WarningEvents => Set<WarningEvent>();
    public DbSet<Label> Labels => Set<Label>();
    public DbSet<AppUser> Users => Set<AppUser>();
    public DbSet<TemplateApproval> TemplateApprovals => Set<TemplateApproval>();
    public DbSet<ComprehensionTest> ComprehensionTests => Set<ComprehensionTest>();
    public DbSet<CitizenReport> Reports => Set<CitizenReport>();
    public DbSet<OutlookIssue> OutlookIssues => Set<OutlookIssue>();
    public DbSet<OutlookLevel> OutlookLevels => Set<OutlookLevel>();
    public DbSet<PushSubscription> PushSubscriptions => Set<PushSubscription>();

    bool IsPostgres => Database.ProviderName?.Contains("Npgsql") == true;

    protected override void OnModelCreating(ModelBuilder b)
    {
        // PostgreSQL: the schemas and names of init.sql. SQLite has no schemas: prefix instead.
        void Table<T>(string schema, string name) where T : class =>
            b.Entity<T>().ToTable(IsPostgres ? name : $"{schema}_{name}", IsPostgres ? schema : null);

        Table<Cell>("core", "cells");
        Table<PredictionRun>("core", "prediction_runs");
        Table<Prediction>("core", "predictions");
        Table<Warning>("review", "warnings");
        Table<WarningEvent>("review", "warning_events");
        Table<Label>("labels", "labels");
        Table<AppUser>("review", "users");
        Table<TemplateApproval>("review", "template_approvals");
        Table<ComprehensionTest>("review", "comprehension_tests");
        Table<CitizenReport>("review", "citizen_reports");
        Table<OutlookIssue>("core", "outlook_issues");
        Table<OutlookLevel>("core", "outlook_levels");
        Table<PushSubscription>("review", "push_subscriptions");

        b.Entity<Cell>().HasKey(x => x.CellId);
        b.Entity<PredictionRun>().HasKey(x => x.RunId);
        b.Entity<Prediction>().HasKey(x => x.PredictionId);
        b.Entity<Prediction>().HasIndex(x => new { x.CellId, x.Hazard, x.IssueTime, x.ModelVersion }).IsUnique();
        b.Entity<Warning>().HasKey(x => x.WarningId);
        b.Entity<WarningEvent>().HasKey(x => x.EventId);
        b.Entity<Label>().HasKey(x => x.LabelId);
        b.Entity<Label>().Property(x => x.Value).HasColumnName("label");
        b.Entity<Label>().HasIndex(x => new { x.CellId, x.WindowStart, x.Hazard, x.Method, x.ProtocolVersion }).IsUnique();
        b.Entity<AppUser>().HasKey(x => x.Username);
        b.Entity<TemplateApproval>().HasKey(x => x.ApprovalId);
        b.Entity<TemplateApproval>().HasIndex(x => new { x.TemplateId, x.Language, x.TextHash, x.Reviewer }).IsUnique();
        b.Entity<ComprehensionTest>().HasKey(x => x.TestId);
        b.Entity<CitizenReport>().HasKey(x => x.ReportId);
        b.Entity<CitizenReport>().HasIndex(x => new { x.Status, x.ReceivedAt });
        b.Entity<OutlookIssue>().HasKey(x => x.IssueId);
        b.Entity<OutlookIssue>().HasIndex(x => x.IssuedAt).IsUnique();
        b.Entity<OutlookLevel>().HasKey(x => x.OutlookLevelId);
        b.Entity<OutlookLevel>().HasIndex(x => new { x.IssueId, x.CellId, x.Hazard, x.Day }).IsUnique();
        b.Entity<PushSubscription>().HasKey(x => x.Token);
        b.Entity<PushSubscription>().HasIndex(x => x.CellId);

        // One draft and one active warning per cell and hazard (init.sql partial unique indexes):
        // the service enforces the rule, the database backs it up.
        b.Entity<Warning>().HasIndex(x => new { x.CellId, x.Hazard }).IsUnique()
            .HasFilter(IsPostgres ? "status = 'draft'" : "\"Status\" = 'draft'").HasDatabaseName("one_draft_warning");
        b.Entity<Warning>().HasIndex(x => new { x.CellId, x.Hazard, x.Status }).IsUnique()
            .HasFilter(IsPostgres ? "status = 'active'" : "\"Status\" = 'active'").HasDatabaseName("one_active_warning");

        if (IsPostgres)
        {
            // snake_case columns as in init.sql
            foreach (var e in b.Model.GetEntityTypes())
                foreach (var p in e.GetProperties())
                    if (p.GetColumnName() is var n && n != "label")
                        p.SetColumnName(Snake(p.Name));
            b.Entity<Prediction>().Property(x => x.DataFreshness).HasColumnType("jsonb");
            b.Entity<Prediction>().Property(x => x.Drivers).HasColumnType("jsonb");
            b.Entity<PredictionRun>().Property(x => x.Freshness).HasColumnType("jsonb");
        }
        else
        {
            // SQLite has no timestamp type that sorts: store DateTimeOffset as a sortable number
            // (all times here are UTC, so the encoding orders correctly).
            foreach (var e in b.Model.GetEntityTypes())
                foreach (var p in e.GetProperties())
                    if (p.ClrType == typeof(DateTimeOffset) || p.ClrType == typeof(DateTimeOffset?))
                        p.SetValueConverter(new Microsoft.EntityFrameworkCore.Storage.ValueConversion.DateTimeOffsetToBinaryConverter());
            // SQLite stores arrays as comma-separated text.
            b.Entity<Prediction>().Property(x => x.ConformalSet).HasConversion(ShortArray, ShortArrayComparer);
            b.Entity<Warning>().Property(x => x.ConformalSet).HasConversion(ShortArray, ShortArrayComparer);
            b.Entity<Label>().Property(x => x.EvidenceIds).HasConversion(
                v => string.Join(',', v),
                v => string.IsNullOrEmpty(v) ? Array.Empty<long>() : v.Split(',', StringSplitOptions.None).Select(long.Parse).ToArray(),
                new ValueComparer<long[]>((a, c) => a!.SequenceEqual(c!), v => v.Aggregate(0, (h, x) => HashCode.Combine(h, x)), v => v.ToArray()));
        }
    }

    static readonly Microsoft.EntityFrameworkCore.Storage.ValueConversion.ValueConverter<short[]?, string?> ShortArray = new(
        v => v == null ? null : string.Join(',', v),
        v => v == null ? null : v.Length == 0 ? Array.Empty<short>() : v.Split(',', StringSplitOptions.None).Select(short.Parse).ToArray());

    static readonly ValueComparer<short[]?> ShortArrayComparer = new(
        (a, c) => a == null ? c == null : c != null && a.SequenceEqual(c),
        v => v == null ? 0 : v.Aggregate(0, (h, x) => HashCode.Combine(h, x)),
        v => v == null ? null : v.ToArray());

    static string Snake(string name) =>
        string.Concat(name.Select((c, i) => i > 0 && char.IsUpper(c) ? "_" + char.ToLowerInvariant(c) : char.ToLowerInvariant(c).ToString()));
}
