using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace R0Browser;

/// <summary>一个按桌面端的读法解析出来的代理地址。</summary>
public sealed class ParsedProxy
{
    /// <summary>构造一个已经解析好的代理地址。</summary>
    public ParsedProxy(string scheme, string host, int port, string username, string password)
    {
        Scheme = scheme;
        Host = host;
        Port = port;
        Username = username;
        Password = password;
    }

    /// <summary>代理协议：<c>http</c>、<c>https</c>、<c>socks5</c> 或 <c>socks5h</c>。</summary>
    public string Scheme { get; }

    /// <summary>代理主机，IPv6 字面量不带方括号。</summary>
    public string Host { get; }

    /// <summary>代理端口。</summary>
    public int Port { get; }

    /// <summary>账号，地址里带的那个只在单独给出的账号缺席时才被采用。</summary>
    public string Username { get; }

    /// <summary>密码，地址里带的那个只在单独给出的密码缺席时才被采用。</summary>
    public string Password { get; }
}

/// <summary>
/// 代理地址与连接目标的解析。
///
/// 读法与桌面客户端一致，所以一个环境里填的代理地址在这里和在桌面上是同一个意思。
/// </summary>
public static class ProxyAddress
{
    /// <summary>代理协议只支持这四种。</summary>
    private static bool IsSupportedScheme(string scheme)
    {
        return scheme == "http" || scheme == "https" || scheme == "socks5" || scheme == "socks5h";
    }

    /// <summary>HTTP 与 HTTPS 是主机名会被规范化的协议。</summary>
    private static bool IsSpecialScheme(string scheme)
    {
        return scheme == "http" || scheme == "https";
    }

    /// <summary>一个协议名以字母开头，后面是字母、数字、<c>+</c>、<c>-</c> 或 <c>.</c>。</summary>
    private static bool IsValidScheme(string scheme)
    {
        if (scheme.Length == 0) return false;
        char first = scheme[0];
        bool firstIsLetter = (first >= 'a' && first <= 'z') || (first >= 'A' && first <= 'Z');
        if (!firstIsLetter) return false;
        foreach (char item in scheme)
        {
            bool ok = (item >= 'a' && item <= 'z') || (item >= 'A' && item <= 'Z') ||
                      (item >= '0' && item <= '9') || item == '+' || item == '-' || item == '.';
            if (!ok) return false;
        }
        return true;
    }

    /// <summary>只有 ASCII 数字才算端口。</summary>
    private static bool IsDigits(string text)
    {
        if (text.Length == 0) return false;
        foreach (char item in text)
        {
            if (item < '0' || item > '9') return false;
        }
        return true;
    }

    /// <summary>
    /// 把权限部分拆成主机与端口，IPv6 字面量可以带方括号。
    /// <paramref name="broken"/> 表示这个权限部分不是一个能被理解的地址。
    /// </summary>
    private static (string Host, string Port) SplitAuthority(string authority, out bool broken)
    {
        broken = false;
        if (authority.StartsWith("[", StringComparison.Ordinal))
        {
            int close = authority.IndexOf(']');
            if (close < 0)
            {
                broken = true;
                return (string.Empty, string.Empty);
            }
            string host = authority.Substring(1, close - 1);
            string tail = authority.Substring(close + 1);
            if (tail.StartsWith(":", StringComparison.Ordinal)) return (host, tail.Substring(1));
            if (tail.Length > 0)
            {
                broken = true;
                return (string.Empty, string.Empty);
            }
            return (host, string.Empty);
        }

        int colon = authority.IndexOf(':');
        if (colon < 0) return (authority, string.Empty);
        string rest = authority.Substring(colon + 1);
        if (rest.IndexOf(':') >= 0)
        {
            broken = true;
            return (string.Empty, string.Empty);
        }
        return (authority.Substring(0, colon), rest);
    }

    /// <summary>按桌面客户端的读法解析一个代理地址。</summary>
    public static ParsedProxy? Parse(string? server, string username = "", string password = "")
    {
        string text = (server ?? string.Empty).Trim();
        if (text.Length == 0) return null;

        string scheme;
        string rest;
        int mark = text.IndexOf("://", StringComparison.Ordinal);
        if (mark < 0)
        {
            scheme = "http";
            rest = text;
        }
        else
        {
            scheme = text.Substring(0, mark);
            rest = text.Substring(mark + 3);
            if (!IsValidScheme(scheme)) throw new ProxyChainException($"无法理解代理地址 {text}");
        }
        scheme = scheme.ToLowerInvariant();

        // 只看权限部分，路径、查询与片段对一个代理地址没有意义。
        string authority = rest;
        int cut = authority.IndexOfAny(new[] { '/', '?', '#' });
        if (cut >= 0) authority = authority.Substring(0, cut);

        // 地址里带的账号密码属于这个代理，单独给出的那个比它优先。
        string inlineUser = string.Empty;
        string inlineSecret = string.Empty;
        int at = authority.LastIndexOf('@');
        if (at >= 0)
        {
            string userinfo = authority.Substring(0, at);
            authority = authority.Substring(at + 1);
            int split = userinfo.IndexOf(':');
            if (split >= 0)
            {
                inlineUser = userinfo.Substring(0, split);
                inlineSecret = userinfo.Substring(split + 1);
            }
            else
            {
                inlineUser = userinfo;
            }
        }

        (string host, string portText) = SplitAuthority(authority, out bool broken);
        if (broken || host.Length == 0) throw new ProxyChainException($"无法理解代理地址 {text}");
        if (portText.Length > 0 &&
            (!IsDigits(portText) || !int.TryParse(portText, out int parsed) || parsed > 65535))
        {
            throw new ProxyChainException($"无法理解代理地址 {text}");
        }

        if (!IsSupportedScheme(scheme)) throw new ProxyChainException("代理协议只支持 HTTP、HTTPS 与 SOCKS5");
        if (portText.Length == 0) throw new ProxyChainException("代理地址缺少端口");

        int port = int.Parse(portText, CultureInfo.InvariantCulture);

        // 写出来的默认端口在地址里等于没写，所以这样的地址同样缺少端口。
        if ((scheme == "http" && port == 80) || (scheme == "https" && port == 443))
        {
            throw new ProxyChainException("代理地址缺少端口");
        }

        if (IsSpecialScheme(scheme)) host = host.ToLowerInvariant();

        return new ParsedProxy(
            scheme,
            host,
            port,
            string.IsNullOrEmpty(username) ? inlineUser : username,
            string.IsNullOrEmpty(password) ? inlineSecret : password);
    }

