# std:stb_image · 图像编解码与缩放

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_stb_image.vyx)

在目标中添加 `std:stb_image` 和 `std:collections`，源码导入 `std.image` 与 `std.collections`。[Image](image.vyx) 管理像素和原生分配。以下程序在内存里把一个红色像素编码为 PNG 再解码。

```vyx
module app;
use std.image;
use std.collections;

fn check() -> Result<bool, ImageError> {
    var pixels = Vec<u8>::new();
    pixels.push(255u8);
    pixels.push(0u8);
    pixels.push(0u8);
    pixels.push(255u8);
    let image = Image::from_pixels(1, 1, PixelFormat::Rgba8, pixels)?;
    let png = image.encode(ImageFormat::Png)?;
    let decoded = Image::decode(&png)?;
    return Ok(decoded.width() == 1 && *decoded.pixels().at(0) == 255u8);
}

fn main() -> i32 {
    return match check() { case Ok(yes) => if (yes) { 0 } else { 1 }, case Err(_) => 2 };
}
```

- `from_pixels` 接管按行紧密排列的字节向量。`pixels()` 返回借用。
- `decode` 默认生成 `Rgba8`，也可选 `Gray8`、`GrayAlpha8` 或 `Rgb8`。`resize(width, height, space)` 返回独立图像，默认 `ColorSpace::Srgb`，也可指定 `Linear`。
- `encode` 支持 PNG、JPEG、BMP 和 TGA，JPEG 质量范围 1 到 100，默认 90。文件读写交给 [std:io](../io/README.md)。

版本和来源见 [stb 源码说明](vendor/UPSTREAM.txt)。
