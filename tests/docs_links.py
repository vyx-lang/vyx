"""Check repository Markdown links against Git's case-sensitive file list."""
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SOURCE_PATH = re.compile(
    r"`((?:compiler|bootstrap|tests|stdlib|\.github|tools|cmake|runtime)/[\w/.+-]+\.[A-Za-z0-9]+)`"
)


def scan(path):
    """Handle the ATX headings, inline links and fenced code used in this repo."""
    headings, links, references = set(), [], []
    fence = None
    for number, line in enumerate((ROOT / path).read_text(encoding="utf-8-sig").splitlines(), 1):
        if fence:
            if line.strip() == fence:
                fence = None
            continue
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            fence = marker[1]
            continue
        title = re.match(r"^#{1,6}\s+(.+)", line)
        if title:
            base = re.sub(r"[^\w -]", "", title[1].strip().lower()).replace(" ", "-")
            slug, index = base, 0
            while slug in headings:
                index += 1
                slug = f"{base}-{index}"
            headings.add(slug)
        # A source path may be quoted without a Markdown link, especially in AGENTS.md.
        references.extend((number, path) for path in SOURCE_PATH.findall(line))
        # Lambda syntax and regex examples may contain ]( inside inline code.
        line = re.sub(r"`+[^`]*`+", "code", line)
        for match in re.finditer(r"\[[^\]]*\]\(([^)\s]+)\)", line):
            link = urlsplit(match[1])
            if not link.scheme and not link.netloc:
                links.append((number, match[1], unquote(link.path), unquote(link.fragment)))
    if fence:
        raise ValueError(f"{path}: unclosed code fence")
    return headings, links, references


def main():
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    files = set(tracked.decode("utf-8").split("\0")) - {""}
    paths = files | {str(p) for f in files for p in PurePosixPath(f).parents}
    docs = {f: scan(f) for f in sorted(files) if f.endswith(".md") and "/vendor/" not in f}
    failures, count = [], 0
    for source, (_, links, references) in docs.items():
        for number, path in references:
            relative = posixpath.normpath(posixpath.join(posixpath.dirname(source), path))
            if not any(p in files and (ROOT / p).is_file() for p in (path, relative)):
                failures.append(f"{source}:{number}: missing source {path}")
        for number, raw, path, fragment in links:
            count += 1
            dest = posixpath.normpath(posixpath.join(posixpath.dirname(source), path)) if path else source
            if dest not in paths or not (ROOT / dest).exists():
                failures.append(f"{source}:{number}: missing path {raw}")
            elif fragment and dest in docs and fragment not in docs[dest][0]:
                failures.append(f"{source}:{number}: missing heading {raw}")

    packages = {p.split("/")[1] for p in files if re.fullmatch(r"stdlib/[^/]+/Vyx\.toml", p)}
    inventory = (ROOT / "stdlib/README.md").read_text(encoding="utf-8")
    for name in sorted(packages):
        for ref in (f"[`std:{name}`]({name}/README.md)", f"]({name}/Vyx.toml)"):
            if ref not in inventory:
                failures.append(f"stdlib/README.md: missing {ref}")
    if failures:
        raise SystemExit("\n".join(failures))
    print(f"Checked {len(docs)} Markdown files, {count} local links and {len(packages)} SDK packages.")


if __name__ == "__main__":
    main()
