"""Canonical, non-escaping relative paths for generated artifact evidence."""
from pathlib import Path
import stat
import tempfile


def artifact_relative_path(path, root):
    """Accept only the selected root spelling or its physical directory.

    macOS tempfile commonly returns /var while the compiler intentionally
    reports /private/var. Resolve both for containment, but do not accept
    a symlink (or Windows reparse point) below either spelling of the root.
    The resulting name is safe to put in a portable relative-path report.
    """
    path = Path(path)
    if not path.is_absolute():
        raise ValueError(f"artifact path is not absolute: {path}")
    root = Path(root).absolute()
    physical_root = root.resolve(strict=True)
    if not physical_root.is_dir():
        raise ValueError(f"artifact root is not a directory: {root}")
    resolved = path.resolve(strict=True)
    relative = resolved.relative_to(physical_root)
    if not relative.parts or not resolved.is_file():
        raise ValueError(f"artifact is not a regular file: {path}")
    for anchor in (root, physical_root):
        try:
            spelling = path.relative_to(anchor)
        except ValueError:
            continue
        current = anchor
        for component in spelling.parts:
            if component in (".", ".."):
                raise ValueError(f"unsafe component in artifact path: {path}")
            current /= component
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode) or (
                getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            ):
                raise ValueError(f"link below artifact root: {current}")
        return relative
    raise ValueError(f"artifact path uses an unrelated root spelling: {path}")


def verify_artifact_report_paths():
    """Test a normal root alias and containment independently of macOS."""
    with tempfile.TemporaryDirectory(prefix="vyx-report-paths-") as folder:
        base = Path(folder).resolve(strict=True)
        root = base / "physical"
        (root / "nested").mkdir(parents=True)
        file = root / "nested" / "record.o"
        file.write_bytes(b"object")
        (base / "placeholder").mkdir()
        lexical = base / "placeholder" / ".." / "physical"
        expected = Path("nested/record.o")
        assert artifact_relative_path(file, lexical) == expected
        assert artifact_relative_path(lexical / expected, lexical) == expected
        outside = base / "outside.o"
        outside.write_bytes(b"outside")

        def rejected(path, selected=root):
            try:
                artifact_relative_path(path, selected)
            except ValueError:
                return
            raise AssertionError(f"accepted escaping or linked artifact path: {path}")

        rejected(outside)
        symlink_alias = base / "alias"
        try:
            symlink_alias.symlink_to(root, target_is_directory=True)
        except (OSError, NotImplementedError):
            print("Artifact path report: lexical root alias and escape refusal PASS (directory links unavailable)")
        else:
            assert artifact_relative_path(file, symlink_alias) == expected
            assert artifact_relative_path(symlink_alias / expected, symlink_alias) == expected
            # A selected root alias is allowed; another alias to that same
            # directory, or any link beneath it, is not an output path.
            rejected(symlink_alias / expected)
            inside_link = root / "inside-link.o"
            outside_link = root / "outside-link.o"
            inside_link.symlink_to(file)
            outside_link.symlink_to(outside)
            rejected(inside_link)
            rejected(outside_link)
            redirected = root / "nested-link"
            redirected.symlink_to(root / "nested", target_is_directory=True)
            rejected(redirected / "record.o")
            print("Artifact path report: real root alias, lexical root alias, escape and descendant link refusal PASS")
