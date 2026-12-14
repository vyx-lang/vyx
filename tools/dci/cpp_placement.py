"""Track completed placement new expressions in a producer-only Clang overlay.

The current call owns the final storage. After any constructor succeeds, match
its actual address and type against that call's slots, independently of the
spelling of the pointer or the function in which the construction occurred.
"""
from collections import Counter
import json
from pathlib import Path

try:
    from .cpp_placement_ast import PlacementIndex
except ImportError:
    from cpp_placement_ast import PlacementIndex


class Placement:
    def __init__(self, namespace, sources):
        self.namespace = "dci_place_" + namespace
        self.paths = [Path(path).resolve(strict=True) for path in sources]
        if len(set(self.paths)) != len(self.paths):
            raise ValueError("duplicate --placement-source")
        self.methods = set()

    def declaration(self):
        # One stack per contract. Link every listed object, including files
        # that contain only helpers, against this exact overlay.
        anchors = "\n".join(f"extern const unsigned char unit_{i};" for i in range(1, len(self.paths)))
        return f"""namespace {self.namespace} {{
{anchors}
template<class T> inline unsigned char type_key;
struct slot {{
    void* address;
    bool* live;
    const void* type;
    void (*destroy)(void*) noexcept;
    slot* previous = nullptr;
}};
template<class T> slot bind(T* p, bool& live) noexcept {{
    return {{p, &live, &type_key<T>, [](void* obj) noexcept {{ static_cast<T*>(obj)->~T(); }}}};
}}
struct frame {{ slot* items; unsigned count; slot* last = nullptr; }};
extern thread_local frame* current;
struct scope {{
    frame active;
    frame* saved;
    template<unsigned N> explicit scope(slot (&items)[N]) noexcept
        : active{{items, N}}, saved(current) {{ current = &active; }}
    void publish() noexcept {{ active.last = nullptr; }}
    ~scope() {{
        current = saved;
        // Roll back in reverse completion order. The owning allocations
        // remain guarded and will subsequently free the now-empty slots.
        while (slot* s = active.last) {{
            active.last = s->previous;
            *s->live = false;
            s->destroy(s->address);
        }}
    }}
}};
}}"""

    def observe(self, owner, method, names):
        self.methods.add(owner.lstrip(":") + "::" + method)
        ns = self.namespace
        entries = ", ".join(f"{ns}::bind({name}, dci_out_{name}->live)" for name in names)
        checks = [f"if (!{ns}::unit_{i}) return -5;" for i in range(1, len(self.paths))]
        return [*checks, f"{ns}::slot dci_items[] = {{{entries}}};",
                f"{ns}::scope dci_observer(dci_items);"]

    def instrumentation(self, index):
        definition = (f"const unsigned char unit_{index} = 1;" if index
                      else "thread_local frame* current = nullptr;")
        return self.declaration() + f"""
namespace {self.namespace} {{
{definition}
template<class T> constexpr T* constructed(T* p) noexcept {{
    if (__builtin_is_constant_evaluated() || !current) return p;
    for (unsigned i = 0; i < current->count; ++i) {{
        slot& s = current->items[i];
        if (s.address != p || s.type != &type_key<T> || *s.live) continue;
        *s.live = true;
        s.previous = current->last;
        current->last = &s;
        break;
    }}
    return p;
}}
}}
"""

    def instrument(self, index, data, spans):
        # Nested expressions close before their enclosing placement. Clang
        # indexes preprocessed bytes, so even multiple expansions of the same
        # macro on one line have distinct ranges.
        events = []
        prefix = f"::{self.namespace}::constructed(".encode()
        for start, end in spans:
            if not 0 <= start < end <= len(data):
                raise ValueError("invalid placement source range")
            events.extend(((start, prefix), (end, b")")))
        parts = [self.instrumentation(index).encode()]
        cursor = 0
        for offset, token in sorted(events):
            parts.extend((data[cursor:offset], token))
            cursor = offset
        parts.append(data[cursor:])
        return b"".join(parts)

    def overlay(self, clang, base, run):
        """Only generated files are written. The real sources stay intact."""
        manifest = Path(f"{base}.json").resolve()
        targets = [Path(f"{base}.{i}.cpp").resolve() for i in range(len(self.paths))]
        if set(self.paths).intersection([manifest, *targets]):
            raise ValueError("placement overlay would overwrite a source")
        parser = PlacementIndex(clang[0])
        definitions = Counter()
        sources = []
        for i, path in enumerate(self.paths):
            data = run([*clang, "-E", str(path)], b"")
            methods, spans = parser.scan(path, data, clang[1:])
            definitions.update(methods)
            sources.append((path, self.instrument(i, data, spans), len(spans)))
        for method in sorted(self.methods):
            if definitions[method] != 1:
                raise ValueError(f"out_place requires one definition of {method} in --placement-source")
        if not any(count for _, _, count in sources):
            raise ValueError("no placement new found, include helper translation units with --placement-source")
        roots = []
        for (path, data, _), target in zip(sources, targets):
            target.write_bytes(data)
            roots.append({"type": "file", "name": path.as_posix(), "external-contents": target.as_posix()})
        document = {"version": 0, "use-external-names": False, "roots": roots}
        manifest.write_text(json.dumps(document, indent=2), encoding="utf8")
