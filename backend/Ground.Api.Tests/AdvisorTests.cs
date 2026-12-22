using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging.Abstractions;

namespace Ground.Api.Tests;

public class AdvisorTests : IClassFixture<ApiFactory>
{
    readonly ApiFactory _f;
    public AdvisorTests(ApiFactory f) => _f = f;

    static readonly string Dir = Path.Combine(AppContext.BaseDirectory, "../../../../../configs/advisor");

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
    public void The_real_knowledge_base_loads_with_ids_and_translations()
    {
        var kb = AdvisorKnowledge.Load(Dir);
        Assert.True(kb.Passages.Count >= 16);
        Assert.All(kb.Passages, p => Assert.NotNull(p.Id));
        Assert.DoesNotContain(kb.Passages, p => p.File.StartsWith('_'));          // fixed replies are not searchable
        Assert.Contains(kb.Search("heat stroke confused"), p => p.Id == "heat_stroke");
        var a = AdvisorAnswers.Load(Dir);
        foreach (var lang in AdvisorAnswers.Languages)
            foreach (var p in kb.Passages)
                Assert.Equal(lang, a.Get(p.Id!, lang)!.Value.Lang);              // every section exists in every language
        Assert.Equal("yo", a.Get("greeting", "yo")!.Value.Lang);
    }

    [Fact]
    public void Tone_marks_and_case_do_not_change_the_features()
    {
        Assert.Equal("ikun omi ti wo ile mi", IntentModel.Normalise("Ìkún omi ti wọ ilé mi!"));
        Assert.Equal("water dey enter my house", IntentModel.Normalise("  Water dey enter my HOUSE?? "));
    }

    [Fact]
    public void The_exported_intent_model_matches_python()
    {
        var m = IntentModel.Load(Path.Combine(Dir, "intent_model.json"));
        Assert.NotEmpty(m.Checks);
        foreach (var (text, intent, p) in m.Checks)
        {
            var r = m.Predict(text);
            Assert.Equal(intent, r.Intent);
            Assert.Equal(p, r.P, 3);
        }
    }

    async Task<JsonElement> Ask(string question, string lang)
    {
        var r = await _f.CreateClient().PostAsJsonAsync("/public/advisor", new { question, language = lang });
        r.EnsureSuccessStatusCode();
        return await r.Content.ReadFromJsonAsync<JsonElement>();
    }

    [Fact]
    public async Task By_default_answers_are_reviewed_sections_chosen_by_the_trained_model()
    {
        var c = _f.CreateClient();
        Assert.Equal(HttpStatusCode.BadRequest, (await c.PostAsJsonAsync("/public/advisor", new { question = "" })).StatusCode);

        var en = await Ask("Is it safe to walk through flood water?", "en");
        Assert.False(en.GetProperty("generated").GetBoolean());
        Assert.Equal("intent", en.GetProperty("engine").GetString());
        Assert.Equal("flood_moving", en.GetProperty("intent").GetString());
        Assert.Contains("112", en.GetProperty("notice").GetString());

        var pcm = await Ask("water dey enter my house wetin I go do", "pcm");
        Assert.Equal("flood_home", pcm.GetProperty("intent").GetString());
        Assert.Equal("pcm", pcm.GetProperty("language").GetString());
        Assert.Contains("main switch", pcm.GetProperty("answer").GetString());

        var yo = await Ask("Ta ni kí n pè nígbà pàjáwìrì", "yo");
        Assert.Equal("emergency_contacts", yo.GetProperty("intent").GetString());
        Assert.Contains("112", yo.GetProperty("answer").GetString());

        var none = await Ask("Is there a flood warning in my area?", "en");
        Assert.Equal("warning_status", none.GetProperty("intent").GetString());
        Assert.Contains("no active GROUND warning", none.GetProperty("answer").GetString());
    }

    sealed class StubHandler(Func<HttpRequestMessage, HttpResponseMessage> f) : HttpMessageHandler
    {
        public List<string> Bodies { get; } = [];
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage r, CancellationToken ct)
        {
            Bodies.Add(await r.Content!.ReadAsStringAsync(ct));
            return f(r);
        }
    }

    sealed class Factory(HttpMessageHandler h) : IHttpClientFactory
    {
        public HttpClient CreateClient(string name) => new(h, disposeHandler: false);
    }

    AdvisorService Service(IServiceScope scope, HttpMessageHandler h, string mode = "local") =>
        new(AdvisorKnowledge.Load(Dir), AdvisorAnswers.Load(Dir), scope.ServiceProvider.GetRequiredService<GroundDb>(),
            TimeProvider.System,
            new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?> { ["Advisor:Mode"] = mode }).Build(),
            new Factory(h), NullLogger<AdvisorService>.Instance);

    [Fact]
    public async Task Local_mode_writes_from_the_reviewed_passages_and_falls_back_on_failure()
    {
        using var scope = _f.Services.CreateScope();
        var ok = new StubHandler(_ => new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = JsonContent.Create(new { message = new { role = "assistant", content = "Do not cross flood water." } }),
        });
        var a = await Service(scope, ok).Ask(new AdvisorRequest("Can I drive through the flooded road?", "en", null));
        Assert.True(a.Generated);
        Assert.Equal("local", a.Engine);
        Assert.Equal("Do not cross flood water.", a.Answer);
        Assert.Contains("Fifteen centimetres", ok.Bodies.Single());            // the reviewed passage was sent as context

        var down = new StubHandler(_ => new HttpResponseMessage(HttpStatusCode.ServiceUnavailable));
        var b = await Service(scope, down).Ask(new AdvisorRequest("Can I drive through the flooded road?", "en", null));
        Assert.False(b.Generated);
        Assert.Equal("intent", b.Engine);

        var yo = await Service(scope, ok).Ask(new AdvisorRequest("Ṣé mo lè rìn kọjá nínú omi àgbàrá", "yo", null));
        Assert.False(yo.Generated);                                             // Yoruba stays on reviewed text
        Assert.Equal("yo", yo.Language);

        var hello = await Service(scope, ok).Ask(new AdvisorRequest("hello", "en", null));
        Assert.False(hello.Generated);                                          // fixed replies are never generated
    }
}
