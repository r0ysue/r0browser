using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Xunit;

namespace R0Browser.Tests;

/// <summary>
/// 代理链的用例，与 JavaScript 那一侧的用例一一对应。
///
/// 全部在 127.0.0.1 上跑，不碰网络。
/// </summary>
public sealed class ProxyChainTests
{
    private static readonly Encoding Latin1 = Encoding.Latin1;

    private static readonly byte[] HeaderEnd = { 0x0D, 0x0A, 0x0D, 0x0A };

    /// <summary>代理地址按桌面端的读法解析。</summary>
    [Fact]
    public void AProxyAddressIsReadTheWayTheDesktopClientReadsIt()
    {
        ParsedProxy? plain = ProxyAddress.Parse("127.0.0.1:1080");
        Assert.NotNull(plain);
        Assert.Equal("http", plain!.Scheme);
        Assert.Equal("127.0.0.1", plain.Host);
        Assert.Equal(1080, plain.Port);
        Assert.Equal(string.Empty, plain.Username);
        Assert.Equal(string.Empty, plain.Password);

        ParsedProxy? socks = ProxyAddress.Parse("socks5://proxy.local:1080", "user", "pass");
        Assert.NotNull(socks);
        Assert.Equal("socks5", socks!.Scheme);
        Assert.Equal("proxy.local", socks.Host);
        Assert.Equal(1080, socks.Port);
        Assert.Equal("user", socks.Username);
        Assert.Equal("pass", socks.Password);

        Assert.Equal("inline", ProxyAddress.Parse("http://inline:secret@proxy.local:8080")!.Username);
        Assert.Equal("other", ProxyAddress.Parse("http://inline:secret@proxy.local:8080", "other")!.Username);
        Assert.Equal("::1", ProxyAddress.Parse("http://[::1]:8080")!.Host);
        Assert.Null(ProxyAddress.Parse(""));
        Assert.Throws<ProxyChainException>(() => { ProxyAddress.Parse("ftp://proxy:21"); });
        Assert.Throws<ProxyChainException>(() => { ProxyAddress.Parse("http://proxy"); });
        Assert.Throws<ProxyChainException>(() => { ProxyAddress.Parse("http://:8080"); });
    }

    /// <summary>CONNECT 目标与绝对地址都能被理解。</summary>
    [Fact]
    public void AConnectTargetAndAnAbsoluteUrlAreUnderstood()
    {
        Assert.Equal(("example.com", 443), ProxyAddress.SplitHostPort("example.com:443"));
        Assert.Equal(("::1", 443), ProxyAddress.SplitHostPort("[::1]:443"));
        Assert.Throws<ProxyChainException>(() => { ProxyAddress.SplitHostPort("example.com"); });
        Assert.Throws<ProxyChainException>(() => { ProxyAddress.SplitHostPort("example.com:https"); });

        (string Host, int Port, string Path) first = ProxyAddress.SplitAbsoluteUrl("http://example.com/a?b=1");
        Assert.Equal("example.com", first.Host);
        Assert.Equal(80, first.Port);
        Assert.Equal("/a?b=1", first.Path);

        (string Host, int Port, string Path) second = ProxyAddress.SplitAbsoluteUrl("https://example.com");
        Assert.Equal("example.com", second.Host);
        Assert.Equal(443, second.Port);
        Assert.Equal("/", second.Path);

        Assert.Throws<ProxyChainException>(() => { ProxyAddress.SplitAbsoluteUrl("/relative"); });
    }

    /// <summary>没有代理的链被拒绝。</summary>
    [Fact]
    public void AChainWithoutAProxyIsRefused()
    {
        Assert.Throws<ProxyChainException>(() => { new ProxyChain(string.Empty); });
    }

    /// <summary>内核经一个带账号的 HTTP 代理到达它的目标。</summary>
    [Fact]
    public async Task TheKernelReachesItsTargetOverAnHttpProxyWithACredential()
    {
        using var echo = new LoopbackServer(EchoHandler);
        using var proxy = new LoopbackServer(HttpProxy("user", "pass"));
        var chain = new ProxyChain($"http://127.0.0.1:{proxy.Port}", "user", "pass");
        string address = await chain.StartAsync();
        try
        {
            using TcpClient client = await ConnectToAsync(address);
            NetworkStream stream = client.GetStream();
            await WriteAsync(stream, $"CONNECT 127.0.0.1:{echo.Port} HTTP/1.1\r\nHost: 127.0.0.1:{echo.Port}\r\n\r\n");
            (string head, _) = await ReadHeaderAsync(stream);
            Assert.Matches("^HTTP/1\\.1 200 Connection established", head);
            await WriteAsync(stream, "ping");
            Assert.Equal("ping", await ReadExactlyAsync(stream, 4));
        }
        finally
        {
            await chain.StopAsync();
            chain.Dispose();
        }
    }

