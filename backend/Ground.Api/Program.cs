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
builder.Services.AddScoped<MessageService>();
builder.Services.AddSingleton(sp => new ReportLimiter(sp.GetRequiredService<TimeProvider>(),
    builder.Configuration.GetValue("Reports:PerClientPerHour", 10)));
// Advisor (D-031): answers from configs/advisor/*.md and active warnings; Claude when a key is set.
builder.Services.AddSingleton(AdvisorKnowledge.Load(Path.Combine(builder.Environment.ContentRootPath,
    builder.Configuration["Advisor:KnowledgeDir"] ?? "../../configs/advisor")));
builder.Services.AddScoped<AdvisorService>();
builder.Services.AddSingleton(sp => new AdvisorLimiter(sp.GetRequiredService<TimeProvider>(),
    builder.Configuration.GetValue("Advisor:PerClientPerHour", 30)));
// The resident app (Expo) calls /public/* only; browsers need CORS for the Expo web build.
builder.Services.AddCors(o => o.AddPolicy("app", p => p.AllowAnyOrigin().AllowAnyHeader().WithMethods("GET", "POST")));
if (builder.Configuration.GetValue("Warnings:RunExpiryJob", true))
    builder.Services.AddHostedService<ExpiryJob>();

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
    });
builder.Services.AddAuthorization();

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
    Console.WriteLine($"imported {n} predictions ({skipped} already present), {drafts} draft warnings");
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

app.UseCors();
app.UseAuthentication();
app.UseAuthorization();
Endpoints.Map(app);
PublicEndpoints.Map(app);
app.Run();

public partial class Program;   // for WebApplicationFactory in the tests
