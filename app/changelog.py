"""Parse CHANGELOG.md (Keep a Changelog style) for the history page and the 'Was ist neu' splash."""
import html
import re

HEAD = re.compile(r"^## \[(?P<v>[^\]]+)\]\s*[–-]?\s*(?P<d>.*)$")


def _key(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "0"))


def render_md(md: str) -> str:
    """Tiny Markdown subset: ### headings, '- ' bullets, **bold**, [text](url), paragraphs."""
    out, in_list = [], False

    def inline(s):
        s = html.escape(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
        return re.sub(r"\[(.+?)\]\((https?://[^)\s]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', s)

    for line in md.splitlines():
        line = line.rstrip()
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>"); in_list = True
            out.append(f"<li>{inline(line[2:])}</li>")
            continue
        if in_list:
            out.append("</ul>"); in_list = False
        if line.startswith("### "):
            out.append(f"<h4>{inline(line[4:])}</h4>")
        elif line.startswith("# "):
            continue
        elif line:
            out.append(f"<p>{inline(line)}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def parse(md: str) -> list:
    entries, cur = [], None
    for line in md.splitlines():
        m = HEAD.match(line.strip())
        if m:
            cur = {"version": m["v"].strip(), "date": m["d"].strip(), "body": []}
            entries.append(cur)
        elif cur is not None:
            cur["body"].append(line)
    for e in entries:
        e["html"] = render_md("\n".join(e.pop("body")))
    return sorted(entries, key=lambda e: _key(e["version"]), reverse=True)


def newer_than(entries: list, seen) -> list:
    if not seen:
        return entries[:1]
    return [e for e in entries if _key(e["version"]) > _key(seen)]