    /// <summary>账号不对时连接被关掉，而不是被开成隧道。</summary>
    [Fact]
    public async Task AWrongCredentialClosesTheConnectionInsteadOfTunnelling()
    {
        using var echo = new LoopbackServer(EchoHandler);
        using var proxy = new LoopbackServer(HttpProxy("user", "pass"));
        var chain = new ProxyChain($"http://127.0.0.1:{proxy.Port}", "user", "wrong");
        string address = await chain.StartAsync();
        try
        {
            using TcpClient client = await ConnectToAsync(address);
            NetworkStream stream = client.GetStream();
            await WriteAsync(stream, $"CONNECT 127.0.0.1:{echo.Port} HTTP/1.1\r\nHost: 127.0.0.1:{echo.Port}\r\n\r\n");
            await Assert.ThrowsAnyAsync<Exception>(async () => { await ReadHeaderAsync(stream); });
        }
        finally
        {
            await chain.StopAsync();
            chain.Dispose();
        }
    }

    /// <summary>内核经一个 SOCKS5 代理到达它的目标。</summary>
    [Fact]
    public async Task TheKernelReachesItsTargetOverASocks5Proxy()
    {
        using var echo = new LoopbackServer(EchoHandler);
        using var proxy = new LoopbackServer(Socks5Server());
        var chain = new ProxyChain($"socks5://127.0.0.1:{proxy.Port}");
        string address = await chain.StartAsync();
        try
        {
            using TcpClient client = await ConnectToAsync(address);
            NetworkStream stream = client.GetStream();
            await WriteAsync(stream, $"CONNECT 127.0.0.1:{echo.Port} HTTP/1.1\r\nHost: 127.0.0.1:{echo.Port}\r\n\r\n");
            (string head, _) = await ReadHeaderAsync(stream);
            Assert.Matches("^HTTP/1\\.1 200", head);
            await WriteAsync(stream, "over-socks");
            Assert.Equal("over-socks", await ReadExactlyAsync(stream, 10));
        }
        finally
        {
            await chain.StopAsync();
            chain.Dispose();
        }
    }

    /// <summary>隧道被拒绝时，一条普通请求退回给代理自己。</summary>
    [Fact]
    public async Task APlainRequestFallsBackToTheProxyWhenATunnelIsRefused()
    {
        using var proxy = new LoopbackServer(PlainProxy());
        var chain = new ProxyChain($"http://127.0.0.1:{proxy.Port}", "user", "pass");
        string address = await chain.StartAsync();
        try
        {
            using TcpClient client = await ConnectToAsync(address);
            NetworkStream stream = client.GetStream();
            await WriteAsync(stream, "GET http://127.0.0.1:1/path?q=1 HTTP/1.1\r\nHost: 127.0.0.1:1\r\n\r\n");
            string answer = await ReadToEndAsync(stream);
            Assert.Matches("^HTTP/1\\.1 200 OK", answer);
            using JsonDocument body = JsonDocument.Parse(answer.Split("\r\n\r\n")[1]);
            Assert.Equal("/path?q=1", body.RootElement.GetProperty("path").GetString());
            Assert.Equal(
                "Basic " + Convert.ToBase64String(Encoding.UTF8.GetBytes("user:pass")),
                body.RootElement.GetProperty("auth").GetString());
        }
        finally
        {
            await chain.StopAsync();
            chain.Dispose();
        }
    }

    /// <summary>链把请求经预代理带到环境的代理。</summary>
    [Fact]
    public async Task TheChainCarriesARequestOverThePreproxyToTheProxy()
    {
        using var echo = new LoopbackServer(EchoHandler);
        using var upstream = new LoopbackServer(HttpProxy("up", "upsecret"));
        using var preproxy = new LoopbackServer(Socks5Server());
        var chain = new ProxyChain(
            $"http://127.0.0.1:{upstream.Port}",
            "up",
            "upsecret",
            $"socks5://127.0.0.1:{preproxy.Port}");
        string address = await chain.StartAsync();
        try
        {
            using TcpClient client = await ConnectToAsync(address);
            NetworkStream stream = client.GetStream();
            await WriteAsync(stream, $"CONNECT 127.0.0.1:{echo.Port} HTTP/1.1\r\nHost: 127.0.0.1:{echo.Port}\r\n\r\n");
            (string head, _) = await ReadHeaderAsync(stream);
            Assert.Matches("^HTTP/1\\.1 200", head);
            await WriteAsync(stream, "two-hops");
            Assert.Equal("two-hops", await ReadExactlyAsync(stream, 8));
        }
        finally
        {
            await chain.StopAsync();
            chain.Dispose();
        }
    }

