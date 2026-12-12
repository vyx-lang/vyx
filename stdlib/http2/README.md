# std.http2

在项目的依赖和目标中加入 `std:http2` 和 `std:network`。HTTP/2 和 gRPC 共享 nghttp2 的帧处理、HPACK、流控和会话回调。HTTP/1.1 用户可以只链接 `std:network`。

```vyx
use std.network;
use std.http2;

fn route(req: HttpRequest) -> HttpResponse {
    if (req.target == "/health") { return HttpResponse::text(200,"ok"); }
    return HttpResponse::text(404,"not found");
}

fn https(client: TcpStream) -> Result<(),NetError> {
    var tls = TlsConfig::server("chain.pem","key.pem")?;
    tls.enable_http2()?;
    let stream = tls.accept(client)?;
    var settings = Http2Settings::new();
    settings.max_streams = 32;
    settings.http.max_requests = 1000;
    return serve_negotiated(stream,settings,route);
}
```

在握手前调用 `enable_http2()`，ALPN 优先选择 h2，也接受 HTTP/1.1。未提供 ALPN 的客户端走 HTTP/1.1。只允许 h2 时调用 `require_h2()`。明文 HTTP/2 端口用 `serve_http2` 或 `serve_http2_with`，客户端须直接发送 HTTP/2 连接前言，不支持从 HTTP/1.1 Upgrade 切换协议。

HTTP/2 和 HTTP/1.1 使用相同的 `HttpRequest` 和 `HttpResponse`。请求方法、路径和 Host 来自对应的伪头。协议层负责响应状态、正文长度和结束标记。不要在处理函数里设置 Connection、Upgrade、Transfer-Encoding 或 Content-Length。HEAD、204、205、304 均不发正文。

单连接默认最多 32 条并发流，收发正文的合计缓存限 32 MiB。每条流有独立的头部和正文时限。超限或超时重置对应流。达到请求数上限后停止接收新流，完成已接收的响应后发送 GOAWAY。缓冲上限不包含应用自己分配的对象、协议库内部存储及向量预留容量。

`Http2Connection::server(socket, settings)` 可用于自定义协议处理。`next_request()` 返回已收齐的请求、流编号和尾部字段。`respond(id, response, trailers)` 提交响应并输出当前窗口允许的数据。只要继续调用 `next_request`，其他流和窗口更新就能继续推进。要等某条响应写完可用 `finish(id)`。`drain()` 停止接收新流。客户端使用 `Http2Connection::client(stream, authority)` 和 `request(req)` 顺序复用一条连接。

`build.network` 使用 Python h2 作为独立对端，覆盖 TLS 和明文传输、多流交错、流控、超时、取消、尾部字段和 GOAWAY。
