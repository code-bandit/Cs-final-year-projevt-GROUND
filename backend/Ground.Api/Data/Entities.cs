namespace Ground.Api.Data;

// Entities mirror infra/db/init.sql (handbook §10). The PostgreSQL schema is the source of truth;
// EF Core maps onto it and never migrates it. SQLite is used only for local development and tests.

public class Cell
{
    public string CellId { get; set; } = "";
    public string GridVersion { get; set; } = "";
    public string? AreaName { get; set; }
    public double? CentroidLat { get; set; }               // for the app to find its own cell on the phone (D-033)
    public double? CentroidLon { get; set; }
}

public class PredictionRun
{
    public long RunId { get; set; }
    public DateTimeOffset IssueTime { get; set; }
    public string Hazard { get; set; } = "flood";          // flood | heat
    public string ModelVersion { get; set; } = "";
    public string FeatureVersion { get; set; } = "";
    public DateTimeOffset StartedAt { get; set; }
    public DateTimeOffset? FinishedAt { get; set; }
    public string Status { get; set; } = "running";     // running | succeeded | failed
    public int Rows { get; set; }
    public string Freshness { get; set; } = "{}";          // JSON: per-source age and status
}

public class Prediction
{
    public long PredictionId { get; set; }
    public long SnapshotId { get; set; }
    public string CellId { get; set; } = "";
    public string Hazard { get; set; } = "flood";          // flood | heat
    public DateTimeOffset IssueTime { get; set; }
    public DateTimeOffset WindowStart { get; set; }
    public DateTimeOffset WindowEnd { get; set; }
    public string ModelVersion { get; set; } = "";
    public string FeatureVersion { get; set; } = "";
    public float Score { get; set; }
    public float? Probability { get; set; }
    public short[]? ConformalSet { get; set; }
    public bool EmptySet { get; set; }
    public string RiskCategory { get; set; } = "low";      // low | review | high | insufficient_data
    public string DataFreshness { get; set; } = "{}";      // JSON
    public string Drivers { get; set; } = "[]";            // JSON: top SHAP drivers (D-018)
    public DateTimeOffset CreatedAt { get; set; }
}

public static class WarningStatus
{
    public const string Draft = "draft", Active = "active", Expired = "expired", Cancelled = "cancelled";
}

public class Warning
{
    public Guid WarningId { get; set; }
    public string CellId { get; set; } = "";
    public string Hazard { get; set; } = "flood";
    public string Status { get; set; } = WarningStatus.Draft;
    public string Severity { get; set; } = "yellow";       // yellow | amber | red
    public long PredictionId { get; set; }
    public string ModelVersion { get; set; } = "";
    public float? Probability { get; set; }
    public short[]? ConformalSet { get; set; }
    public string Reason { get; set; } = "";
    public Guid? ReplacesWarningId { get; set; }
    public DateTimeOffset? IssuedAt { get; set; }
    public DateTimeOffset ExpiresAt { get; set; }
    public string? ReviewedBy { get; set; }
    public DateTimeOffset UpdatedAt { get; set; }
}

public class WarningEvent
{
    public long EventId { get; set; }
    public Guid WarningId { get; set; }
    public string? FromStatus { get; set; }
    public string ToStatus { get; set; } = "";
    public string Actor { get; set; } = "";
    public string Reason { get; set; } = "";
    public DateTimeOffset At { get; set; }
}

public class Label
{
    public long LabelId { get; set; }
    public string CellId { get; set; } = "";
    public DateTimeOffset WindowStart { get; set; }
    public DateTimeOffset WindowEnd { get; set; }
    public string Hazard { get; set; } = "flood";
    public short? Value { get; set; }                      // 1, 0, or null = unknown
    public string? NegativeBasis { get; set; }
    public string Method { get; set; } = "protocol";        // protocol | label_model | reviewed
    public float? LabelModelP { get; set; }
    public long[] EvidenceIds { get; set; } = Array.Empty<long>();
    public string ProtocolVersion { get; set; } = "";
    public string? ReviewerCode { get; set; }
    public DateTimeOffset? ReviewedAt { get; set; }
    public string? Rationale { get; set; }
}