    /// <summary>一条已经停掉的链不能再被问地址。</summary>
    [Fact]
    public async Task AStoppedChainCannotBeAskedForItsAddress()
    {
        using var proxy = new LoopbackServer(HttpProxy());
        var chain = new ProxyChain("http://127.0.0.1:1");
        string address = await chain.StartAsync();
        Assert.Matches("^127\\.0\\.0\\.1:\\d+$", address);
        await chain.StopAsync();
        Assert.Throws<ProxyChainException>(() => { string ignored = chain.Address; });
        chain.Dispose();
    }

    // —— 下面是用例用到的本机服务 ——

    /// <summary>一个只在本机回环地址上听的服务。</summary>
    private sealed class LoopbackServer : IDisposable
    {
        private readonly TcpListener _listener;
        private readonly Func<TcpClient, Task> _handler;
        private readonly List<TcpClient> _clients = new List<TcpClient>();
        private volatile bool _closed;

        public LoopbackServer(Func<TcpClient, Task> handler)
        {
            _handler = handler;
            _listener = new TcpListener(IPAddress.Loopback, 0);
            _listener.Start();
            Port = ((IPEndPoint)_listener.LocalEndpoint).Port;
            _ = AcceptAsync();
        }

        public int Port { get; }

        private async Task AcceptAsync()
        {
            try
            {
                while (!_closed)
                {
                    TcpClient client = await _listener.AcceptTcpClientAsync().ConfigureAwait(false);
                    client.NoDelay = true;
                    lock (_clients) _clients.Add(client);
                    _ = RunAsync(client);
                }
            }
            catch
            {
                // 服务被关掉了。
            }
        }

        private async Task RunAsync(TcpClient client)
        {
            try
            {
                await _handler(client).ConfigureAwait(false);
            }
            catch
            {
                // 一条没能被服务的连接。
            }
            finally
            {
                lock (_clients) _clients.Remove(client);
                try
                {
                    client.Dispose();
                }
                catch
                {
                    // 连接已经不在了。
                }
            }
        }

        public void Dispose()
        {
            _closed = true;
            try
            {
                _listener.Stop();
            }
            catch
            {
                // 监听已经关掉了。
            }
            List<TcpClient> held;
            lock (_clients)
            {
                held = new List<TcpClient>(_clients);
                _clients.Clear();
            }
            foreach (TcpClient item in held)
            {
                try
                {
                    item.Dispose();
                }
                catch
                {
                    // 连接已经不在了。
                }
            }
        }
    }

    private static async Task<TcpClient> ConnectToAsync(string address)
    {
        string[] parts = address.Split(':');
        var client = new TcpClient();
        await client.ConnectAsync(parts[0], int.Parse(parts[1])).ConfigureAwait(false);
        client.NoDelay = true;
        return client;
    }

    private static int IndexOfBytes(List<byte> haystack, byte[] needle)
    {
        int limit = haystack.Count - needle.Length;
        for (int index = 0; index <= limit; index += 1)
        {
            bool hit = true;
            for (int offset = 0; offset < needle.Length; offset += 1)
            {
                if (haystack[index + offset] == needle[offset]) continue;
                hit = false;
                break;
            }
            if (hit) return index;
        }
        return -1;
    }

    /// <summary>读一条以空行结尾的消息，头部不带那个空行。</summary>
    private static async Task<(string Head, byte[] Tail)> ReadHeaderAsync(NetworkStream stream)
    {
        var buffer = new List<byte>();
        var scratch = new byte[4096];
        for (;;)
        {
            int count = await stream.ReadAsync(scratch, 0, scratch.Length).ConfigureAwait(false);
            if (count == 0) throw new IOException("连接已关闭");
            for (int index = 0; index < count; index += 1) buffer.Add(scratch[index]);
            int found = IndexOfBytes(buffer, HeaderEnd);
            if (found < 0) continue;
            string head = Latin1.GetString(buffer.GetRange(0, found).ToArray());
            byte[] tail = buffer.GetRange(found + 4, buffer.Count - found - 4).ToArray();
            return (head, tail);
        }
    }

    private static async Task<string> ReadToEndAsync(NetworkStream stream)
    {
        var chunks = new List<byte>();
        var scratch = new byte[4096];
        for (;;)
        {
            int count = await stream.ReadAsync(scratch, 0, scratch.Length).ConfigureAwait(false);
            if (count == 0) break;
            for (int index = 0; index < count; index += 1) chunks.Add(scratch[index]);
        }
        return Latin1.GetString(chunks.ToArray());
    }

