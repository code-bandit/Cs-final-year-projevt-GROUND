using Microsoft.AspNetCore.RateLimiting;
using Microsoft.AspNetCore.Authentication;
using Ground.Api.Api;
using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.AspNetCore.Authentication.Cookies;
using Microsoft.EntityFrameworkCore;

var builder = WebApplication.CreateBuilder(args);

// PostgreSQL in production (schema = infra/db/init.sql, never migrated by EF);
// SQLite for local development and tests (no Docker needed).
var provider = builder.Configuration["Database:Provider"] ?? "sqlite";
var conn = builder.Configuration["Database:ConnectionString"] ?? "Data Source=ground.db";
builder.Services.AddDbContext<GroundDb>(o =>
{
    if (provider == "postgres")
        o.UseNpgsql(conn);
    else
        o.UseSqlite(conn);
});

builder.Services.AddSingleton(TimeProvider.System);
builder.Services.AddSingleton(new SeverityPolicy(
    builder.Configuration.GetValue("Warnings:AmberProbability", 0.5),
    builder.Configuration.GetValue("Warnings:RedProbability", 0.8)));
builder.Services.AddScoped<WarningService>();
builder.Services.AddScoped<ImportService>();
// Message templates (§11.4): texts from the versioned CSV, approvals in the database.
var templateFile = Path.Combine(builder.Environment.ContentRootPath,
    builder.Configuration["Templates:File"] ?? "../../configs/message_templates.csv");
builder.Services.AddSingleton(TemplateCatalog.Load(templateFile));
// The automatic message check (D-036) counts as one of the two approvals unless Messages:AutoCheckCounts is false.
builder.Services.AddScoped(sp => new MessageService(sp.GetRequiredService<GroundDb>(), sp.GetRequiredService<TemplateCatalog>(),
    sp.GetRequiredService<TimeProvider>(), builder.Configuration.GetValue("Messages:AutoCheckCounts", true)));
// Resident risk categories (D-043): thresholds per hazard from configs/risk_bands.json.
var riskFile = Path.Combine(builder.Environment.ContentRootPath, builder.Configuration["Risk:File"] ?? "../../configs/risk_bands.json");
if (File.Exists(riskFile)) RiskBands.Current = RiskBands.Load(riskFile);
// Area names (D-037): "Akoka North" instead of a cell id, from configs/area_names.csv.
var areaNames = AreaNames.Load(Path.Combine(builder.Environment.ContentRootPath,
    builder.Configuration["Areas:File"] ?? "../../configs/area_names.csv"));
builder.Services.AddSingleton(areaNames);
builder.Services.AddSingleton(sp => new ReportLimiter(sp.GetRequiredService<TimeProvider>(),
    builder.Configuration.GetValue("Reports:PerClientPerHour", 10)));
// Advisor (D-031, D-032): reviewed answers chosen by the trained intent model; optional local open model
// (Advisor:Mode = local, served by Ollama) or Claude (Advisor:Mode = claude) to write answers from them.
var advisorDir = Path.Combine(builder.Environment.ContentRootPath, builder.Configuration["Advisor:KnowledgeDir"] ?? "../../configs/advisor");
builder.Services.AddSingleton(AdvisorKnowledge.Load(advisorDir));
builder.Services.AddSingleton(AdvisorAnswers.Load(advisorDir));
builder.Services.AddHttpClient("advisor-local", c =>
    c.Timeout = TimeSpan.FromSeconds(builder.Configuration.GetValue("Advisor:Local:TimeoutSeconds", 90)));
builder.Services.AddScoped<AdvisorService>();
builder.Services.AddScoped<OutlookService>();
builder.Services.AddSingleton(sp => new OutlookCache(sp.GetRequiredService<TimeProvider>()));
// Outlook alarms by push through Expo (D-034); on unless Push:Enabled is false.
builder.Services.AddHttpClient("expo-push", c => c.Timeout = TimeSpan.FromSeconds(30));
// Web push (D-035): the server's own VAPID key pair, made on first start and kept outside the repo.
builder.Services.AddSingleton(WebPushKeys.LoadOrCreate(Path.Combine(builder.Environment.ContentRootPath,
    builder.Configuration["Push:VapidFile"] ?? "vapid-keys.json")));
builder.Services.AddScoped<PushService>(sp => new PushService(sp.GetRequiredService<GroundDb>(), sp.GetRequiredService<OutlookService>(),
    sp.GetRequiredService<IHttpClientFactory>(), sp.GetRequiredService<IConfiguration>(), sp.GetRequiredService<TimeProvider>(),
    sp.GetRequiredService<ILogger<PushService>>(), sp.GetRequiredService<WebPushKeys>()));
builder.Services.AddSingleton(sp => new PushLimiter(sp.GetRequiredService<TimeProvider>(),
    builder.Configuration.GetValue("Push:PerClientPerHour", 20)));
