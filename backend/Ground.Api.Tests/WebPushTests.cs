using System.Buffers.Binary;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Ground.Api.Data;
using Ground.Api.Domain;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging.Abstractions;

namespace Ground.Api.Tests;

public class WebPushTests : IClassFixture<PushFactory>
{
    readonly ApiFactory _f;
    public WebPushTests(PushFactory f) => _f = f.Api;

    /// <summary>The browser's side of RFC 8291, written from the RFC, to check the server's encryption.</summary>
    static byte[] Decrypt(byte[] body, ECDiffieHellman ua, byte[] auth)
    {
        var salt = body[..16];
        var idlen = body[20];
        var asPublic = body[21..(21 + idlen)];
        var cipher = body[(21 + idlen)..];
        var up = ua.ExportParameters(false);
        byte[] uaPublic = [0x04, .. up.Q.X!, .. up.Q.Y!];
        using var asKey = ECDiffieHellman.Create(new ECParameters
            { Curve = ECCurve.NamedCurves.nistP256, Q = new ECPoint { X = asPublic[1..33], Y = asPublic[33..65] } });
        var ecdh = ua.DeriveRawSecretAgreement(asKey.PublicKey);
        var ikm = HKDF.DeriveKey(HashAlgorithmName.SHA256, ecdh, 32, auth, [.. Encoding.ASCII.GetBytes("WebPush: info"), 0, .. uaPublic, .. asPublic]);
        var prk = HKDF.Extract(HashAlgorithmName.SHA256, ikm, salt);
        var cek = HKDF.Expand(HashAlgorithmName.SHA256, prk, 16, [.. Encoding.ASCII.GetBytes("Content-Encoding: aes128gcm"), 0]);
        var nonce = HKDF.Expand(HashAlgorithmName.SHA256, prk, 12, [.. Encoding.ASCII.GetBytes("Content-Encoding: nonce"), 0]);
        var plain = new byte[cipher.Length - 16];
        using var gcm = new AesGcm(cek, 16);
        gcm.Decrypt(nonce, cipher[..^16], cipher[^16..], plain);
        Assert.Equal(4096u, BinaryPrimitives.ReadUInt32BigEndian(body.AsSpan(16)));
        Assert.Equal(0x02, plain[^1]);                                 // last-record delimiter
        return plain[..^1];
    }

    static (ECDiffieHellman Ua, string P256dh, string Auth) Browser()
    {
        var ua = ECDiffieHellman.Create(ECCurve.NamedCurves.nistP256);
        var p = ua.ExportParameters(false);
        return (ua, B64.Encode([0x04, .. p.Q.X!, .. p.Q.Y!]), B64.Encode(RandomNumberGenerator.GetBytes(16)));
    }

    [Fact]
    public void Messages_decrypt_on_the_browser_side_and_the_vapid_token_verifies()
    {
        var (ua, p256dh, auth) = Browser();
        var body = WebPushCrypto.Encrypt("hello Akoka"u8.ToArray(), B64.Decode(p256dh), B64.Decode(auth));
        Assert.Equal("hello Akoka", Encoding.UTF8.GetString(Decrypt(body, ua, B64.Decode(auth))));

        var dir = Path.Combine(Path.GetTempPath(), $"vapid-{Guid.NewGuid():N}");
        var keys = WebPushKeys.LoadOrCreate(Path.Combine(dir, "k.json"));
        Assert.Equal(keys.PublicKey, WebPushKeys.LoadOrCreate(Path.Combine(dir, "k.json")).PublicKey);   // kept, not remade
        var h = WebPushCrypto.Vapid(keys, "https://web.push.apple.com/abc", "https://ground.example", DateTimeOffset.UtcNow);
        var jwt = h["vapid t=".Length..h.IndexOf(',')];
        var parts = jwt.Split('.');
        var claims = JsonDocument.Parse(B64.Decode(parts[1])).RootElement;
        Assert.Equal("https://web.push.apple.com", claims.GetProperty("aud").GetString());
        using var verify = ECDsa.Create(new ECParameters
        {
            Curve = ECCurve.NamedCurves.nistP256,
            Q = new ECPoint { X = B64.Decode(keys.PublicKey)[1..33], Y = B64.Decode(keys.PublicKey)[33..65] },
        });
        Assert.True(verify.VerifyData(Encoding.ASCII.GetBytes($"{parts[0]}.{parts[1]}"), B64.Decode(parts[2]), HashAlgorithmName.SHA256));
        Assert.EndsWith($"k={keys.PublicKey}", h);
        Directory.Delete(dir, true);
    }