    /// <summary>取出一个 CONNECT 目标的主机与端口。</summary>
    public static (string Host, int Port) SplitHostPort(string target)
    {
        string text = (target ?? string.Empty).Trim();
        string host;
        string portText;
        if (text.StartsWith("[", StringComparison.Ordinal))
        {
            int close = text.IndexOf(']');
            host = text.Substring(1, (close < 0 ? text.Length : close) - 1);
            string tail = text.Substring(close < 0 ? text.Length : close + 1);
            portText = tail.StartsWith(":", StringComparison.Ordinal) ? tail.Substring(1) : tail;
        }
        else
        {
            int colon = text.LastIndexOf(':');
            host = colon < 0 ? string.Empty : text.Substring(0, colon);
            portText = colon < 0 ? text : text.Substring(colon + 1);
        }

        if (host.Length == 0 || !IsDigits(portText))
        {
            throw new ProxyChainException($"无法理解连接目标 {target}");
        }
        if (!int.TryParse(portText, NumberStyles.None, CultureInfo.InvariantCulture, out int port))
        {
            throw new ProxyChainException($"无法理解连接目标 {target}");
        }
        return (host, port);
    }

    /// <summary>取出一个绝对地址的主机、端口与路径。</summary>
    public static (string Host, int Port, string Path) SplitAbsoluteUrl(string target)
    {
        string text = (target ?? string.Empty).Trim();
        int colon = text.IndexOf(':');
        if (colon <= 0 || !IsValidScheme(text.Substring(0, colon)))
        {
            throw new ProxyChainException($"无法理解请求目标 {target}");
        }
        string scheme = text.Substring(0, colon).ToLowerInvariant();
        string rest = text.Substring(colon + 1);
        if (rest.StartsWith("//", StringComparison.Ordinal))
        {
            rest = rest.Substring(2);
        }
        else if (!IsSpecialScheme(scheme))
        {
            throw new ProxyChainException($"无法理解请求目标 {target}");
        }

        string authority = rest;
        string remainder = string.Empty;
        int cut = authority.IndexOfAny(new[] { '/', '?', '#' });
        if (cut >= 0)
        {
            remainder = authority.Substring(cut);
            authority = authority.Substring(0, cut);
        }

        int at = authority.LastIndexOf('@');
        if (at >= 0) authority = authority.Substring(at + 1);

        (string host, string portText) = SplitAuthority(authority, out bool broken);
        if (broken || host.Length == 0) throw new ProxyChainException($"无法理解请求目标 {target}");

        int port;
        if (portText.Length == 0)
        {
            port = scheme == "https" ? 443 : 80;
        }
        else if (IsDigits(portText) && int.TryParse(portText, out int parsed) && parsed <= 65535)
        {
            port = parsed;
        }
        else
        {
            throw new ProxyChainException($"无法理解请求目标 {target}");
        }

        if (IsSpecialScheme(scheme)) host = host.ToLowerInvariant();

        // 片段不属于请求目标，路径为空时是根。
        string path = remainder;
        int hash = path.IndexOf('#');
        if (hash >= 0) path = path.Substring(0, hash);
        string search = string.Empty;
        int question = path.IndexOf('?');
        if (question >= 0)
        {
            search = path.Substring(question);
            path = path.Substring(0, question);
        }
        if (path.Length == 0) path = "/";
        path += search;

        return (host, port, path);
    }
}

/// <summary>
/// 带读缓冲的连接，可以把一条消息读到它的确切结尾。
///
/// 握手期间带一个期限，握手一结束期限就要撤掉：留着它的话，一个加载得很慢的页面、
/// 两帧之间有停顿的流、以及内核在两次请求之间复用的隧道都会被中途掐断。
/// </summary>
internal sealed class Conn : IDisposable
{
    /// <summary>一次从套接字里读多少字节。</summary>
    public const int ReadChunk = 65_536;

    /// <summary>回应的头部最长多少字节。</summary>
    public const int MaxHeader = 65_536;