    private static async Task<string> ReadExactlyAsync(NetworkStream stream, int length)
    {
        var chunks = new List<byte>();
        var scratch = new byte[4096];
        while (chunks.Count < length)
        {
            int count = await stream.ReadAsync(scratch, 0, scratch.Length).ConfigureAwait(false);
            if (count == 0) throw new IOException("连接已关闭");
            for (int index = 0; index < count; index += 1) chunks.Add(scratch[index]);
        }
        return Latin1.GetString(chunks.GetRange(0, length).ToArray());
    }

    private static async Task WriteAsync(NetworkStream stream, string text)
    {
        byte[] data = Latin1.GetBytes(text);
        await stream.WriteAsync(data, 0, data.Length).ConfigureAwait(false);
    }

    private static string? HeaderValue(string[] lines, string name)
    {
        string prefix = name.ToLowerInvariant() + ":";
        foreach (string line in lines)
        {
            if (!line.ToLowerInvariant().StartsWith(prefix, StringComparison.Ordinal)) continue;
            return line.Substring(line.IndexOf(':') + 1).Trim();
        }
        return null;
    }

    /// <summary>把一条连接的一个方向拷到它结束，然后半关闭另一边。</summary>
    private static async Task PumpAsync(TcpClient source, TcpClient destination)
    {
        NetworkStream from = source.GetStream();
        NetworkStream to = destination.GetStream();
        var scratch = new byte[8192];
        try
        {
            for (;;)
            {
                int count = await from.ReadAsync(scratch, 0, scratch.Length).ConfigureAwait(false);
                if (count == 0) break;
                await to.WriteAsync(scratch, 0, count).ConfigureAwait(false);
            }
        }
        catch
        {
            // 隧道在一边结束了。
        }
        finally
        {
            try
            {
                destination.Client.Shutdown(SocketShutdown.Send);
            }
            catch
            {
                // 连接已经不在了。
            }
        }
    }

    /// <summary>写完就关：先半关闭写方向，再把对端剩下的话读完，免得丢数据。</summary>
    private static async Task CloseAsync(TcpClient client)
    {
        try
        {
            client.Client.Shutdown(SocketShutdown.Send);
        }
        catch
        {
            // 连接已经不在了。
        }
        try
        {
            NetworkStream stream = client.GetStream();
            var sink = new byte[4096];
            using var timer = new CancellationTokenSource(2000);
            while (await stream.ReadAsync(sink, 0, sink.Length, timer.Token).ConfigureAwait(false) > 0)
            {
                // 对端的话不留在接收缓冲区里，关闭才不会变成复位。
            }
        }
        catch
        {
            // 对端已经走了。
        }
    }

    private static async Task EchoHandler(TcpClient client)
    {
        NetworkStream stream = client.GetStream();
        var scratch = new byte[8192];
        for (;;)
        {
            int count = await stream.ReadAsync(scratch, 0, scratch.Length).ConfigureAwait(false);
            if (count == 0) break;
            await stream.WriteAsync(scratch, 0, count).ConfigureAwait(false);
        }
        try
        {
            client.Client.Shutdown(SocketShutdown.Send);
        }
        catch
        {
            // 连接已经不在了。
        }
    }

    /// <summary>一个做 CONNECT 隧道并且检查 Basic 账号的 HTTP 代理。</summary>
    private static Func<TcpClient, Task> HttpProxy(string username = "", string password = "")
    {
        return async client =>
        {
            NetworkStream stream = client.GetStream();
            (string head, byte[] rest) = await ReadHeaderAsync(stream);
            string[] lines = head.Split("\r\n");
            string[] first = lines[0].Split(' ');
            string method = first[0];
            string target = first.Length > 1 ? first[1] : string.Empty;
            if (username.Length > 0)
            {
                string expected = "Basic " + Convert.ToBase64String(Encoding.UTF8.GetBytes($"{username}:{password}"));
                if (HeaderValue(lines, "proxy-authorization") != expected)
                {
                    await WriteAsync(stream, "HTTP/1.1 407 Proxy Authentication Required\r\n\r\n");
                    await CloseAsync(client);
                    return;
                }
            }
            if (method != "CONNECT")
            {
                await WriteAsync(stream, "HTTP/1.1 405 Method Not Allowed\r\n\r\n");
                await CloseAsync(client);
                return;
            }

            (string host, int port) = ProxyAddress.SplitHostPort(target);
            var upstream = new TcpClient();
            await upstream.ConnectAsync(host, port).ConfigureAwait(false);
            await WriteAsync(stream, "HTTP/1.1 200 Connection established\r\n\r\n");
            if (rest.Length > 0)
            {
                NetworkStream upstreamStream = upstream.GetStream();
                await upstreamStream.WriteAsync(rest, 0, rest.Length).ConfigureAwait(false);
            }
            await Task.WhenAll(PumpAsync(client, upstream), PumpAsync(upstream, client)).ConfigureAwait(false);
            upstream.Dispose();
        };
    }

