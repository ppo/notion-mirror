"""Answer the “To verify” items of the specs with the content of `.sandbox/.raw/`.

Prints only counts and structure: letters and digits are replaced by `x`.

    python3 _lab-book/check-raw.py
"""

import json
import re
from collections import Counter
from pathlib import Path

RAW_DIR = Path(__file__).parents[1] / ".sandbox" / ".raw"
SAMPLES = 4

FENCE = re.compile(r"^[ \t]*(`{3,})[^\n]*\n.*?^[ \t]*\1`*[ \t]*$", re.M | re.S)
INLINE = re.compile(r"`[^`\n]+`")
TAG = re.compile(r"(?<!\\)</?([a-zA-Z][\w-]*)\b([^<>]*)>")
ID = r"[0-9a-f]{8}-?(?:[0-9a-f]{4}-?){3}[0-9a-f]{12}"


def mask(text: str) -> str:
    """Keep the tags, the names of their attributes and the punctuation."""
    parts = re.split(r"(</?[a-zA-Z][\w-]*[^<>]*>)", text)
    masked = []
    for part in parts:
        if part.startswith("<") and TAG.match(part):
            masked.append(re.sub(r'"([^"]*)"', lambda m: f'"{mask_value(m[1])}"', part))
        else:
            masked.append(re.sub(r"[^\W_]", "x", part))
    return "".join(masked)[:150]


def mask_value(value: str) -> str:
    if re.fullmatch(r"[a-z]+[0-9]?(_bg|_background)?|true|false|\d+", value):
        return value
    value = re.sub(ID, "<ID>", value)
    host = re.match(r"https?://[^/]+", value)
    rest = re.sub(r"[^\W_]", "x", value[host.end() :].replace("<ID>", "\0")) if host else "…"
    known = host and re.search(r"notion|amazonaws", host[0])
    return (host[0] if known else "https://…" if host else "") + rest.replace("\0", "<ID>")[:60]


def main() -> None:
    entries = [
        json.loads(path.read_text("utf-8"))
        for path in RAW_DIR.glob("*.json")
        if path.name != "emojis.json"
    ]
    by_id = {entry["id"]: entry for entry in entries}
    print("ENTRIES", dict(Counter(entry["kind"] for entry in entries)))

    tags: Counter[str] = Counter()
    attributes: dict[str, Counter[str]] = {}
    alts: Counter[str] = Counter()
    samples: dict[str, list[str]] = {}
    title_first = 0
    texts = {}
    for entry in entries:
        if "markdown" not in entry:
            continue
        text = INLINE.sub("", FENCE.sub("", entry["markdown"]))
        texts[entry["id"]] = text
        lines = text.split("\n")
        title = next(
            (
                "".join(t["plain_text"] for t in prop["title"])
                for prop in entry["page"]["properties"].values()
                if prop["type"] == "title"
            ),
            "",
        )
        title_first += bool(title) and lines[0].strip("# ") == title
        for name, attrs in TAG.findall(text):
            tags[name] += 1
            names = re.findall(r'([\w-]+)="', attrs)
            attributes.setdefault(name, Counter()).update(names)
        for number, line in enumerate(lines):
            for name in {match[0] for match in TAG.findall(line)}:
                if len(samples.setdefault(name, [])) < SAMPLES:
                    samples[name].append(" ⏎ ".join(mask(x) for x in lines[number : number + 3]))
            if "<unknown" in line:
                alts.update(re.findall(r'<unknown[^>]*?alt="([^"]*)"', line) or ["(no alt)"])

    print("\nPAGES WHOSE CONTENT STARTS WITH THE TITLE", title_first, "of", len(texts))
    print("\nPLAIN HEADINGS", sum(len(re.findall(r"^\s*#{1,4} ", t, re.M)) for t in texts.values()))
    print("\nTAGS")
    for name, count in tags.most_common():
        print(f"  {count:6} {name:24} {dict(attributes[name])}")
    print("\nUNKNOWN BLOCKS LEFT", dict(alts))
    print("\nSAMPLES")
    for name, lines in samples.items():
        print(f"  {name}")
        for line in lines:
            print(f"    {line}")

    databases = {}
    for entry in entries:
        if entry["kind"] == "database":
            databases[entry["database"]["id"].replace("-", "")] = "database ID"
            databases[entry["id"]] = "data source ID"
    targets: Counter[str] = Counter()
    for text in texts.values():
        for name, url in re.findall(r'<(database|mention)\b[^>]*?\burl="([^"]*)"', text):
            for found in re.findall(ID, url.split("?")[0])[-1:]:
                item_id = found.replace("-", "")
                kind = databases.get(item_id) or ("page" if item_id in by_id else "not mirrored")
                targets[f"{name} → {kind}"] += 1
        for url in re.findall(r"\]\(<?(https?://[^)>\s]*notion\.[^)>\s]*)", text):
            for found in re.findall(ID, url.split("?")[0].split("#")[0])[-1:]:
                item_id = found.replace("-", "")
                kind = databases.get(item_id) or ("page" if item_id in by_id else "not mirrored")
                targets[f"link → {kind}"] += 1
    print("\nTARGETS OF MENTIONS AND LINKS")
    for target, count in targets.most_common():
        print(f"  {count:6} {target}")

    # A host that the tool doesn't know is treated as external: its files aren't downloaded.
    hosts = Counter(
        host
        for entry in entries
        for host in re.findall(r"https?://([^/\s\"'<>()]+)", json.dumps(entry))
        if re.search(r"notion|amazonaws", host)
    )
    print("\nHOSTS OF NOTION AND AMAZON")
    for host, count in hosts.most_common():
        print(f"  {count:6} {host}")

    print("\nPAGES")
    pages = [entry["page"] for entry in entries if "page" in entry]
    print("  Archived:", sum(bool(page.get("is_archived")) for page in pages))
    print("  Parents:", dict(Counter(page["parent"]["type"] for page in pages)))
    print("  Icons:", dict(Counter((page["icon"] or {}).get("type", "none") for page in pages)))
    print("  Covers:", dict(Counter((page["cover"] or {}).get("type", "none") for page in pages)))
    print("  Parent not in the mirror:", sum(
        bool(entry["parent_item"]) and entry["parent_item"] not in by_id for entry in entries
    ))
    types = Counter(prop["type"] for page in pages for prop in page["properties"].values())
    print("  Properties:", dict(types.most_common()))

    print("\nDATABASES")
    for entry in entries:
        if entry["kind"] == "database":
            view = entry["view"] or {}
            configuration = view.get("configuration") or {}
            missing = [row for row in entry["rows"] if row not in by_id]
            print(
                f"  {len(entry['rows']):5} rows, {len(entry['data_source']['properties']):3} properties,"
                f" view: {view.get('type')}, sorts: {len(view.get('sorts') or [])},"
                f" columns: {len(configuration.get('properties') or [])},"
                f" sources: {len(entry['database']['data_sources'])}, missing rows: {len(missing)},"
                f" view keys: {sorted(configuration)}"
            )


if __name__ == "__main__":
    main()