    public static readonly byte[] Crlf = { 0x0D, 0x0A };
    public static readonly byte[] HeaderEnd = { 0x0D, 0x0A, 0x0D, 0x0A };

    private readonly TcpClient? _client;
    private readonly Socket? _socket;
    private readonly Stream? _stream;
    private readonly bool _plain;

    private byte[] _buffer = Array.Empty<byte>();
    private int _position;
    private int _end;
    private bool _ended;
    private Exception? _error;

    public Conn(TcpClient client, DateTime? deadline)
    {
        _client = client;
        _socket = client.Client;
        _stream = client.GetStream();
        _plain = true;
        Deadline = deadline;
    }

    public Conn(TcpClient client, Stream secured, DateTime? deadline)
    {
        _client = client;
        _socket = client.Client;
        _stream = secured;
        _plain = false;
        Deadline = deadline;
    }

    /// <summary>握手期限，握手结束后置空。</summary>
    public DateTime? Deadline { get; set; }

    /// <summary>缓冲区里还没被取走的字节数。</summary>
    public int Available => _end - _position;

    /// <summary>把已经读到的字节放回缓冲区，保持先后顺序。</summary>
    public void Append(byte[] data)
    {
        Append(data, 0, data.Length);
    }

    private void Append(byte[] data, int offset, int count)
    {
        if (count <= 0) return;
        if (_position > 0 && _end + count > _buffer.Length) Compact();
        if (_end + count > _buffer.Length)
        {
            int capacity = Math.Max(_buffer.Length * 2, _end + count);
            var grown = new byte[capacity];
            Buffer.BlockCopy(_buffer, 0, grown, 0, _end);
            _buffer = grown;
        }
        Buffer.BlockCopy(data, offset, _buffer, _end, count);
        _end += count;
    }

    private void Compact()
    {
        int available = Available;
        if (_position > 0) Buffer.BlockCopy(_buffer, _position, _buffer, 0, available);
        _position = 0;
        _end = available;
    }

    /// <summary>取走至多 <paramref name="max"/> 个字节。</summary>
    public byte[] Take(int max)
    {
        int count = Math.Min(max, Available);
        var result = new byte[count];
        Buffer.BlockCopy(_buffer, _position, result, 0, count);
        _position += count;
        if (_position == _end)
        {
            _position = 0;
            _end = 0;
        }
        return result;
    }

    /// <summary>在缓冲区里找一段字节，返回相对下标，找不到返回 -1。</summary>
    public int IndexOf(byte[] needle)
    {
        int limit = _end - needle.Length;
        for (int index = _position; index <= limit; index += 1)
        {
            bool hit = true;
            for (int offset = 0; offset < needle.Length; offset += 1)
            {
                if (_buffer[index + offset] == needle[offset]) continue;
                hit = false;
                break;
            }
            if (hit) return index - _position;
        }
        return -1;
    }

    private void Fail()
    {
        if (_error != null) throw new ProxyChainException($"连接出错：{_error.Message}");
        throw new ProxyChainException("连接在回应之前就断了");
    }

    /// <summary>从连接里再读一段进缓冲区，返回读到的字节数，对端关闭时为 0。</summary>
    private async Task<int> FillAsync()
    {
        if (_stream == null) throw new ProxyChainException("连接在回应之前就断了");

        TimeSpan? left = null;
        if (Deadline.HasValue)
        {
            left = Deadline.Value - DateTime.UtcNow;
            if (left.Value <= TimeSpan.Zero)
            {
                Destroy();
                throw new ProxyChainException("代理握手超时");
            }
        }

        var scratch = new byte[ReadChunk];
        int count;
        try
        {
            if (left.HasValue)
            {
                using var timer = new CancellationTokenSource(left.Value);
                try
                {
                    count = await _stream.ReadAsync(scratch, 0, scratch.Length, timer.Token).ConfigureAwait(false);
                }
                catch (OperationCanceledException)
                {
                    Destroy();
                    throw new ProxyChainException("代理握手超时");
                }
            }
            else
            {
                count = await _stream.ReadAsync(scratch, 0, scratch.Length).ConfigureAwait(false);
            }
        }
        catch (ProxyChainException)
        {
            throw;
        }
        catch (Exception exception)
        {
            _error = exception;
            throw new ProxyChainException($"连接出错：{exception.Message}");
        }

        if (count > 0) Append(scratch, 0, count);
        return count;
    }

    /// <summary>
    /// 从连接里再读一段进缓冲区，对端已经关闭时返回 false。
    ///
    /// 缓冲区里已有的字节不会被取走，调用方手里拿到的始终是同一条字节流。
    /// </summary>
    public async Task<bool> ReadMoreAsync()
    {
        if (_error != null) Fail();
        if (_ended) return false;
        int count = await FillAsync().ConfigureAwait(false);
        if (count == 0)
        {
            _ended = true;
            return false;
        }
        return true;
    }

    /// <summary>读至多 <paramref name="max"/> 个字节，连接结束而没有字节时返回 null。</summary>
    public async Task<byte[]?> ReadUpToAsync(int max = ReadChunk)
    {
        for (;;)
        {
            if (Available > 0) return Take(max);
            if (_error != null) Fail();
            if (_ended) return null;
            int count = await FillAsync().ConfigureAwait(false);
            if (count == 0) _ended = true;
        }
    }

