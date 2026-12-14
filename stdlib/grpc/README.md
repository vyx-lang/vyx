# std:grpc

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_grpc.vyx)

除 nghttp2 外，还需准备 [std:network 的原生依赖](../network/README.md)。协议互通由[独立客户端](../../tests/network.py)验证。

在项目中加入 `std:grpc`、`std:network` 和 `std:collections`，提供 nghttp2 开发库。本包通过 [std.http2](../http2/README.md) 使用共享 HTTP/2 会话，负责 gRPC 消息长度、状态尾部和错误消息。请求体和响应体为应用自行编码的 Protobuf 字节，无需手工添加五字节前缀。

```vyx
use std.network;
use std.grpc;
use std.collections;

fn send(body: Vec<u8>) -> Result<GrpcReply,NetError> {
    var tls = TlsConfig::client("ca.pem")?;
    tls.require_h2();
    let stream = tls.connect("localhost", 8443)?;
    var rpc = GrpcConnection::client(stream, "localhost:8443")?;
    return rpc.unary("/demo.Echo/Echo", body);
}

fn echo(call: GrpcCall) -> GrpcReply {
    if (call.path != "/demo.Echo/Echo") {
        return GrpcReply::error(12, "unknown method");
    }
    return GrpcReply { status: 0, message: String::new(), messages: call.messages };
}
fn serve(stream: TcpStream) -> Result<(),NetError> {
    var rpc = GrpcConnection::server(stream)?;
    return rpc.serve_one(echo);
}
```

明文 TCP 使用 HTTP/2 prior knowledge。TLS 客户端和服务端均需在握手前调用 `require_h2()`。每条连接按顺序反复调用 `unary`、`call` 或 `serve_one`，跨连接可以用 `NetworkLoop` 并行。传输错误和协议错误返回 `Err(NetError)`，RPC 状态由 `GrpcReply.status`、`message` 提供。成功的一元调用在 `messages.at(0)` 返回载荷。

`call(path, &messages)` 支持一次请求或响应包含多条消息。当前收齐一侧的所有消息才交给应用处理，不支持边收边回、单连接并发多流、消息压缩和从 .proto 生成类型。每侧最多 65,536 条消息，含长度前缀总计至多 16 MiB，解压后的头部和尾部合计限 64 KiB，空闲连接超时 30 秒。
