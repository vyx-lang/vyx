"""Read placement expression ranges in a macro-expanded TU via Clang's C index.

Use the libclang shipped alongside the selected Clang driver. Traversing the
index lets us skip the system headers without dumping an entire STL AST to JSON.
"""
import ctypes as C
import os
from pathlib import Path
import re
import shutil
import subprocess


# Stable value types and cursor kinds from clang-c/Index.h.
class Cursor(C.Structure):
    _fields_ = [("kind", C.c_uint), ("xdata", C.c_int), ("data", C.c_void_p * 3)]


class Location(C.Structure):
    _fields_ = [("pointers", C.c_void_p * 2), ("position", C.c_uint)]


class Range(C.Structure):
    _fields_ = [("pointers", C.c_void_p * 2), ("begin", C.c_uint), ("end", C.c_uint)]


class String(C.Structure):
    _fields_ = [("data", C.c_void_p), ("flags", C.c_uint)]


class UnsavedFile(C.Structure):
    _fields_ = [("name", C.c_char_p), ("data", C.c_char_p), ("length", C.c_ulong)]


VISITOR = C.CFUNCTYPE(C.c_uint, Cursor, Cursor, C.c_void_p)
CXX_METHOD, CALL, CXX_NEW, TRANSLATION_UNIT = 21, 103, 134, 350
BREAK, CONTINUE, RECURSE = 0, 1, 2


def library(driver):
    binary = Path(shutil.which(driver) or driver).resolve()
    if os.name == "nt":
        candidates = [binary.with_name("libclang.dll")]
    else:
        candidates = []
        for name in ("libclang.so.1", "libclang.so"):
            candidates.append(binary.parent.parent / "lib" / name)
            path = subprocess.check_output([driver, "-print-file-name=" + name], text=True).strip()
            if Path(path).is_absolute():
                candidates.append(Path(path))
    for path in candidates:
        if path.is_file():
            return C.CDLL(str(path))
    raise ValueError(f"--placement-source requires libclang from the toolchain of {driver}")


class PlacementIndex:
    def __init__(self, driver):
        lib = library(driver)
        ptr, uint = C.c_void_p, C.c_uint

        def bind(name, result, *params):
            fn = getattr(lib, "clang_" + name)
            fn.argtypes, fn.restype = params, result
            return fn

        self.create = bind("createIndex", ptr, C.c_int, C.c_int)
        self.close = bind("disposeIndex", None, ptr)
        self.parse = bind("parseTranslationUnit", ptr, ptr, C.c_char_p, C.POINTER(C.c_char_p),
                          C.c_int, C.POINTER(UnsavedFile), uint, uint)
        self.dispose = bind("disposeTranslationUnit", None, ptr)
        self.root = bind("getTranslationUnitCursor", Cursor, ptr)
        self.visit = bind("visitChildren", uint, Cursor, VISITOR, ptr)
        self.extent = bind("getCursorExtent", Range, Cursor)
        self.start = bind("getRangeStart", Location, Range)
        self.end = bind("getRangeEnd", Location, Range)
        self.location = bind("getFileLocation", None, Location, ptr, ptr, ptr, C.POINTER(uint))
        self.system = bind("Location_isInSystemHeader", C.c_int, Location)
        self.definition = bind("isCursorDefinition", uint, Cursor)
        self.parent = bind("getCursorSemanticParent", Cursor, Cursor)
        self.spelling = bind("getCursorSpelling", String, Cursor)
        self.chars = bind("getCString", C.c_char_p, String)
        self.release = bind("disposeString", None, String)
        self.count = bind("getNumDiagnostics", uint, ptr)
        self.diagnostic = bind("getDiagnostic", ptr, ptr, uint)
        self.severity = bind("getDiagnosticSeverity", uint, ptr)
        self.message = bind("getDiagnosticSpelling", String, ptr)
        self.discard = bind("disposeDiagnostic", None, ptr)

    def text(self, value):
        try:
            return (self.chars(value) or b"").decode("utf8")
        finally:
            self.release(value)

    def qualified(self, node):
        parts = []
        while node.kind != TRANSLATION_UNIT:
            name = self.text(self.spelling(node))
            if not name:
                break
            parts.append(name)
            node = self.parent(node)
        return "::".join(reversed(parts))

    def offset(self, location):
        offset = C.c_uint()
        self.location(location, None, None, None, C.byref(offset))
        return offset.value

    def scan(self, path, data, flags):
        unit = UnsavedFile(str(path).encode(), data, len(data))
        args = [s.encode() for s in [*flags, "-x", "c++-cpp-output"]]
        index = self.create(0, 0)
        tu = None
        try:
            tu = self.parse(index, unit.name, (C.c_char_p * len(args))(*args), len(args), C.byref(unit), 1, 0)
            if not tu:
                raise ValueError(f"cannot index placement source {path}")
            for i in range(self.count(tu)):
                diagnostic = self.diagnostic(tu, i)
                try:
                    if self.severity(diagnostic) >= 3:
                        raise ValueError(f"{path}: {self.text(self.message(diagnostic))}")
                finally:
                    self.discard(diagnostic)
            return self.sites(self.root(tu), data)
        finally:
            if tu:
                self.dispose(tu)
            self.close(index)

    def sites(self, root, data):
        methods, spans, failures = [], set(), []

        @VISITOR
        def visitor(node, parent, context):
            try:
                extent = self.extent(node)
                start = self.start(extent)
                if self.system(start):
                    return CONTINUE
                if node.kind == CXX_METHOD and self.definition(node):
                    methods.append(self.qualified(node))
                if node.kind in (CXX_NEW, CALL):
                    begin, end = self.offset(start), self.offset(self.end(extent))
                    # A qualified construct_at performs the placement inside
                    # a system header, so observe its return in the caller.
                    spelling = (rb"new\s*\(" if node.kind == CXX_NEW
                                else rb"std\s*::\s*construct_at\s*[<(]")
                    if re.match(rb"(?:::\s*)?" + spelling, data[begin:end]):
                        spans.add((begin, end))
                if parent.kind == CXX_NEW:
                    # An array bound is a direct child of the new expression.
                    # A subscript used to select a slot is inside its argument.
                    begin = self.offset(start)
                    while begin and data[begin - 1:begin].isspace():
                        begin -= 1
                    if begin and data[begin - 1] == ord("["):
                        owner = self.extent(parent)
                        span = self.offset(self.start(owner)), self.offset(self.end(owner))
                        if span in spans:
                            raise ValueError("out_place requires single-object placement new")
                return RECURSE
            except Exception as exc:
                # Python exceptions cannot unwind through clang_visitChildren.
                failures.append(exc)
                return BREAK

        self.visit(root, visitor, None)
        if failures:
            raise failures[0]
        return methods, spans