    /// <summary>读恰好 <paramref name="count"/> 个字节。</summary>
    public async Task<byte[]> ReadExactAsync(int count)
    {
        while (Available < count)
        {
            if (_error != null) Fail();
            if (_ended) throw new ProxyChainException("连接在回应之前就断了");
            int got = await FillAsync().ConfigureAwait(false);
            if (got == 0) _ended = true;
        }
        return Take(count);
    }

    /// <summary>
    /// 读一条以空行结尾的消息。
    ///
    /// 头部和跟着头部一起到达的字节分开返回，因为套接字会把消息的主体和它的头部
    /// 一并交出来，两部分都不能丢。
    /// </summary>
    public async Task<(byte[] Head, byte[] Tail)> ReadHeaderAsync(byte[]? initial = null)
    {
        if (initial != null) Append(initial);
        while (IndexOf(HeaderEnd) < 0)
        {
            if (!await ReadMoreAsync().ConfigureAwait(false))
            {
                throw new ProxyChainException("连接在回应之前就断了");
            }
            if (Available > MaxHeader) throw new ProxyChainException("回应的头部过长");
        }
        int index = IndexOf(HeaderEnd);
        byte[] head = Take(index + 4);
        byte[] tail = Take(Available);
        return (head, tail);
    }

    public async Task WriteAsync(byte[] data)
    {
        if (_stream == null) throw new ProxyChainException("连接已经关闭");
        await _stream.WriteAsync(data, 0, data.Length).ConfigureAwait(false);
    }

    /// <summary>半关闭写方向，让对端看到这一边已经说完。</summary>
    public void End()
    {
        if (!_plain || _socket == null) return;
        try
        {
            if (_socket.Connected) _socket.Shutdown(SocketShutdown.Send);
        }
        catch
        {
            // 套接字已经不在了。
        }
    }

    public void Destroy()
    {
        try
        {
            _stream?.Dispose();
        }
        catch
        {
            // 连接已经不在了。
        }
        try
        {
            _client?.Dispose();
        }
        catch
        {
            // 连接已经不在了。
        }
    }

    public void Dispose()
    {
        Destroy();
    }
}

/// <summary>
/// 环境内核的链式代理。
///
/// 内核被指向本进程的一个本地代理，这个代理经由预代理去够环境的代理，外面看到的地址
/// 始终是环境代理的地址。预代理只负责把连接带到环境代理那里，所以它不会改变环境看起来
/// 是从哪儿来的。整条链都在启动器里，内核不需要任何新的开关，预代理的账号也不会离开
/// 这台机器。
///
/// 这与桌面客户端跑的是同一条链。
/// </summary>
public sealed class ProxyChain : IDisposable
{
    private const int ConnectTimeoutMs = 30_000;
    private const int BufferSize = 65_536;

    private static readonly Encoding Latin1 = Encoding.Latin1;

    private readonly ParsedProxy _upstream;
    private readonly ParsedProxy? _preproxy;
    private readonly object _sync = new object();
    private readonly HashSet<Conn> _connections = new HashSet<Conn>();
    private readonly HashSet<Conn> _channels = new HashSet<Conn>();

    private TcpListener? _listener;
    private int _port;

    public ProxyChain(
        string upstream,
        string upstreamUsername = "",
        string upstreamPassword = "",
        string preproxy = "",
        string preproxyUsername = "",
        string preproxyPassword = "")
    {
        _upstream = ProxyAddress.Parse(upstream, upstreamUsername, upstreamPassword)!;
        _preproxy = string.IsNullOrWhiteSpace(preproxy)
            ? null
            : ProxyAddress.Parse(preproxy, preproxyUsername, preproxyPassword);
        if (_upstream == null) throw new ProxyChainException("缺少环境代理");
    }

    /// <summary>内核要被指向的地址。</summary>
    public string Address
    {
        get
        {
            if (_listener == null) throw new ProxyChainException("代理链还没有启动");
            return $"127.0.0.1:{_port}";
        }
    }

    /// <summary>在本机的一个空闲端口上听，返回地址。</summary>
    public Task<string> StartAsync(CancellationToken cancellationToken = default)
    {
        if (_listener != null) return Task.FromResult(Address);

        var listener = new TcpListener(IPAddress.Loopback, 0);
        try
        {
            listener.Start();
        }
        catch (Exception exception)
        {
            throw new ProxyChainException($"无法监听本地端口：{exception.Message}", exception);
        }
        _port = ((IPEndPoint)listener.LocalEndpoint).Port;
        _listener = listener;
        _ = AcceptAsync(listener);
        return Task.FromResult(Address);
    }

    /// <summary>关掉这个代理和它还握着的每一条连接。</summary>
    public Task StopAsync()
    {
        StopCore();
        return Task.CompletedTask;
    }

    public void Dispose()
    {
        StopCore();
    }

    private void StopCore()
    {
        TcpListener? listener = _listener;
        _listener = null;
        if (listener != null)
        {
            try
            {
                listener.Stop();
            }
            catch
            {
                // 监听已经关掉了。
            }
        }

        List<Conn> held;
        lock (_sync)
        {
            held = new List<Conn>(_connections);
            held.AddRange(_channels);
            _connections.Clear();
            _channels.Clear();
        }
        foreach (Conn item in held) item.Destroy();
    }

