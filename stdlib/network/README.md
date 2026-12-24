# std:network

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_network.vyx)

项目加入 `std:network`，按需加上 `std:collections` 和 `std:tasks`。目标需要 OpenSSL 和 libcurl。Linux 链接 `ssl`、`crypto`、`curl`，Windows 链接 `ws2_32`、`libssl`、`libcrypto`、`libcurl`。支持 Windows Winsock 与 Linux 套接字，主机参数接受 IPv4、IPv6 地址或 DNS 名。DNS 解析是同步的。监听端口 0 由系统分配，用 `local_addr()?.port()` 读取。

```vyx
use std.network;
fn echo(client: TcpStream) -> Result<(),NetError> {
    var socket = client;
    let message = socket.read(4096)?;
    return socket.write_all(&message);
}
fn dispatch(client: TcpStream) -> ConnectionJob {
    return [client]() { echo(client) };
}
fn run() -> Result<(),NetError> {
    let listener = TcpListener::bind("127.0.0.1", 8000)?;
    var jobs = NetworkLoop::new(4, 128)?;
    return jobs.serve(&listener, 100, dispatch);
}
```

`TcpStream::connect(host, port)` 或 `connect_timeout(host, port, ms)` 打开连接。`read(limit)` 返回一段字节，空向量表示 EOF。`read_exact(n)` 提前读到 EOF 会报错。单次读取上限为 16 MiB。`write_str` 接受 UTF-8，`write_all` 接受字节向量。`UdpSocket::bind` 返回数据报套接字，用 `resolve` 取得目的地址，再调用 `send_to`。用 `recv_from` 取得带来源地址的完整数据报，允许空报文。套接字随所有者释放，默认读写超时 30 秒，用 `set_timeout(ms)` 修改。超时可用 `NetError.timeout()` 区分。

同步 API 在 poll 或 WSAPoll 上等待。语言级 async 帧直接使用拥有型非 TLS socket API：`await connect_async(host, port, ms)` 将 DNS 放入独立阻塞池并无栈等待 TCP 连接就绪，`await accept_async(listener, ms)` 交还监听器和已接收连接，`await read_async(stream, limit)` 或 `await read_exact_async(stream, n)` 交还连接和字节，`await write_all_async(stream, bytes)` 交还连接；UDP 对应 `recv_from_async(socket)` 与 `send_to_async(socket, bytes, peer)`。这些 API 将描述符加入当前线程真实的 socket 等待集合，poll/WSAPoll 批量等待整组请求与最近超时，恢复对应堆帧；取消移除 watch、随后释放帧拥有的 socket。其上层同步 DNS、TLS、HTTP、WebSocket 调用链尚不是原生 async API，应显式使用 `spawn_blocking` 隔离潜在阻塞。`NetworkLoop` 用 原生工作窃取线程池并行处理连接。每个作业独占捕获的连接。达到上限后提交方等待可用位置。`serve` 接受指定数量的连接并等待完成，接收或任务失败向调用方返回错误。常驻服务可以自行循环 `accept_timeout` 和 `submit`，用 `reap` 收割完成任务，停止后用 `join` 等待剩余任务。

常驻服务可用 `pool.serve_until(&listener, stop, make, completed)`。监听线程检查 `stop() -> bool`，每接收一个连接就调用 `make(TcpStream) -> ConnectionJob`。达到并发上限时先等待空位。每项作业的结果恰好一次交给监听线程上的 `completed(Result<(),NetError>)`，个别连接断开或握手失败不会中断监听。停止接收或监听器出错后，等待全部已提交作业并交付结果。已接收的长连接依照自己的时限结束。可参考 [TLS 混合协议服务测试](../../tests/stdlib_http2.vyx)。

## TLS

用 `TlsConfig::server("chain.pem", "key.pem")?` 加载证书链和 PEM 私钥，`config.accept(listener.accept()?)?` 得到已握手的 `TcpStream`。客户端用 `TlsConfig::client("")?` 加载 OpenSSL 默认信任路径，或显式提供 CA 文件。用 `config.connect("example.org", 443)?` 连接，或用 `config.wrap(stream, "example.org")?` 给现有连接加密。后者的名字用于验证服务端身份。最低协议版本为 TLS 1.2。调用 `config.require_h2()` 后握手必须协商出 h2。

## HTTP

客户端直接链接 libcurl 7.85 或更高版本，Linux 链接 curl，Windows 链接 libcurl。用 `HttpClient::new()` 创建实例，`headers.add("Accept", "application/json")?` 添加请求头，支持 `get(url)`、`post(url, &bytes)` 和 `request(method, url, &bytes)`。连接超时和传输共用 `timeout_ms`。可在 `ca_file` 指定证书信任文件。只允许 HTTP 和 HTTPS，默认不跟随重定向。在 Vyx 任务内用 libcurl multi 驱动请求。响应状态、头和原始字节分别在 `status`、`headers`、`body`。

服务端用 `serve_http(stream, handler)`，处理函数的类型为 `fn(HttpRequest) -> HttpResponse`。接入 TLS 时先调用 `config.accept(stream)?`。HTTP/1.1 默认复用连接，支持流水线请求，按接收顺序回复。解析器保留当前消息后的字节，正确处理 Content-Length、分块正文、尾部、100 Continue、HEAD 和无正文响应。收到 `Connection: close`、达到请求上限或发生解析错误后关闭。等待下一条请求时连接空闲超时，直接释放连接。

`serve_http_with(stream, &settings, handler)` 使用可配置的 `HttpSettings::new()`。默认每连接至多 1000 次请求，空闲 15 秒，请求头 10 秒，正文 30 秒，单次写超时 30 秒。头部和正文各自使用总时限，部分数据到达不会重置时钟。默认请求头限 32 KiB，正文限 16 MiB。可设 `max_requests = 1` 或 `keep_alive_ms = 0` 禁用复用。单次读取或写入可以直接调用 `HttpRequest::read` 和 `response.send`，后者发送关闭标头。

需要使用 HTTP/2 或在一个 TLS 端口上同时提供 HTTP/1.1 和 HTTP/2 时，加入 [std:http2](../http2/README.md)，在握手前用 `tls.enable_http2()?` 开启协议协商，然后使用 `serve_negotiated` 分派。

## WebSocket

服务端使用 `WebSocket::accept(stream)?` 升级 HTTP/1.1 连接。客户端用 `WebSocket::connect(host, port, "/chat")?` 或将 TLS 流交给 `WebSocket::upgrade(stream, host, port, "/chat")?` 使用 WSS。服务端部署时自行授权访问和选择允许的来源。

`send_text` 和 `send_binary` 发送一条消息。`receive` 自动重组分片、校验 UTF-8、应答 Ping 和关闭帧，返回 `WsMessage::Text(String)`、`Binary(Vec<u8>)` 或 `Close(u16)`。单条消息上限 16 MiB。用 `close(1000)` 发起正常关闭。不协商压缩扩展和子协议。

[std.grpc](../grpc/README.md) 通过独立的 `std:grpc` 包提供 gRPC 调用和服务端处理，按需链接 nghttp2。

## 组合示例

[笔记服务](../../tests/stdlib_service.vyx) 使用 `NetworkLoop` 在本机提供 `POST /notes` 与 `GET /notes`，通过 serde 派生和 `Table<Note>` 读写 SQLite。每个请求单独持有数据库连接。项目依赖 `std:network`、`std:collections`、`std:sqlite`、`std:orm`、`std:serde`。这个测试服务会在当前目录创建 `notes.db`，处理 11 个请求后退出。用 `build.network` 在临时目录中运行完整测试。