if (builder.Configuration.GetValue("Push:Enabled", true) && builder.Configuration.GetValue("Warnings:RunExpiryJob", true))
    builder.Services.AddHostedService<PushJob>();
// QA D-02: brute-force protection for dashboard sign-in.
builder.Services.AddSingleton(sp => new LoginLimiter(sp.GetRequiredService<TimeProvider>(),
    builder.Configuration.GetValue("Auth:MaxFailuresPerUser", 5), builder.Configuration.GetValue("Auth:MaxFailuresPerClient", 20),
    TimeSpan.FromMinutes(builder.Configuration.GetValue("Auth:FailureWindowMinutes", 15))));
builder.Services.AddSingleton(sp => new AdvisorLimiter(sp.GetRequiredService<TimeProvider>(),
    builder.Configuration.GetValue("Advisor:PerClientPerHour", 30)));
// The resident app (Expo) calls /public/* only; browsers need CORS for the Expo web build.
builder.Services.AddCors(o => o.AddPolicy("app", p => p.AllowAnyOrigin().AllowAnyHeader().WithMethods("GET", "POST")));
if (builder.Configuration.GetValue("Warnings:RunExpiryJob", true))
    builder.Services.AddHostedService<ExpiryJob>();

// QA D-03: server-side session list so sign-out really ends a session.
builder.Services.AddSingleton(sp => new SessionStore(sp.GetRequiredService<TimeProvider>()));
builder.Services.AddAuthentication(CookieAuthenticationDefaults.AuthenticationScheme)
    .AddCookie(o =>
    {
        o.Cookie.Name = "ground.auth";
        o.Cookie.HttpOnly = true;
        o.Cookie.SameSite = SameSiteMode.Strict;
        o.ExpireTimeSpan = TimeSpan.FromHours(8);
        // An API answers 401/403, not a redirect to a login page.
        o.Events.OnRedirectToLogin = c => { c.Response.StatusCode = 401; return Task.CompletedTask; };
        o.Events.OnRedirectToAccessDenied = c => { c.Response.StatusCode = 403; return Task.CompletedTask; };
        o.Events.OnValidatePrincipal = async c =>
        {
            var sessions = c.HttpContext.RequestServices.GetRequiredService<SessionStore>();
            if (!sessions.IsActive(c.Principal?.FindFirst(SessionStore.Claim)?.Value))
            {
                c.RejectPrincipal();
                await c.HttpContext.SignOutAsync(CookieAuthenticationDefaults.AuthenticationScheme);
            }
        };
    });
builder.Services.AddAuthorization();
// QA D-09: at most this many public requests run at once; the rest wait in a short queue, then get 503 instead of
// the server running out of memory.
// Load test 29 Dec 2026 (reports/load_10k/investigation): the request limit below does not limit connections. In a
// 10,000-user spike every waiting request held its own connection until the process ran out of file descriptors; then
// it could neither accept nor open the SQLite file, and the runtime aborted ("Out of memory." at about 340 MB). Past
// Server:MaxConnections Kestrel closes new connections at once, and idle keep-alive connections are closed after
// Server:KeepAliveSeconds (default 130 s), so descriptors are given back. Caddy's own idle timeout must stay shorter.
var retryAfter = builder.Configuration.GetValue("Public:RetryAfterSeconds", 30);
builder.WebHost.ConfigureKestrel(k =>
{
    k.Limits.MaxConcurrentConnections = builder.Configuration.GetValue<long?>("Server:MaxConnections", 4000);
    k.Limits.KeepAliveTimeout = TimeSpan.FromSeconds(builder.Configuration.GetValue("Server:KeepAliveSeconds", 20));
});
builder.Services.AddSingleton(sp => new BusyLog(sp.GetRequiredService<TimeProvider>(), sp.GetRequiredService<ILogger<BusyLog>>()));
builder.Services.AddRateLimiter(o =>
{
    o.RejectionStatusCode = StatusCodes.Status503ServiceUnavailable;
    // Say why and when to come back, and log how often it happens (at most once a minute), instead of a bare 503.
    o.OnRejected = async (ctx, ct) =>
    {
        var http = ctx.HttpContext;
        http.RequestServices.GetRequiredService<BusyLog>().Rejected();
        http.Response.Headers.RetryAfter = retryAfter.ToString(System.Globalization.CultureInfo.InvariantCulture);
        await http.Response.WriteAsJsonAsync(new
        {
            error = $"The service is busy. Please try again in about {retryAfter} seconds.",
            retryAfterSeconds = retryAfter,
        }, ct);
    };
    o.AddConcurrencyLimiter("public", c =>
    {
        c.PermitLimit = builder.Configuration.GetValue("Public:MaxConcurrent", 32);
        c.QueueLimit = builder.Configuration.GetValue("Public:QueueLimit", 200);
        c.QueueProcessingOrder = System.Threading.RateLimiting.QueueProcessingOrder.OldestFirst;
    });
});

