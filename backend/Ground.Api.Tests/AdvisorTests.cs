using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Ground.Api.Domain;

namespace Ground.Api.Tests;

public class AdvisorTests : IClassFixture<ApiFactory>
{
    readonly ApiFactory _f;
    public AdvisorTests(ApiFactory f) => _f = f;

    static AdvisorKnowledge Kb()
    {
        var k = new AdvisorKnowledge();
        k.Add(new Passage("f.md", "During flooding: moving around", "Do not walk or drive through flood water; it hides open drains."));
        k.Add(new Passage("h.md", "Signs of heat exhaustion", "Dizziness, heavy sweating and headache in hot humid weather."));
        k.Add(new Passage("a.md", "Privacy", "The app does not ask for your name or phone number."));
        return k;
    }

    [Fact]
    public void Retrieval_finds_the_matching_passage()
    {
        Assert.Equal("During flooding: moving around", Kb().Search("can I drive through the flooded road?")[0].Title);
        Assert.Equal("Signs of heat exhaustion", Kb().Search("I feel dizzy and I'm sweating a lot")[0].Title);
        Assert.Empty(Kb().Search("football results"));
    }

    [Fact]
    public void The_real_knowledge_base_loads()
    {
        var kb = AdvisorKnowledge.Load(Path.Combine(AppContext.BaseDirectory, "../../../../../configs/advisor"));
        Assert.True(kb.Passages.Count >= 10);
        Assert.Contains(kb.Search("heat stroke confused"), p => p.Title.Contains("Heat stroke"));
    }

    [Fact]
    public async Task Without_a_key_the_advisor_returns_the_passages_and_the_notice()
    {
        Environment.SetEnvironmentVariable("ANTHROPIC_API_KEY", null);
        var c = _f.CreateClient();
        Assert.Equal(HttpStatusCode.BadRequest, (await c.PostAsJsonAsync("/public/advisor", new { question = "" })).StatusCode);
        var r = await c.PostAsJsonAsync("/public/advisor", new { question = "Is it safe to walk through flood water?", language = "en" });
        r.EnsureSuccessStatusCode();
        var body = await r.Content.ReadFromJsonAsync<JsonElement>();
        Assert.False(body.GetProperty("generated").GetBoolean());
        Assert.Contains("112", body.GetProperty("notice").GetString());
        Assert.NotEqual(0, body.GetProperty("sources").GetArrayLength());
    }
}
