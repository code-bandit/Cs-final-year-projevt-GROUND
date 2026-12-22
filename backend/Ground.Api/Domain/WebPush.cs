using System.Buffers.Binary;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace Ground.Api.Domain;

/// <summary>
/// Standard Web Push (D-035) for the home-screen web app: works on iPhone (iOS 16.4+, added to the home screen)
/// and Android browsers with no Apple, Google or Expo account. Messages are encrypted for the browser with
/// RFC 8291 (aes128gcm) and the server identifies itself with a VAPID key pair (RFC 8292) that it generates
/// on first use. Only .NET's own cryptography is used.
/// </summary>
public class WebPushKeys
{
    public string PublicKey { get; init; } = "";    // base64url, uncompressed P-256 point (65 bytes)
    public string PrivateKey { get; init; } = "";   // base64url, 32-byte scalar

    public static WebPushKeys LoadOrCreate(string path)
    {
        if (File.Exists(path))
            return JsonSerializer.Deserialize<WebPushKeys>(File.ReadAllText(path))!;
        using var ec = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        var p = ec.ExportParameters(true);
        var keys = new WebPushKeys { PublicKey = B64.Encode([0x04, .. p.Q.X!, .. p.Q.Y!]), PrivateKey = B64.Encode(p.D!) };
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(path))!);
        File.WriteAllText(path, JsonSerializer.Serialize(keys));
        if (!OperatingSystem.IsWindows())
            File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite);
        return keys;
    }

    public ECDsa Signer()
    {
        var pub = B64.Decode(PublicKey);
        var ec = ECDsa.Create(new ECParameters
        {
            Curve = ECCurve.NamedCurves.nistP256, D = B64.Decode(PrivateKey),
            Q = new ECPoint { X = pub[1..33], Y = pub[33..65] },
        });
        return ec;
    }
}

public static class B64
{
    public static string Encode(byte[] b) => Convert.ToBase64String(b).TrimEnd('=').Replace('+', '-').Replace('/', '_');
    public static byte[] Decode(string s)
    {
        s = s.Replace('-', '+').Replace('_', '/');
        return Convert.FromBase64String(s + new string('=', (4 - s.Length % 4) % 4));
    }
}

public static class WebPushCrypto
{
    /// <summary>RFC 8291 aes128gcm body for one message: salt, record size, sender key, then the ciphertext.</summary>
    public static byte[] Encrypt(byte[] plaintext, byte[] uaPublic, byte[] authSecret, byte[]? salt = null, ECDiffieHellman? sender = null)
    {
        salt ??= RandomNumberGenerator.GetBytes(16);
        using var own = sender is null ? ECDiffieHellman.Create(ECCurve.NamedCurves.nistP256) : null;
        var asKey = sender ?? own!;
        var p = asKey.ExportParameters(false);
        byte[] asPublic = [0x04, .. p.Q.X!, .. p.Q.Y!];

        using var ua = ECDiffieHellman.Create(new ECParameters
        {
            Curve = ECCurve.NamedCurves.nistP256, Q = new ECPoint { X = uaPublic[1..33], Y = uaPublic[33..65] },
        });
        var ecdh = asKey.DeriveRawSecretAgreement(ua.PublicKey);

        byte[] keyInfo = [.. Encoding.ASCII.GetBytes("WebPush: info"), 0, .. uaPublic, .. asPublic];
        var ikm = HKDF.DeriveKey(HashAlgorithmName.SHA256, ecdh, 32, authSecret, keyInfo);
        var prk = HKDF.Extract(HashAlgorithmName.SHA256, ikm, salt);
        var cek = HKDF.Expand(HashAlgorithmName.SHA256, prk, 16, [.. Encoding.ASCII.GetBytes("Content-Encoding: aes128gcm"), 0]);
        var nonce = HKDF.Expand(HashAlgorithmName.SHA256, prk, 12, [.. Encoding.ASCII.GetBytes("Content-Encoding: nonce"), 0]);

        byte[] padded = [.. plaintext, 0x02];                     // one record, last-record delimiter
        var cipher = new byte[padded.Length];
        var tag = new byte[16];
        using (var gcm = new AesGcm(cek, 16))
            gcm.Encrypt(nonce, padded, cipher, tag);

        var header = new byte[16 + 4 + 1 + asPublic.Length];
        salt.CopyTo(header, 0);
        BinaryPrimitives.WriteUInt32BigEndian(header.AsSpan(16), 4096);
        header[20] = (byte)asPublic.Length;
        asPublic.CopyTo(header, 21);
        return [.. header, .. cipher, .. tag];
    }

    /// <summary>VAPID Authorization header value for one push service origin.</summary>
    public static string Vapid(WebPushKeys keys, string endpoint, string subject, DateTimeOffset now)
    {
        var aud = new Uri(endpoint).GetLeftPart(UriPartial.Authority);
        var head = B64.Encode(Encoding.UTF8.GetBytes("{\"typ\":\"JWT\",\"alg\":\"ES256\"}"));
        var body = B64.Encode(JsonSerializer.SerializeToUtf8Bytes(new { aud, exp = now.AddHours(12).ToUnixTimeSeconds(), sub = subject }));
        using var ec = keys.Signer();
        var sig = ec.SignData(Encoding.ASCII.GetBytes($"{head}.{body}"), HashAlgorithmName.SHA256);   // IEEE P1363 (r||s)
        return $"vapid t={head}.{body}.{B64.Encode(sig)}, k={keys.PublicKey}";
    }

    /// <summary>Push services the server will post to: never an arbitrary URL from a client.</summary>
    static readonly string[] Hosts = ["fcm.googleapis.com", "updates.push.services.mozilla.com", "push.services.mozilla.com",
                                      "web.push.apple.com", "notify.windows.com", "push.apple.com"];

    public static bool AllowedEndpoint(string endpoint) =>
        Uri.TryCreate(endpoint, UriKind.Absolute, out var u) && u.Scheme == "https" &&
        Hosts.Any(h => u.Host == h || u.Host.EndsWith("." + h));
}
