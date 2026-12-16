# Local HTTPS MITM proxy using .NET (no external deps).
# Creates its own CA, trusts it in CurrentUser Root store, mints per-host leaf certs,
# decrypts HTTPS and logs request/response bodies.
#
# ASCII-ONLY. PowerShell 5.1 reads BOM-less UTF-8 as ANSI and mangles non-ASCII.
#
# Usage:  powershell -ExecutionPolicy Bypass -File mitm_proxy.ps1 -Port 8899
param(
    [int]$Port = 8899,
    [string]$WorkDir = 'C:\pktcap\mitm'
)

$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
$caPfx = Join-Path $WorkDir 'ca.pfx'
$log = Join-Path $WorkDir 'mitm.log'
$bodyDir = Join-Path $WorkDir 'bodies'
New-Item -ItemType Directory -Force -Path $bodyDir | Out-Null

$code = @'
using System;
using System.Collections.Concurrent;
using System.IO;
using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Threading;

public class MitmProxy
{
    static X509Certificate2 _ca;
    static string _logPath;
    static string _bodyDir;
    static readonly object _lock = new object();
    static readonly ConcurrentDictionary<string, X509Certificate2> _leafs = new ConcurrentDictionary<string, X509Certificate2>();

    public static void Log(string msg)
    {
        string line = "[" + DateTime.Now.ToString("HH:mm:ss") + "] " + msg;
        Console.WriteLine(line);
        lock (_lock)
        {
            try { File.AppendAllText(_logPath, line + "\n", Encoding.UTF8); } catch { }
        }
    }