    [Fact]
    public void Only_known_push_services_are_accepted()
    {
        Assert.True(WebPushCrypto.AllowedEndpoint("https://web.push.apple.com/QAbc"));
        Assert.True(WebPushCrypto.AllowedEndpoint("https://fcm.googleapis.com/fcm/send/xyz"));
        Assert.False(WebPushCrypto.AllowedEndpoint("http://fcm.googleapis.com/fcm/send/xyz"));
        Assert.False(WebPushCrypto.AllowedEndpoint("https://evil.example/fcm.googleapis.com"));
        Assert.False(WebPushCrypto.AllowedEndpoint("https://127.0.0.1/x"));
    }

    sealed class PushServiceStub(HttpStatusCode status) : HttpMessageHandler
    {
        public List<(HttpRequestMessage Req, byte[] Body)> Calls { get; } = [];
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage r, CancellationToken ct)
        {
            Calls.Add((r, await r.Content!.ReadAsByteArrayAsync(ct)));
            return new HttpResponseMessage(status);
        }
    }

    sealed class Factory(HttpMessageHandler h) : IHttpClientFactory
    {
        public HttpClient CreateClient(string name) => new(h, disposeHandler: false);
    }

    [Fact]
    public async Task Web_subscribers_get_encrypted_alarms_and_expired_ones_are_removed()
    {
        using var scope = _f.Services.CreateScope();
        var db = scope.ServiceProvider.GetRequiredService<GroundDb>();
        var outlook = scope.ServiceProvider.GetRequiredService<OutlookService>();
        const string cell = "88589c9807fffff";
        var now = DateTimeOffset.UtcNow;
        var start = new DateTimeOffset(now.UtcDateTime.Date.AddDays(1).AddHours(12), TimeSpan.Zero);
        await outlook.Import(new("outlook", now.AddSeconds(-90), new() { ["heat"] = "t" }, "wx-v2", [], [new(cell, 6.5, 3.39)],
            [new(1, start.ToString("yyyy-MM-dd"), start, start.AddDays(1), 1, "final")],
            [new(cell, "heat", 1, "red", 0.9, "high")]));

        var keys = WebPushKeys.LoadOrCreate(Path.Combine(Path.GetTempPath(), $"vapid-{Guid.NewGuid():N}.json"));
        var ok = new PushServiceStub(HttpStatusCode.Created);
        PushService Svc(HttpMessageHandler h) => new(db, outlook, new Factory(h), new ConfigurationBuilder().Build(), TimeProvider.System,
                                                     NullLogger<PushService>.Instance, keys);
        var (ua, p256dh, auth) = Browser();
        var endpoint = "https://web.push.apple.com/QTEST" + Guid.NewGuid().ToString("N");
        Assert.Equal("not a known push service", await Svc(ok).SubscribeWeb(new("https://evil.example/x", new(p256dh, auth), cell, "en")));
        Assert.Null(await Svc(ok).SubscribeWeb(new(endpoint, new(p256dh, auth), cell, "en")));

        var r = await Svc(ok).SendDue();
        var call = Assert.Single(ok.Calls, c => c.Req.RequestUri!.ToString() == endpoint);
        Assert.Equal("aes128gcm", call.Req.Content!.Headers.ContentEncoding.Single());
        Assert.StartsWith("vapid t=", call.Req.Headers.GetValues("Authorization").Single());
        var msg = JsonDocument.Parse(Decrypt(call.Body, ua, B64.Decode(auth))).RootElement;
        Assert.StartsWith("Very high heat risk for", msg.GetProperty("title").GetString());
        Assert.True(r.Sent >= 1);

        var gone = new PushServiceStub(HttpStatusCode.Gone);
        var sub = await db.PushSubscriptions.FindAsync(endpoint);
        sub!.Told = "{}";
        await db.SaveChangesAsync();
        await Svc(gone).SendDue();
        Assert.Null(await db.PushSubscriptions.FindAsync(endpoint));
    }
}
