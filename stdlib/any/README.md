# std.any

Declare `any = "std:any"` under `[dependencies]` in Vyx.toml and add
`"any"` to the target's `deps`. Import with `use std.any;`.

```vyx
let box = 42i32 as Any;
let n = box as i32;             // consumes box; exact checked type
let text = "Hello, World!" as Any;
let value = text as String;     // string view was copied into owned String

var x = Any::new(10i32);
let same = x.is::<i32>();        // true
let maybe = x.get::<i32>();      // Option<&i32>, borrows x
// Once the loan ends, x can be moved.
let result = x.try_into::<u32>(); // Err(Any) keeps the original owner
```

`Any::new(value)`, `Any::from(value)`, and `value as Any` own the
concrete value. `Any::from_str` (or a string view constructor/cast) copies UTF-8
into an owned String. `as_str()` can borrow that payload. `get<T>()` and
`get_mut<T>()` borrow the exact stored type; `try_into<T>()` transfers
the original owner back on mismatch. `into<T>()` and `as T` consume the
owner and trap on a mismatch. No numeric coercion or reinterpretation is
implicit on unboxing.

Primitive scalars, String, and aggregates containing only eligible owned
values are supported, with their original destruction routines. Borrowed
references/slices, raw/typed pointers, callables and opaque native resources
are rejected by the ownership contract rather than erasing their lifetime.
The owner is move-only and not transferable via a generic Send/Sync promise.
It uses a single payload allocation and immutable per-concrete-type metadata.
A candidate must match the type identity, complete ABI spelling and
canonical type name, size and alignment; only then is typed access allowed.
A different 128-bit type ID is rejected immediately. After the layout and
both text lengths agree, identical immutable ABI/name byte-span addresses
are exact witnesses. Separately compiled modules can use different addresses;
those cases use exact byte comparisons, including optimized builds. No
local-static initialization of a candidate is necessary. Hash collisions
cannot authorize a reinterpretation of a different owned payload.
This is not a foreign ABI/ODR compatibility check for independently built
incompatible code.

See [compile-time type information](../../docs/rtti-any.md) for `typeof`
and the layout intrinsics.