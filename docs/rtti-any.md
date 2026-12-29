# RTTI and compile-time type information

The layout intrinsics accept a type or an expression, with or without explicit
generic syntax. The expression is type-checked but is never executed.

```vyx
let c = "Hello, World!";
let a = sizeof(c);
let b = sizeof::<>(c);
let size = sizeof::<&str>();
let alignment = alignof(c);
let bits = bitsof::<>(c); // Alias of bitsizeof
```

`sizeof` measures the storage layout, not a string's payload: on x86_64 the
string view `&str` has two machine words (16 bytes). The layout is target ABI
specific. `bitsizeof::<bool>()` is one bit, although its byte storage is nonzero.
`typeid` also accepts all three forms.

`typeof::<T>()`, `typeof(expr)` and `typeof::<>(expr)` return the immutable
compile-time descriptor `TypeInfo<T>`. Its six properties are:

| Property | Type | Meaning |
| --- | --- | --- |
| `typeName` | `&'static str` | Canonical diagnostic type spelling |
| `typeid` | `u128` | Deterministic hash of the canonical ABI spelling |
| `abiName` | `&'static str` | ABI type spelling |
| `typeSize` | `usize` | Storage size in bytes |
| `alignSize` | `usize` | ABI alignment in bytes |
| `bitsSize` | `usize` | Type width in bits |

These are read-only compile-time properties, not dynamically mutable fields
or runtime registry lookups. Existing `getType(expr)`, `Type.of(T)` and
descriptor methods remain available. This descriptor expression is not a type
alias operator in a type annotation.

```vyx
static_assert(typeof::<i32>().typeSize == 4);
static_assert(typeid::<i32>() != typeid::<u32>());
fn convert<T>(value: T) -> i32 {
    if comptime (typeof::<T>().typeid == typeid::<i32>()) {
        return value as i32;
    } else {
        return 0;
    }
}
```

Only the selected compile-time branch is instantiated, including inside a
generic function. Both `if comptime (...)` and `comptime if (...)` work in
statement and value positions. The condition must be a compile-time value.
See [std.any](../stdlib/any/README.md) for safe runtime type erasure rather
than compile-time inspection. `typeid` is a stable 128-bit fingerprint, not
an assertion of collision-free identity. `Any` preserves the full exact
type witness for type-safe unboxing across modules.

Registered runtime members can be found with `Type.of(T).findField(name)`
or `findMethod(name)`. These short-circuit at the first matching member and
compare actual bytes only after validating their length. For large public
member tables, [std.reflect](../stdlib/std/README.md#反射) provides optional
compile-time indexed lookup; existing `Members<T>` ABI and ordering remain
unchanged.