    /// <summary>一个不要求认证的 SOCKS5 代理。</summary>
    private static Func<TcpClient, Task> Socks5Server()
    {
        return async client =>
        {
            NetworkStream stream = client.GetStream();
            var buffer = new List<byte>();
            var scratch = new byte[4096];
            int stage = 0;
            for (;;)
            {
                int count = await stream.ReadAsync(scratch, 0, scratch.Length).ConfigureAwait(false);
                if (count == 0) return;
                for (int index = 0; index < count; index += 1) buffer.Add(scratch[index]);

                for (;;)
                {
                    if (stage == 0)
                    {
                        if (buffer.Count < 2) break;
                        int methods = buffer[1];
                        if (buffer.Count < 2 + methods) break;
                        buffer.RemoveRange(0, 2 + methods);
                        byte[] answer = { 0x05, 0x00 };
                        await stream.WriteAsync(answer, 0, answer.Length).ConfigureAwait(false);
                        stage = 1;
                    }
                    else if (stage == 1)
                    {
                        if (buffer.Count < 4) break;
                        int kind = buffer[3];
                        int offset = 4;
                        string host;
                        if (kind == 1)
                        {
                            if (buffer.Count < offset + 4) break;
                            host = $"{buffer[offset]}.{buffer[offset + 1]}.{buffer[offset + 2]}.{buffer[offset + 3]}";
                            offset += 4;
                        }
                        else if (kind == 3)
                        {
                            int length = buffer[offset];
                            if (buffer.Count < offset + 1 + length) break;
                            host = Encoding.ASCII.GetString(buffer.GetRange(offset + 1, length).ToArray());
                            offset += 1 + length;
                        }
                        else
                        {
                            client.Dispose();
                            return;
                        }
                        if (buffer.Count < offset + 2) break;
                        int port = (buffer[offset] << 8) | buffer[offset + 1];
                        buffer.RemoveRange(0, offset + 2);

                        var upstream = new TcpClient();
                        await upstream.ConnectAsync(host, port).ConfigureAwait(false);
                        byte[] reply = { 0x05, 0x00, 0x00, 0x01, 127, 0, 0, 1, 0, 0 };
                        await stream.WriteAsync(reply, 0, reply.Length).ConfigureAwait(false);
                        if (buffer.Count > 0)
                        {
                            byte[] leftover = buffer.ToArray();
                            NetworkStream upstreamStream = upstream.GetStream();
                            await upstreamStream.WriteAsync(leftover, 0, leftover.Length).ConfigureAwait(false);
                        }
                        buffer.Clear();
                        await Task.WhenAll(PumpAsync(client, upstream), PumpAsync(upstream, client)).ConfigureAwait(false);
                        upstream.Dispose();
                        return;
                    }
                    else
                    {
                        return;
                    }
                }
            }
        };
    }

    /// <summary>一个拒绝隧道、只肯服务普通请求的 HTTP 代理。</summary>
    private static Func<TcpClient, Task> PlainProxy()
    {
        return async client =>
        {
            NetworkStream stream = client.GetStream();
            (string head, _) = await ReadHeaderAsync(stream);
            string[] lines = head.Split("\r\n");
            string[] first = lines[0].Split(' ');
            string method = first[0];
            string target = first.Length > 1 ? first[1] : string.Empty;
            if (method == "CONNECT")
            {
                await WriteAsync(stream, "HTTP/1.1 405 Method Not Allowed\r\n\r\n");
                await CloseAsync(client);
                return;
            }

            (_, _, string path) = ProxyAddress.SplitAbsoluteUrl(target);
            string body = JsonSerializer.Serialize(new { path = path, auth = HeaderValue(lines, "proxy-authorization") });
            byte[] payload = Encoding.UTF8.GetBytes(body);
            byte[] answer = Latin1.GetBytes($"HTTP/1.1 200 OK\r\nContent-Length: {payload.Length}\r\n\r\n");
            await stream.WriteAsync(answer, 0, answer.Length).ConfigureAwait(false);
            await stream.WriteAsync(payload, 0, payload.Length).ConfigureAwait(false);
            await CloseAsync(client);
        };
    }
}