    private Conn Carry(Conn channel)
    {
        lock (_sync)
        {
            _channels.Add(channel);
        }
        return channel;
    }

    private void Release(Conn channel)
    {
        lock (_sync)
        {
            _channels.Remove(channel);
        }
    }

    private async Task AcceptAsync(TcpListener listener)
    {
        try
        {
            for (;;)
            {
                TcpClient client = await listener.AcceptTcpClientAsync().ConfigureAwait(false);
                client.NoDelay = true;
                _ = HandleAsync(client);
            }
        }
        catch
        {
            // 监听被关掉了。
        }
    }

    private async Task HandleAsync(TcpClient client)
    {
        Conn conn = new Conn(client, DateTime.UtcNow.AddMilliseconds(ConnectTimeoutMs));
        lock (_sync)
        {
            _connections.Add(conn);
        }
        try
        {
            (byte[] head, byte[] rest) = await conn.ReadHeaderAsync().ConfigureAwait(false);
            string firstLine = Latin1.GetString(head).Split("\r\n")[0].Trim();
            string[] parts = firstLine.Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
            if (parts.Length < 3) throw new ProxyChainException("请求行不正确");
            string method = parts[0].ToUpperInvariant();
            string target = parts[1];

            // 握手已经结束，从这里起这条连接只承载流量，流量要等多久它就等多久。
            conn.Deadline = null;

            if (method == "CONNECT") await TunnelAsync(conn, target).ConfigureAwait(false);
            else await ForwardAsync(conn, head, rest, target).ConfigureAwait(false);
        }
        catch
        {
            // 一条没能被服务的连接不回答，直接关掉。
        }
        finally
        {
            lock (_sync)
            {
                _connections.Remove(conn);
            }
            conn.Destroy();
        }
    }

    /// <summary>打开一条到某个地址的普通连接。</summary>
    private static async Task<TcpClient> TcpConnectAsync(string host, int port)
    {
        var client = new TcpClient();
        try
        {
            Task connect = client.ConnectAsync(host, port);
            Task finished = await Task.WhenAny(connect, Task.Delay(ConnectTimeoutMs)).ConfigureAwait(false);
            if (finished != connect)
            {
                client.Dispose();
                throw new ProxyChainException($"无法连接到 {host}:{port}（超时）");
            }
            await connect.ConfigureAwait(false);
            client.NoDelay = true;
            return client;
        }
        catch (ProxyChainException)
        {
            throw;
        }
        catch (Exception exception)
        {
            client.Dispose();
            throw new ProxyChainException($"无法连接到 {host}:{port}（{exception.Message}）", exception);
        }
    }

    /// <summary>把一条连接变成到代理的 TLS 连接，代理不是 https 时原样返回。</summary>
    private static async Task<Conn> SecureAsync(TcpClient client, ParsedProxy proxy, DateTime? deadline)
    {
        if (proxy.Scheme != "https") return new Conn(client, deadline);
        try
        {
            var secured = new SslStream(client.GetStream(), false);
            await secured.AuthenticateAsClientAsync(new SslClientAuthenticationOptions
            {
                TargetHost = proxy.Host,
            }).ConfigureAwait(false);
            return new Conn(client, secured, deadline);
        }
        catch (Exception exception)
        {
            client.Dispose();
            throw new ProxyChainException($"无法与代理建立 TLS：{exception.Message}", exception);
        }
    }

    /// <summary>打开一条终点是环境代理的通道。</summary>
    private async Task<Conn> OpenToUpstreamAsync()
    {
        DateTime deadline = DateTime.UtcNow.AddMilliseconds(ConnectTimeoutMs);
        if (_preproxy == null)
        {
            TcpClient direct = await TcpConnectAsync(_upstream.Host, _upstream.Port).ConfigureAwait(false);
            return await SecureAsync(direct, _upstream, deadline).ConfigureAwait(false);
        }

        TcpClient baseClient = await TcpConnectAsync(_preproxy.Host, _preproxy.Port).ConfigureAwait(false);
        Conn conn = await SecureAsync(baseClient, _preproxy, deadline).ConfigureAwait(false);
        if (IsSocks(_preproxy.Scheme))
        {
            return await Socks5ConnectAsync(
                conn, _upstream.Host, _upstream.Port, _preproxy.Username, _preproxy.Password).ConfigureAwait(false);
        }
        return await HttpConnectAsync(
            conn, _upstream.Host, _upstream.Port, _preproxy.Username, _preproxy.Password).ConfigureAwait(false);
    }

    /// <summary>打开一条终点是请求目标的通道。</summary>
    private async Task<Conn> OpenToTargetAsync(string host, int port)
    {
        Conn channel = await OpenToUpstreamAsync().ConfigureAwait(false);
        try
        {
            if (IsSocks(_upstream.Scheme))
            {
                await Socks5ConnectAsync(channel, host, port, _upstream.Username, _upstream.Password)
                    .ConfigureAwait(false);
            }
            else
            {
                await HttpConnectAsync(channel, host, port, _upstream.Username, _upstream.Password)
                    .ConfigureAwait(false);
            }

            // 通道已经完整，从这里起它只承载流量。守着握手的那条期限不能留在它身上：
            // 一个要花时间才回答的页面、一个在两条消息之间等待的流、以及内核在两次请求
            // 之间留着的隧道，都会被它掐断。
            channel.Deadline = null;
            return channel;
        }
        catch
        {
            channel.Destroy();
            throw;
        }
    }

