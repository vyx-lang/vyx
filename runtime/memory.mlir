// Scalar bit conversions shared by the compiler and the runtime.
module {
  func.func @rt_u64_parts(%lo: i32, %hi: i32) -> i64 {
    %l = arith.extui %lo : i32 to i64
    %h = arith.extui %hi : i32 to i64
    %shift = arith.constant 32 : i64
    %high = arith.shli %h, %shift : i64
    %v = arith.ori %l, %high : i64
    return %v : i64
  }
  func.func @rt_u64_low(%v: i64) -> i32 {
    %lo = arith.trunci %v : i64 to i32
    return %lo : i32
  }
  func.func @rt_u64_high(%v: i64) -> i32 {
    %shift = arith.constant 32 : i64
    %h = arith.shrui %v, %shift : i64
    %hi = arith.trunci %h : i64 to i32
    return %hi : i32
  }
  func.func @rt_bits32(%v: f32) -> i32 {
    %r = arith.bitcast %v : f32 to i32
    return %r : i32
  }
  func.func @rt_float32(%v: i32) -> f32 {
    %r = arith.bitcast %v : i32 to f32
    return %r : f32
  }
  func.func @rt_bits64(%v: f64) -> i64 {
    %r = arith.bitcast %v : f64 to i64
    return %r : i64
  }
  func.func @rt_float64(%v: i64) -> f64 {
    %r = arith.bitcast %v : i64 to f64
    return %r : f64
  }
  func.func @rt_widen_f32(%v: f32) -> f64 {
    %r = arith.extf %v : f32 to f64
    return %r : f64
  }
  func.func @rt_narrow_f64(%v: f64) -> f32 {
    %r = arith.truncf %v : f64 to f32
    return %r : f32
  }
}
