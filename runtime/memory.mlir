// Raw storage primitives for the bootstrap compiler's native host ABI.
// Vyx owns the registry layout, lengths, capacity policy, and bounds checks.
module {
  llvm.mlir.global internal @root() : !llvm.array<3 x ptr> {
    %zero = llvm.mlir.zero : !llvm.array<3 x ptr>
    llvm.return %zero : !llvm.array<3 x ptr>
  }
  func.func @rt_mem_root() -> !llvm.ptr {
    %addr = llvm.mlir.addressof @root : !llvm.ptr
    return %addr : !llvm.ptr
  }

  func.func @rt_mem_null() -> !llvm.ptr {
    %null = llvm.mlir.zero : !llvm.ptr
    return %null : !llvm.ptr
  }

  func.func @rt_mem_is_null(%p: !llvm.ptr) -> i32 {
    %null = llvm.mlir.zero : !llvm.ptr
    %b = llvm.icmp "eq" %p, %null : !llvm.ptr
    %v = arith.extui %b : i1 to i32
    return %v : i32
  }

  func.func @rt_mem_word(%p: !llvm.ptr, %i: i32) -> !llvm.ptr {
    %addr = llvm.getelementptr %p[%i] : (!llvm.ptr, i32) -> !llvm.ptr, !llvm.ptr
    return %addr : !llvm.ptr
  }

  func.func @rt_mem_ptr(%p: !llvm.ptr) -> !llvm.ptr {
    %val = llvm.load %p : !llvm.ptr -> !llvm.ptr
    return %val : !llvm.ptr
  }

  func.func @rt_mem_put_ptr(%p: !llvm.ptr, %v: !llvm.ptr) -> i32 {
    llvm.store %v, %p : !llvm.ptr, !llvm.ptr
    %zero = arith.constant 0 : i32
    return %zero : i32
  }

  func.func @rt_mem_load(%p: !llvm.ptr, %i: i32) -> i32 {
    %addr = llvm.getelementptr %p[%i] : (!llvm.ptr, i32) -> !llvm.ptr, i32
    %val = llvm.load %addr : !llvm.ptr -> i32
    return %val : i32
  }

  func.func @rt_mem_store(%p: !llvm.ptr, %i: i32, %v: i32) -> i32 {
    %addr = llvm.getelementptr %p[%i] : (!llvm.ptr, i32) -> !llvm.ptr, i32
    llvm.store %v, %addr : i32, !llvm.ptr
    %zero = arith.constant 0 : i32
    return %zero : i32
  }

  func.func @rt_mem_at_i32(%p: !llvm.ptr, %i: i32) -> !llvm.ptr {
    %addr = llvm.getelementptr %p[%i] : (!llvm.ptr, i32) -> !llvm.ptr, i32
    return %addr : !llvm.ptr
  }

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
  func.func @rt_byte_addr(%p: !llvm.ptr, %i: i32) -> !llvm.ptr {
    %r = llvm.getelementptr %p[%i] : (!llvm.ptr, i32) -> !llvm.ptr, i8
    return %r : !llvm.ptr
  }
  func.func @rt_byte_store(%p: !llvm.ptr, %i: i32, %v: i8) {
    %r = llvm.getelementptr %p[%i] : (!llvm.ptr, i32) -> !llvm.ptr, i8
    llvm.store %v, %r : i8, !llvm.ptr
    return
  }
}