public class AppUser
{
    public string Username { get; set; } = "";
    public string Role { get; set; } = "";                 // operator | reviewer
    public string PasswordHash { get; set; } = "";
}

/// <summary>A reviewer's decision on one template text (bound to the text's hash, §11.4).</summary>
public class TemplateApproval
{
    public long ApprovalId { get; set; }
    public string TemplateId { get; set; } = "";
    public string Language { get; set; } = "";
    public string TextHash { get; set; } = "";
    public string Reviewer { get; set; } = "";
    public string Decision { get; set; } = "";            // approve | changes
    public string Comment { get; set; } = "";
    public DateTimeOffset At { get; set; }
}

/// <summary>Comprehension test of one template text with residents (RQ5, §11.4).</summary>
public class ComprehensionTest
{
    public long TestId { get; set; }
    public string TemplateId { get; set; } = "";
    public string Language { get; set; } = "";
    public string TextHash { get; set; } = "";
    public int Tested { get; set; }
    public int Understood { get; set; }
    public string Notes { get; set; } = "";
    public string RecordedBy { get; set; } = "";
    public DateTimeOffset At { get; set; }
}

public static class ReportStatus
{
    public const string New = "new", Accepted = "accepted", Rejected = "rejected";
}

/// <summary>A resident's flood report from the app (D-030). No name, phone or account is stored;
/// the position is rounded to about 100 m. A reviewer accepts or rejects it; accepted reports are
/// exported to the evidence sheet and go through the same checks as any other evidence.</summary>
public class CitizenReport
{
    public Guid ReportId { get; set; }
    public string Hazard { get; set; } = "flood";
    public double Lat { get; set; }
    public double Lon { get; set; }
    public string PlaceText { get; set; } = "";
    public DateTimeOffset ObservedAt { get; set; }
    public DateTimeOffset ReceivedAt { get; set; }
    public short Severity { get; set; }                    // 1 nuisance, 2 road impassable, 3 water in buildings
    public string Description { get; set; } = "";          // masked: no phone numbers, e-mails or @handles
    public string Status { get; set; } = ReportStatus.New;
    public string? ReviewedBy { get; set; }
    public DateTimeOffset? ReviewedAt { get; set; }
    public string? ReviewNote { get; set; }
}

/// <summary>One evening's two-week outlook (D-033): automatic, never reviewed by an operator.</summary>
public class OutlookIssue
{
    public long IssueId { get; set; }
    public DateTimeOffset IssuedAt { get; set; }
    public string ModelVersions { get; set; } = "";         // JSON {hazard: version}
    public string FeatureVersion { get; set; } = "";
    public string Notes { get; set; } = "";
    public DateTimeOffset ImportedAt { get; set; }
}

public class OutlookLevel
{
    public long OutlookLevelId { get; set; }
    public long IssueId { get; set; }
    public string CellId { get; set; } = "";
    public string Hazard { get; set; } = "flood";
    public short Day { get; set; }                           // 1 = the next window
    public string Date { get; set; } = "";                   // Lagos date of the window start, yyyy-MM-dd
    public DateTimeOffset WindowStart { get; set; }
    public DateTimeOffset WindowEnd { get; set; }
    public short LeadDays { get; set; }
    public string Confidence { get; set; } = "";             // final | medium | low | very_low
    public string Level { get; set; } = "unknown";           // unknown | none | watch | yellow | amber | red
    public float? Probability { get; set; }
    public string Category { get; set; } = "";
}

/// <summary>An outlook alarm subscription (D-034): anonymous Expo push token, area and language only.</summary>
public class PushSubscription
{
    public string Token { get; set; } = "";                  // Expo push token, or the browser's push endpoint URL
    public string Kind { get; set; } = "expo";               // expo | web (D-035)
    public string? P256dh { get; set; }                      // web only: the browser's encryption key and secret
    public string? Auth { get; set; }
    public string CellId { get; set; } = "";
    public string Language { get; set; } = "en";
    public string Told { get; set; } = "{}";                  // JSON {"<hazard>|<date>": level} already pushed
    public DateTimeOffset CreatedAt { get; set; }
    public DateTimeOffset UpdatedAt { get; set; }
    public DateTimeOffset? LastSentAt { get; set; }
}