    /// <summary>把内核的一条 CONNECT 请求带到目标。</summary>
    private async Task TunnelAsync(Conn connection, string target)
    {
        (string host, int port) = ProxyAddress.SplitHostPort(target);
        Conn channel = Carry(await OpenToTargetAsync(host, port).ConfigureAwait(false));
        try
        {
            await connection.WriteAsync(Encoding.ASCII.GetBytes("HTTP/1.1 200 Connection established\r\n\r\n"))
                .ConfigureAwait(false);
            Task up = PumpAsync(connection, channel);
            await PumpAsync(channel, connection).ConfigureAwait(false);
            await Task.WhenAny(up, Task.Delay(5000)).ConfigureAwait(false);
        }
        finally
        {
            Release(channel);
            channel.Destroy();
        }
    }

    /// <summary>
    /// 把内核的一条普通请求带到目标。
    ///
    /// 请求走隧道去目标，和一个加密页面走的是同一条路，因为库里的代理往往只肯做隧道。
    /// 一个拒绝给普通页面开隧道的代理，会被再问一次，这次按 HTTP 代理的普通方式问。
    /// </summary>
    private async Task ForwardAsync(Conn connection, byte[] head, byte[] body, string target)
    {
        (string host, int port, string path) = ProxyAddress.SplitAbsoluteUrl(target);
        Conn channel;
        try
        {
            channel = await OpenToTargetAsync(host, port).ConfigureAwait(false);
        }
        catch (Exception exception) when (exception is ProxyChainException)
        {
            Conn fallback = Carry(await OpenToUpstreamAsync().ConfigureAwait(false));
            try
            {
                fallback.Deadline = null;
                await fallback.WriteAsync(Concat(WithProxyAuthorization(head, _upstream), body)).ConfigureAwait(false);
                await RelayResponseAsync(fallback, connection).ConfigureAwait(false);
            }
            finally
            {
                Release(fallback);
                fallback.Destroy();
            }
            return;
        }

        Carry(channel);
        try
        {
            await channel.WriteAsync(Concat(ReplaceRequestLine(head, path), body)).ConfigureAwait(false);
            await RelayResponseAsync(channel, connection).ConfigureAwait(false);
        }
        finally
        {
            Release(channel);
            channel.Destroy();
        }
    }

    private static bool IsSocks(string scheme)
    {
        return scheme == "socks5" || scheme == "socks5h";
    }

    private static byte[] Concat(byte[] first, byte[] second)
    {
        var result = new byte[first.Length + second.Length];
        Buffer.BlockCopy(first, 0, result, 0, first.Length);
        Buffer.BlockCopy(second, 0, result, first.Length, second.Length);
        return result;
    }

    private static bool IsIpLiteral(string host)
    {
        if (host.IndexOf(':') >= 0)
        {
            foreach (char item in host)
            {
                if ("0123456789abcdefABCDEF:.".IndexOf(item) < 0) return false;
            }
            return true;
        }
        string digits = host.Replace(".", string.Empty);
        if (digits.Length == 0) return false;
        foreach (char item in digits)
        {
            if (item < '0' || item > '9') return false;
        }
        return true;
    }

    /// <summary>把一个域名变成 ASCII，失败时返回空。</summary>
    private static string? ToAscii(string host)
    {
        bool ascii = true;
        foreach (char item in host)
        {
            if (item > 127)
            {
                ascii = false;
                break;
            }
        }
        if (ascii) return host.Length == 0 ? null : host.ToLowerInvariant();
        try
        {
            string mapped = new IdnMapping().GetAscii(host);
            return string.IsNullOrEmpty(mapped) ? null : mapped;
        }
        catch (Exception)
        {
            return null;
        }
    }