    public static void Init(string workDir)
    {
        _logPath = Path.Combine(workDir, "mitm.log");
        _bodyDir = Path.Combine(workDir, "bodies");
        Directory.CreateDirectory(_bodyDir);
        string caPfx = Path.Combine(workDir, "ca.pfx");
        string caCer = Path.Combine(workDir, "ca.cer");

        if (File.Exists(caPfx))
        {
            _ca = new X509Certificate2(caPfx, "mitm", X509KeyStorageFlags.Exportable | X509KeyStorageFlags.PersistKeySet);
            Log("loaded CA: " + _ca.Subject);
        }
        else
        {
            using (var rsa = RSA.Create(2048))
            {
                var req = new CertificateRequest("CN=SeerMitm Root CA", rsa, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
                req.CertificateExtensions.Add(new X509BasicConstraintsExtension(true, false, 0, true));
                req.CertificateExtensions.Add(new X509KeyUsageExtension(
                    X509KeyUsageFlags.KeyCertSign | X509KeyUsageFlags.CrlSign | X509KeyUsageFlags.DigitalSignature, true));
                var cert = req.CreateSelfSigned(DateTimeOffset.Now.AddDays(-1), DateTimeOffset.Now.AddYears(5));
                File.WriteAllBytes(caPfx, cert.Export(X509ContentType.Pfx, "mitm"));
                File.WriteAllBytes(caCer, cert.Export(X509ContentType.Cert));
                _ca = cert;
                Log("created CA: " + cert.Subject);
            }
        }

        // trust CA for current user
        try
        {
            var store = new X509Store(StoreName.Root, StoreLocation.CurrentUser);
            store.Open(OpenFlags.ReadWrite);
            bool found = false;
            foreach (var c in store.Certificates)
                if (c.Thumbprint == _ca.Thumbprint) { found = true; break; }
            if (!found)
            {
                store.Add(new X509Certificate2(_ca.Export(X509ContentType.Cert)));
                Log("CA installed into CurrentUser\\Root store");
            }
            store.Close();
        }
        catch (Exception e) { Log("trust CA failed: " + e.Message); }
    }

    static X509Certificate2 Leaf(string host)
    {
        return _leafs.GetOrAdd(host, h =>
        {
            using (var rsa = RSA.Create(2048))
            {
                var req = new CertificateRequest("CN=" + h, rsa, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
                var san = new SubjectAlternativeNameBuilder();
                san.AddDnsName(h);
                req.CertificateExtensions.Add(san.Build());
                req.CertificateExtensions.Add(new X509BasicConstraintsExtension(false, false, 0, false));
                req.CertificateExtensions.Add(new X509KeyUsageExtension(
                    X509KeyUsageFlags.DigitalSignature | X509KeyUsageFlags.KeyEncipherment, false));
                var serial = new byte[16];
                using (var rng = RandomNumberGenerator.Create()) rng.GetBytes(serial);
                serial[0] = (byte)(serial[0] & 0x7F);
                var cert = req.Create(_ca, DateTimeOffset.Now.AddDays(-1), DateTimeOffset.Now.AddYears(1), serial);
                var withKey = cert.CopyWithPrivateKey(rsa);
                // SChannel 需要私钥持久化，否则报"安全包中没有可用的凭证"
                byte[] pfx = withKey.Export(X509ContentType.Pfx, "mitm");
                return new X509Certificate2(pfx, "mitm",
                    X509KeyStorageFlags.Exportable | X509KeyStorageFlags.PersistKeySet);
            }
        });
    }

    public static void Run(int port)
    {
        var listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start();
        Log("proxy listening on 127.0.0.1:" + port);
        while (true)
        {
            var client = listener.AcceptTcpClient();
            var t = new Thread(() => Handle(client));
            t.IsBackground = true;
            t.Start();
        }
    }

    static string ReadHeaders(Stream s)
    {
        var sb = new StringBuilder();
        int state = 0;
        while (true)
        {
            int b = s.ReadByte();
            if (b < 0) return sb.ToString();
            sb.Append((char)b);
            if (state == 0 && b == 13) state = 1;
            else if (state == 1 && b == 10) state = 2;
            else if (state == 2 && b == 13) state = 3;
            else if (state == 3 && b == 10) return sb.ToString();
            else state = 0;
            if (sb.Length > 65536) return sb.ToString();
        }
    }

    static void Pump(Stream from, Stream to, string host, bool clientToServer)
    {
        var buf = new byte[65536];
        var head = new MemoryStream();
        bool inHead = true;
        try
        {
            while (true)
            {
                int n = from.Read(buf, 0, buf.Length);
                if (n <= 0) break;
                to.Write(buf, 0, n);
                to.Flush();
                if (inHead)
                {
                    head.Write(buf, 0, n);
                    var arr = head.ToArray();
                    int idx = IndexOfHeadEnd(arr);
                    if (idx < 0) { if (arr.Length > 256000) inHead = false; continue; }
                    inHead = false;
                    string headText = Encoding.ASCII.GetString(arr, 0, idx);
                    string first = headText.Split('\n')[0].Trim();
                    int bodyStart = idx + 4;
                    int contentLen = ParseContentLength(headText);
                    int have = arr.Length - bodyStart;
                    if (clientToServer)
                    {
                        if (contentLen > 0 && have >= contentLen)
                            SaveBody(host, "REQ", first, arr, bodyStart, contentLen, headText);
                        else if (contentLen <= 0)
                            SaveBody(host, "REQ", first, arr, bodyStart, Math.Min(have, 512), headText);
                    }
                    else
                    {
                        if (contentLen > 0 && have >= contentLen)
                            SaveBody(host, "RESP", first, arr, bodyStart, contentLen, headText);
                        else if (contentLen <= 0 || contentLen > 200000)
                            SaveBody(host, "RESP", first, arr, bodyStart, Math.Min(have, 8192), headText);
                    }
                }
            }
        }
        catch { }
    }

    static int IndexOfHeadEnd(byte[] a)
    {
        for (int i = 0; i + 3 < a.Length; i++)
            if (a[i] == 13 && a[i + 1] == 10 && a[i + 2] == 13 && a[i + 3] == 10) return i;
        return -1;
    }

    static int ParseContentLength(string head)
    {
        foreach (var line in head.Split('\n'))
        {
            var l = line.Trim();
            if (l.StartsWith("Content-Length:", StringComparison.OrdinalIgnoreCase))
            {
                int v;
                if (int.TryParse(l.Substring(15).Trim(), out v)) return v;
            }
        }
        return -1;
    }

    static void SaveBody(string host, string kind, string firstLine, byte[] arr, int start, int len, string headText)
    {
        try
        {
            string stamp = DateTime.Now.ToString("HHmmssfff");
            string baseName = stamp + "_" + host.Replace('.', '_') + "_" + kind;
            if (len > 0)
            {
                var slice = new byte[len];
                Array.Copy(arr, start, slice, 0, len);
                File.WriteAllBytes(Path.Combine(_bodyDir, baseName + ".bin"), slice);
            }
            if (!string.IsNullOrEmpty(headText))
                File.WriteAllText(Path.Combine(_bodyDir, baseName + ".hdr"), headText, Encoding.UTF8);
            Log(host + " " + kind + " " + firstLine.Substring(0, Math.Min(70, firstLine.Length)) + " len=" + len + " -> " + baseName);
        }
        catch { }
    }

    static bool IsTargetHost(string host)
    {
        // Only decrypt the hosts we actually need (token flow). Everything else
        // is tunneled raw: MITM-ing every host breaks the launcher / game updater.
        if (string.IsNullOrEmpty(host)) return false;
        host = host.ToLowerInvariant();
        return host == "account-co.61.com"
            || host == "newseer.61.com"
            || host.EndsWith(".61.com");
    }

    static void Tunnel(TcpClient client, string host, int port)
    {
        // Raw TCP passthrough: no TLS interception.
        try
        {
            var up = new TcpClient();
            up.Connect(host, port);
            up.NoDelay = true;
            var a = client.GetStream();
            var b = up.GetStream();
            var t = new Thread(() => { try { b.CopyTo(a); } catch { } finally { try { client.Close(); } catch { } } });
            t.IsBackground = true;
            t.Start();
            try { a.CopyTo(b); } catch { }
            try { up.Close(); } catch { }
        }
        catch (Exception e)
        {
            Log("tunnel error " + host + ": " + e.Message);
            try { client.Close(); } catch { }
        }
        finally
        {
            try { client.Close(); } catch { }
        }
    }

    static void Handle(TcpClient client)
    {
        try
        {
            client.NoDelay = true;
            var ns = client.GetStream();
            string head = ReadHeaders(ns);
            if (head.Length == 0) { client.Close(); return; }
            string firstLine = head.Split('\n')[0].Trim();
            if (!firstLine.ToUpper().StartsWith("CONNECT"))
            {
                client.Close(); return;
            }
            string hostPort = firstLine.Split(' ')[1];
            string host = hostPort;
            int port = 443;
            int ci = hostPort.LastIndexOf(':');
            if (ci > 0) { host = hostPort.Substring(0, ci); int.TryParse(hostPort.Substring(ci + 1), out port); }

            var ack = Encoding.ASCII.GetBytes("HTTP/1.1 200 Connection Established\r\n\r\n");
            ns.Write(ack, 0, ack.Length);
            ns.Flush();

            // 只对 61.com 做解密；其它域名原样隧道透传（不插手 TLS）
            if (!IsTargetHost(host))
            {
                Tunnel(client, host, port);
                return;
            }

            X509Certificate2 leaf = Leaf(host);
            var sslServer = new SslStream(ns, false);
            sslServer.AuthenticateAsServer(leaf, false, System.Security.Authentication.SslProtocols.Tls12 | System.Security.Authentication.SslProtocols.Tls11, false);

            var upTcp = new TcpClient();
            upTcp.Connect(host, port);
            upTcp.NoDelay = true;
            var upSsl = new SslStream(upTcp.GetStream(), false, (s, cert, chain, err) => true);
            upSsl.AuthenticateAsClient(host);

            var t = new Thread(() => { Pump(sslServer, upSsl, host, true); try { upSsl.Close(); } catch { } });
            t.IsBackground = true;
            t.Start();
            Pump(upSsl, sslServer, host, false);
            try { sslServer.Close(); } catch { }
            try { client.Close(); } catch { }
        }
        catch (Exception e)
        {
            Log("handle error: " + e.Message);
            try { client.Close(); } catch { }
        }
    }
}
'@

Add-Type -TypeDefinition $code -Language CSharp
[MitmProxy]::Init($WorkDir)
[MitmProxy]::Run($Port)