var app = builder.Build();

// `dotnet run -- import <run.json>`: load one prediction run written by the Python job, then exit.
if (args.Length == 2 && args[0] == "import")
{
    using var scope = app.Services.CreateScope();
    var db0 = scope.ServiceProvider.GetRequiredService<GroundDb>();
    if (provider != "postgres")
        db0.Database.EnsureCreated();
    var (n, skipped, drafts) = await scope.ServiceProvider.GetRequiredService<ImportService>()
        .Import(ImportService.Read(args[1]));
    await areaNames.Apply(db0);
    Console.WriteLine($"imported {n} predictions ({skipped} already present), {drafts} draft warnings");
    return;
}

// `dotnet Ground.Api.dll add-user <name> <operator|reviewer>`: create or reset a dashboard sign-in on a server
// (development seeds its own). The password is read from GROUND_NEW_PASSWORD or typed, never from the command line.
if (args.Length == 3 && args[0] == "add-user")
{
    if (args[2] is not (Roles.Operator or Roles.Reviewer)) { Console.Error.WriteLine("role must be operator or reviewer"); return; }
    var pw = Environment.GetEnvironmentVariable("GROUND_NEW_PASSWORD");
    if (string.IsNullOrEmpty(pw)) { Console.Write($"password for {args[1]}: "); pw = Console.ReadLine(); }
    if (string.IsNullOrWhiteSpace(pw) || pw.Length < 10) { Console.Error.WriteLine("use a password of at least 10 characters"); return; }
    using var scope = app.Services.CreateScope();
    var db0 = scope.ServiceProvider.GetRequiredService<GroundDb>();
    if (provider != "postgres")
        db0.Database.EnsureCreated();
    var user = await db0.Users.FindAsync(args[1]);
    if (user is null) db0.Users.Add(user = new AppUser { Username = args[1] });
    user.Role = args[2];
    user.PasswordHash = new Microsoft.AspNetCore.Identity.PasswordHasher<AppUser>().HashPassword(user, pw);
    await db0.SaveChangesAsync();
    Console.WriteLine($"user {args[1]} ({args[2]}) saved");
    return;
}

// `dotnet run -- import-outlook <outlook.json>`: load one evening's two-week outlook (D-033), then exit.
if (args.Length == 2 && args[0] == "import-outlook")
{
    using var scope = app.Services.CreateScope();
    if (provider != "postgres")
        scope.ServiceProvider.GetRequiredService<GroundDb>().Database.EnsureCreated();
    var loaded = await scope.ServiceProvider.GetRequiredService<OutlookService>().Import(OutlookService.Read(args[1]));
    await areaNames.Apply(scope.ServiceProvider.GetRequiredService<GroundDb>());
    Console.WriteLine(loaded ? $"imported outlook {args[1]}" : "this outlook issue was already imported");
    if (builder.Configuration.GetValue("Push:Enabled", true))
    {
        var r = await scope.ServiceProvider.GetRequiredService<PushService>().SendDue();
        Console.WriteLine($"push: {r.Sent} alarms sent to {r.Subscriptions} subscriptions, {r.Removed} removed" +
                          (r.Errors.Count > 0 ? $"; errors: {string.Join(" | ", r.Errors.Take(3))}" : ""));
    }
    return;
}

if (provider != "postgres")
{
    using var scope = app.Services.CreateScope();
    var db = scope.ServiceProvider.GetRequiredService<GroundDb>();
    db.Database.EnsureCreated();
    if (app.Environment.IsDevelopment())
        await DemoSeed.Run(db, builder.Configuration, scope.ServiceProvider.GetRequiredService<WarningService>());
}
using (var scope = app.Services.CreateScope())
{
    var named = await areaNames.Apply(scope.ServiceProvider.GetRequiredService<GroundDb>());
    if (named > 0) app.Logger.LogInformation("area names: {N} cells named from the area table", named);
}

// Behind Caddy on the server (deploy/): take the client address from X-Forwarded-For so per-client limits work.
// Only the loopback proxy is trusted (the default KnownProxies), so clients cannot spoof it.
app.UseForwardedHeaders(new ForwardedHeadersOptions
{
    ForwardedHeaders = Microsoft.AspNetCore.HttpOverrides.ForwardedHeaders.XForwardedFor |
                       Microsoft.AspNetCore.HttpOverrides.ForwardedHeaders.XForwardedProto,
});
app.UseCors();
app.UseAuthentication();
app.UseAuthorization();
app.UseRateLimiter();
Endpoints.Map(app);
PublicEndpoints.Map(app);
app.Run();

public partial class Program;   // for WebApplicationFactory in the tests