    /// <summary>把一条连接经 SOCKS5 变成到某个地址的隧道。</summary>
    private static async Task<Conn> Socks5ConnectAsync(
        Conn conn, string host, int port, string username = "", string password = "")
    {
        byte[] methods = string.IsNullOrEmpty(username) ? new byte[] { 0x00 } : new byte[] { 0x00, 0x02 };
        var greeting = new byte[2 + methods.Length];
        greeting[0] = 0x05;
        greeting[1] = (byte)methods.Length;
        Buffer.BlockCopy(methods, 0, greeting, 2, methods.Length);
        await conn.WriteAsync(greeting).ConfigureAwait(false);

        byte[] reply = await conn.ReadExactAsync(2).ConfigureAwait(false);
        if (reply[0] != 5) throw new ProxyChainException("SOCKS5 代理的回应不正确");
        if (reply[1] == 2)
        {
            // 账号密码各自带自己的长度，这是 RFC 1929 要的样子。把 "账号:密码" 塞进一个
            // 字段的话，代理会把它整个当成账号，然后等一个永远不会来的长度。
            byte[] uname = Encoding.UTF8.GetBytes(username);
            byte[] passwd = Encoding.UTF8.GetBytes(password);
            if (uname.Length > 255 || passwd.Length > 255)
            {
                throw new ProxyChainException("SOCKS5 代理的账号或密码过长");
            }
            var offer = new byte[2 + uname.Length + 1 + passwd.Length];
            offer[0] = 0x01;
            offer[1] = (byte)uname.Length;
            Buffer.BlockCopy(uname, 0, offer, 2, uname.Length);
            offer[2 + uname.Length] = (byte)passwd.Length;
            Buffer.BlockCopy(passwd, 0, offer, 3 + uname.Length, passwd.Length);
            await conn.WriteAsync(offer).ConfigureAwait(false);

            byte[] auth = await conn.ReadExactAsync(2).ConfigureAwait(false);
            if (auth[1] != 0) throw new ProxyChainException("SOCKS5 代理拒绝了账号密码");
        }
        else if (reply[1] != 0)
        {
            throw new ProxyChainException("SOCKS5 代理要求了不支持的认证方式");
        }

        string? ascii = IsIpLiteral(host) ? host : ToAscii(host);
        if (string.IsNullOrEmpty(ascii)) throw new ProxyChainException($"无法理解代理目标 {host}");
        byte[] name = Encoding.ASCII.GetBytes(ascii);
        if (name.Length > 255) throw new ProxyChainException("SOCKS5 代理的主机名过长");

        var request = new byte[5 + name.Length + 2];
        request[0] = 0x05;
        request[1] = 0x01;
        request[2] = 0x00;
        request[3] = 0x03;
        request[4] = (byte)name.Length;
        Buffer.BlockCopy(name, 0, request, 5, name.Length);
        request[5 + name.Length] = (byte)((port >> 8) & 0xFF);
        request[6 + name.Length] = (byte)(port & 0xFF);
        await conn.WriteAsync(request).ConfigureAwait(false);

        byte[] answer = await conn.ReadExactAsync(4).ConfigureAwait(false);
        if (answer[1] != 0) throw new ProxyChainException("SOCKS5 代理拒绝了这次连接");
        byte kind = answer[3];
        if (kind == 1)
        {
            await conn.ReadExactAsync(4).ConfigureAwait(false);
        }
        else if (kind == 3)
        {
            byte[] length = await conn.ReadExactAsync(1).ConfigureAwait(false);
            await conn.ReadExactAsync(length[0]).ConfigureAwait(false);
        }
        else if (kind == 4)
        {
            await conn.ReadExactAsync(16).ConfigureAwait(false);
        }
        else
        {
            throw new ProxyChainException("SOCKS5 代理的回应里没有地址");
        }
        await conn.ReadExactAsync(2).ConfigureAwait(false);
        return conn;
    }

    /// <summary>把一条连接经 HTTP 代理变成到某个地址的隧道。</summary>
    private static async Task<Conn> HttpConnectAsync(
        Conn conn, string host, int port, string username = "", string password = "")
    {
        var request = new StringBuilder();
        request.Append($"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n");
        if (!string.IsNullOrEmpty(username))
        {
            string secret = Convert.ToBase64String(Encoding.UTF8.GetBytes($"{username}:{password}"));
            request.Append($"Proxy-Authorization: Basic {secret}\r\n");
        }
        request.Append("Proxy-Connection: Keep-Alive\r\n\r\n");
        await conn.WriteAsync(Encoding.UTF8.GetBytes(request.ToString())).ConfigureAwait(false);

        (byte[] head, _) = await conn.ReadHeaderAsync().ConfigureAwait(false);
        string[] pieces = Latin1.GetString(head).Split("\r\n")[0].Split(' ');
        if (pieces.Length < 2 || pieces[1] != "200")
        {
            string code = pieces.Length >= 2 ? pieces[1] : "未知";
            throw new ProxyChainException($"代理拒绝了这次连接（HTTP {code}）");
        }
        return conn;
    }

    /// <summary>把隧道的一个方向一直拷到它结束。</summary>
    private static async Task PumpAsync(Conn source, Conn destination)
    {
        try
        {
            for (;;)
            {
                byte[]? data = await source.ReadUpToAsync(BufferSize).ConfigureAwait(false);
                if (data == null) break;
                await destination.WriteAsync(data).ConfigureAwait(false);
            }
        }
        catch
        {
            // 隧道在一边结束了。
        }
        finally
        {
            destination.End();
        }
    }

    /// <summary>
    /// 照着 JavaScript 的 <c>Number.parseInt</c> 读一个整数前缀，读不出来时返回 null，
    /// 对应那里的 NaN。
    /// </summary>
    private static double? ParseIntRadix(string text, int radix)
    {
        int index = 0;
        while (index < text.Length && char.IsWhiteSpace(text[index])) index += 1;
        bool negative = false;
        if (index < text.Length && (text[index] == '+' || text[index] == '-'))
        {
            negative = text[index] == '-';
            index += 1;
        }
        if (radix == 16 && index + 1 < text.Length && text[index] == '0' &&
            (text[index + 1] == 'x' || text[index + 1] == 'X'))
        {
            index += 2;
        }
        int start = index;
        double value = 0;
        while (index < text.Length)
        {
            char item = text[index];
            int digit;
            if (item >= '0' && item <= '9') digit = item - '0';
            else if (item >= 'a' && item <= 'z') digit = item - 'a' + 10;
            else if (item >= 'A' && item <= 'Z') digit = item - 'A' + 10;
            else break;
            if (digit >= radix) break;
            value = value * radix + digit;
            index += 1;
        }
        if (index == start) return null;
        return negative ? -value : value;
    }

