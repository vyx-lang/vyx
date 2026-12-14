# std:security

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_security.vyx)

需要 TLS 连接时请使用 [std.network](../network/README.md#tls)。本包提供可直接调用的密码学原语。

项目在 `[dependencies]` 中声明 `security = "std:security"`，目标中添加 `deps = ["security"]`。在需要显式使用 `Vec<u8>` 的模块里，另加 `std:collections` 并导入 `std.collections`。

本包通过 Vyx FFI 调用 OpenSSL 3 的 `libcrypto`。Windows 目标链接 `libcrypto.lib`，使用动态库时需部署对应的 DLL。Linux、Android、macOS 和 FreeBSD 目标链接 `-lcrypto`。库不在默认搜索目录时，可在应用目标的 `link_args` 中添加 `"-L路径"`。交叉编译时须提供目标平台的库。

## 带认证的加密

示例使用 `std:security` 和 `std:collections`。将操作结果保存后再擦除密钥，这样即使加密或解密失败也会执行清理。

```vyx
module security_example;
use std.security;
use std.collections;

fn roundtrip(key: &Vec<u8>) -> Result<bool,CryptoError> {
    let message = bytes("你好，Vyx");
    let context = bytes("example/v1");
    let box = seal(Cipher::Aes256Gcm, key, &message, &context)?;
    let restored = open_sealed(Cipher::Aes256Gcm, key, &box, &context)?;
    return Ok(constant_time_equal(&message, &restored));
}

fn example() -> Result<bool,CryptoError> {
    var key = secure_bytes(32)?;
    let result = roundtrip(&key);
    wipe(&mut key);
    return result;
}

fn main() -> i32 {
    return match example() { case Ok(v) => if (v) { 42 } else { 1 }, default => 1 };
}
```

- `Cipher::Aes256Gcm` 与 `Cipher::ChaCha20Poly1305` 均使用 32 字节密钥。`seal` 生成 12 字节随机 nonce，输出依次为 nonce、等长密文和 16 字节认证标签。算法和附加认证数据由双方另行约定。附加数据参与认证，内容不会放入密文。
- `open_sealed` 仅在认证成功后返回明文。认证失败会擦除暂存的明文并返回 `CryptoError::AuthenticationFailed`。详见 [OpenSSL EVP 的认证加密接口](https://docs.openssl.org/3.0/man3/EVP_EncryptInit/)。
- 协议自行管理 nonce 时可使用 `seal_with_nonce(cipher, &key, &nonce, &message, &aad)` 和 `open_with_nonce(cipher, &key, &nonce, &ciphertext, &aad)`。此格式仅保存密文和标签。**同一密钥下，每次加密必须使用不同的 nonce。** 测试中的固定密钥与 nonce 仅供比对已知结果。

## 摘要、认证码与密钥

| 接口 | 行为 |
| --- | --- |
| `sha256(text)`、`sha256(&data)`、`digest(algorithm, &data)` | 返回原始摘要字节。算法有 `Sha256`、`Sha384`、`Sha512` 和 `Sha3_256` |
| `Hasher::new(algorithm)` | `update(&data)`、`update_str(text)` 可分块混用。`finish()` 消费对象并返回摘要 |
| `hmac(algorithm, &key, &data)`、`hmac_sha256(&key, &data)` | 返回完整 HMAC。用 `verify_hmac(algorithm, &key, &data, &tag)` 校验 |
| `pbkdf2_sha256(&password, &salt, iterations, length)` | 迭代次数必须为正，输出默认 32 字节。密码和盐按字节传递，可含零字节。调用方负责选择独立随机盐和迭代次数 |
| `Ed25519Key::generate()`、`Ed25519Key::from_seed(&seed)` | 创建签名密钥，种子长度为 32 字节。密钥对象离开作用域后释放原生资源 |
| `key.public_key()`、`key.sign(&data)` | 返回 32 字节公钥或 64 字节 Ed25519 签名。用 `verify_ed25519(&public_key, &data, &signature)` 校验 |

校验不匹配返回 `Ok(false)`，参数错误或底层调用失败返回 `Err(CryptoError)`。`secure_bytes(n)` 从 OpenSSL 获取随机字节，失败返回错误。

## 字节和敏感数据

`bytes(text)` 复制 UTF-8 字节。`hex_encode(&data)` 生成小写十六进制，`hex_decode(text)` 接受偶数位大小写十六进制文本。`constant_time_equal(&a, &b)` 在长度相同时通过 `CRYPTO_memcmp` 比较，长度不同直接返回 `false`。

`wipe(&mut data)` 用 `OPENSSL_cleanse` 覆盖向量当前长度内的字节。调用方持有的密码、种子和密钥向量需要自行擦除。此操作不改变长度，也不清理其他副本或已释放的旧分配。

[验收程序](../../tests/stdlib_security.vyx) 覆盖已知结果、空消息、内嵌零字节、篡改和错误参数。CMake 找到 OpenSSL 3 后可运行 `build.security`。
