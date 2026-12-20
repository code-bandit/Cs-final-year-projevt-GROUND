using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Ground.Api.Domain;
using Microsoft.AspNetCore.Mvc.Testing;

namespace Ground.Api.Tests;

public class ReportTests : IClassFixture<ApiFactory>
{
    readonly ApiFactory _f;
    public ReportTests(ApiFactory f) { _f = f; f.Seed(); }

    async Task<HttpClient> SignedIn(string user)
    {
        var c = _f.CreateClient(new WebApplicationFactoryClientOptions { HandleCookies = true });
        (await c.PostAsJsonAsync("/auth/login", new { username = user, password = "pw-" + user })).EnsureSuccessStatusCode();
        return c;
    }

    [Fact]
    public void Personal_details_are_masked()
    {
        var t = Reports.Mask("call me 0803 123 4567 or a@b.com, see https://x.com/abc and @someone");
        Assert.DoesNotContain("0803", t);
        Assert.DoesNotContain("a@b.com", t);
        Assert.DoesNotContain("https://", t);
        Assert.DoesNotContain("@someone", t);
    }

    [Fact]
    public async Task A_resident_report_needs_no_login_and_reaches_reviewers_only()
    {
        var anon = _f.CreateClient();
        var bad = await anon.PostAsJsonAsync("/public/reports", new { lat = 6.6, lon = 3.38, severity = 2 });
        Assert.Equal(HttpStatusCode.BadRequest, bad.StatusCode);              // outside the pilot
        var ok = await anon.PostAsJsonAsync("/public/reports",
            new { lat = 6.51234, lon = 3.38765, severity = 2, placeText = "Herbert Macaulay Way", description = "knee deep, call 08031234567" });
        ok.EnsureSuccessStatusCode();
        Assert.Equal(HttpStatusCode.Unauthorized, (await anon.GetAsync("/reports")).StatusCode);
        Assert.Equal(HttpStatusCode.Forbidden, (await (await SignedIn("op")).GetAsync("/reports")).StatusCode);

        var rev = await SignedIn("rev");
        var queue = await rev.GetFromJsonAsync<JsonElement>("/reports");
        var r = queue.EnumerateArray().First(x => x.GetProperty("placeText").GetString() == "Herbert Macaulay Way");
        Assert.Equal(6.512, r.GetProperty("lat").GetDouble());                 // rounded to ~100 m
        Assert.DoesNotContain("0803", r.GetProperty("description").GetString());
        var id = r.GetProperty("reportId").GetString();
        Assert.Equal(HttpStatusCode.BadRequest, (await rev.PostAsJsonAsync($"/reports/{id}/review", new { decision = "accept", note = "" })).StatusCode);
        (await rev.PostAsJsonAsync($"/reports/{id}/review", new { decision = "accept", note = "matches rain that day" })).EnsureSuccessStatusCode();
        Assert.Equal(HttpStatusCode.Conflict, (await rev.PostAsJsonAsync($"/reports/{id}/review", new { decision = "reject", note = "x" })).StatusCode);
        var csv = await rev.GetStringAsync("/reports/evidence.csv");
        Assert.StartsWith("source_type,source_name", csv);
        Assert.Contains("resident_report", csv);
    }

    [Fact]
    public async Task The_app_sees_only_active_warnings()
    {
        var anon = _f.CreateClient();
        var body = await anon.GetFromJsonAsync<JsonElement>("/public/warnings?lang=en");
        Assert.Contains("Not an official warning", body.GetProperty("notice").GetString());
        foreach (var w in body.GetProperty("warnings").EnumerateArray())
            Assert.True(w.GetProperty("expiresAt").GetDateTimeOffset() > DateTimeOffset.UtcNow);
    }
}