    /// <summary>搬运一条被分成若干块的回应。</summary>
    private static async Task RelayChunkedAsync(Conn upstream, Conn client, byte[] rest)
    {
        upstream.Append(rest);
        for (;;)
        {
            while (upstream.IndexOf(Conn.Crlf) < 0)
            {
                if (!await upstream.ReadMoreAsync().ConfigureAwait(false))
                {
                    if (upstream.Available > 0)
                    {
                        await client.WriteAsync(upstream.Take(upstream.Available)).ConfigureAwait(false);
                    }
                    return;
                }
            }

            int index = upstream.IndexOf(Conn.Crlf);
            byte[] line = upstream.Take(index);
            upstream.Take(2);
            await client.WriteAsync(Concat(line, Conn.Crlf)).ConfigureAwait(false);

            string text = Latin1.GetString(line).Trim().Split(';')[0];
            if (text.Length == 0) text = "0";
            double? size = ParseIntRadix(text, 16);
            if (size == null) throw new ProxyChainException("无法理解分块长度");
            if (size.Value == 0) break;

            while (upstream.Available < size.Value + 2)
            {
                if (!await upstream.ReadMoreAsync().ConfigureAwait(false))
                {
                    await client.WriteAsync(upstream.Take(upstream.Available)).ConfigureAwait(false);
                    return;
                }
            }
            await client.WriteAsync(upstream.Take((int)(size.Value + 2))).ConfigureAwait(false);
        }

        while (upstream.IndexOf(Conn.HeaderEnd) < 0)
        {
            if (!await upstream.ReadMoreAsync().ConfigureAwait(false)) break;
        }
        await client.WriteAsync(upstream.Take(upstream.Available)).ConfigureAwait(false);
    }

    /// <summary>把代理的回应交给内核，并且把它读到结尾。</summary>
    private static async Task RelayResponseAsync(Conn upstream, Conn client, byte[]? rest = null)
    {
        (byte[] head, byte[] remainder) = await upstream.ReadHeaderAsync(rest).ConfigureAwait(false);
        await client.WriteAsync(head).ConfigureAwait(false);

        double? length = null;
        bool chunked = false;
        foreach (string line in Latin1.GetString(head).ToLowerInvariant().Split("\r\n"))
        {
            if (line.StartsWith("content-length:", StringComparison.Ordinal))
            {
                string[] pieces = line.Split(':');
                string raw = pieces.Length > 1 ? pieces[1].Trim() : string.Empty;
                if (raw.Length == 0) raw = "0";
                length = ParseIntRadix(raw, 10);
            }
            else if (line.Contains("transfer-encoding:") && line.Contains("chunked"))
            {
                chunked = true;
            }
        }

        if (length != null)
        {
            double remaining = length.Value - remainder.Length;
            if (remainder.Length > 0) await client.WriteAsync(remainder).ConfigureAwait(false);
            while (remaining > 0)
            {
                int want = (int)Math.Min(BufferSize, remaining);
                byte[]? data = await upstream.ReadUpToAsync(want).ConfigureAwait(false);
                if (data == null) break;
                await client.WriteAsync(data).ConfigureAwait(false);
                remaining -= data.Length;
            }
        }
        else if (chunked)
        {
            await RelayChunkedAsync(upstream, client, remainder).ConfigureAwait(false);
        }
        else
        {
            if (remainder.Length > 0) await client.WriteAsync(remainder).ConfigureAwait(false);
            for (;;)
            {
                byte[]? data = await upstream.ReadUpToAsync(BufferSize).ConfigureAwait(false);
                if (data == null) break;
                await client.WriteAsync(data).ConfigureAwait(false);
            }
        }
    }

    private static List<string> SplitLines(byte[] head)
    {
        int length = head.Length;
        if (length >= 4 && head[length - 4] == 0x0D && head[length - 3] == 0x0A &&
            head[length - 2] == 0x0D && head[length - 1] == 0x0A)
        {
            length -= 4;
        }
        return new List<string>(Latin1.GetString(head, 0, length).Split("\r\n"));
    }

    private static byte[] JoinLines(List<string> lines)
    {
        return Latin1.GetBytes(string.Join("\r\n", lines) + "\r\n\r\n");
    }

    /// <summary>为一个走隧道的普通请求改写它的请求行。</summary>
    private static byte[] ReplaceRequestLine(byte[] head, string path)
    {
        List<string> lines = SplitLines(head);
        string[] parts = lines[0].Split(' ');
        if (parts.Length >= 3)
        {
            lines[0] = string.Join(" ", new[] { parts[0], path, string.Join(" ", parts, 2, parts.Length - 2) });
        }
        return JoinLines(lines);
    }

    /// <summary>把 HTTP 代理的账号加进一个请求的头部。</summary>
    private static byte[] WithProxyAuthorization(byte[] head, ParsedProxy proxy)
    {
        List<string> lines = SplitLines(head);
        lines.RemoveAll(line => line.ToLowerInvariant().StartsWith("proxy-authorization:", StringComparison.Ordinal));
        if (!string.IsNullOrEmpty(proxy.Username))
        {
            string secret = Convert.ToBase64String(Encoding.UTF8.GetBytes($"{proxy.Username}:{proxy.Password}"));
            lines.Add($"Proxy-Authorization: Basic {secret}");
        }
        return JoinLines(lines);
    }
}
