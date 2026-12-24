# std:wasm_runtime

Internal freestanding wasm32 allocator, closure lifetime and prelude hooks shared by `std:tasks` and `std:sync`. This target requires single-threaded bare WebAssembly; applications normally depend on the corresponding serial SDK target rather than importing it directly.
