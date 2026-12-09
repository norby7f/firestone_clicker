"""Build input_data/library/firestone_trees.{md,json} from Firestone wiki (fandom) tree pages.

Usage: python -I build_library_trees.py <wiki_dir> <project_dir>
<wiki_dir> holds Firestone_Research_Tree_<1..21|A|B|C>.json (MediaWiki action=parse&prop=wikitext output).
Research icons are taken from input_data/library/ (built by build_input_data.py).
"""
import json
import re
import sys
from pathlib import Path

WIKI, PROJ = Path(sys.argv[1]), Path(sys.argv[2])
LIB = PROJ / "input_data" / "library"
lib_items = json.loads((LIB / "library.json").read_text(encoding="utf-8"))["items"]
LIB_BY_NAME = {it["name"].lower(): it for it in lib_items}

# Wiki still uses older names on some trees; map to the current in-game names (confirmed by the
# shared wiki icon file / identical description, and by the matching game sprite names).
RENAMED = {
    "weaklings": "Weak enemy",          # wiki icon EnemyHealthDecrease.png, game sprite weaklingsx128
    "expose weakness": "Weak boss",     # wiki icon BossHealthDecrease.png, game sprite exposeWeaknessx128
    "trainer skills": "Intense training",  # same description; game sprite trainerSkillx128
    "expeditioner": "Mission planning",    # same effect (map mission duration); game sprite expeditionerx128
    "firestone finder": "Prestigious",     # firestones earned per prestige; game sprite prestigiousx128
}
ORDINAL = re.compile(r"(\d+)(st|nd|rd|th) Column")
URL = "https://firestone-idle-rpg.fandom.com/wiki/"


def parse(code: str) -> dict:
    page = f"Firestone_Research_Tree_{code}"
    w = json.loads((WIKI / f"{page}.json").read_text(encoding="utf-8"))["parse"]["wikitext"]
    table = w.split("== Research Tree ==", 1)[1].split("|}", 1)[0]
    columns: list[dict] = []
    for block in table.split("\n|-\n"):
        m = ORDINAL.search(block)
        if m:
            columns.append({"column": int(m.group(1)), "researches": []})
            continue
        r = re.match(r"\|\[\[File:([^|\]]+)\|[^\]]*\]\]\n\|(.+)\n\|(.+)\n\|(.+)\n\|(.+)", block.strip("\n"))
        if not r:
            continue
        if not columns:  # some pages omit the "1st Column" header
            columns.append({"column": 1, "researches": []})
        wiki_icon, wname, desc, levels, effect = (x.strip() for x in r.groups())
        name = RENAMED.get(wname.lower(), wname)
        li = LIB_BY_NAME.get(name.lower())
        columns[-1]["researches"].append({
            "name": li["name"] if li else name,
            **({"wiki_name": wname} if wname.lower() in RENAMED else {}),
            "description": desc,
            "max_level": int(levels) if levels.isdigit() else levels,
            "effect_at_max": effect.rstrip("*"),
            "additive": effect.endswith("*"),
            "image": li.get("image") if li else None,
            "wiki_icon": wiki_icon,
        })
    reqs = {int(a): f"{b} levels in the previous research(es)"
            for a, b in re.findall(r"Column (\d+) requires (\d+) levels?", w)}
    for c in columns:
        c["unlock_requirement"] = reqs.get(c["column"], "unlocked" if c["column"] == 1 else None)
    dur = {}
    m = re.search(r"== Research Duration ==\n(.+?)\n", w)
    if m:
        dur["summary"] = m.group(1).strip()
    rows = re.findall(r"\|-\n\|(\d+\+?)\n\|([0-9dhms ]+)\n", w.split("== Research Duration ==")[-1]) if m else []
    if rows:
        dur["per_level"] = [{"level": lv, "duration": d.strip()} for lv, d in rows]
    m = re.search(r"The total time required to finish all researches with 2 research slots is ([^.]+)\.", w)
    applies = re.search(r"used for Firestone Research Trees ([\d, .]+)", w)
    return {
        "tree": code,
        "applies_to_trees": applies.group(1).strip(" .,") + ", ..." if applies else code,
        "source": URL + page,
        "columns": columns,
        "research_duration": dur,
        "total_time_2_slots": m.group(1).strip() if m else None,
    }


codes = [str(i) for i in range(1, 22)] + ["A", "B", "C"]
trees = [parse(c) for c in codes]
info = [
    "Firestone research has a timer; two researches can run at once after unlocking the second research slot.",
    "There are 21 fixed trees. After tree 21, trees A, B, C repeat cyclically (A = 22, 25, 28...; "
    "B = 23, 26, 29...; C = 24, 27, 30...), with research duration increasing by 1 hour per tree.",
    "A tree must be fully completed before the next one unlocks. Within a tree, each column unlocks once the "
    "previous column's research(es) have the listed number of levels.",
    "Effects marked additive (*) add flat percentage per level; the others are the total multiplier at max level.",
]
caveat = ("Source: Firestone Idle RPG fandom wiki (community-maintained, fetched 2026-11-20); the game client does "
          "not contain tree layouts (they come from the server). Values may lag behind game updates. Some wiki "
          "pages still use older research names; those were mapped to the current in-game names "
          "(original name kept in `wiki_name`).")

(LIB / "firestone_trees.json").write_text(json.dumps(
    {"title": "Library - Firestone research trees", "info": info, "caveat": caveat,
     "renamed_researches": RENAMED, "trees": trees}, ensure_ascii=False, indent=2), encoding="utf-8")

md = ["# Library - Firestone research trees", ""] + [f"- {p}" for p in info] + ["", f"> {caveat}", ""]
md += ["Renamed researches (wiki name -> game name): "
       + ", ".join(f"{k.title()} -> {v}" for k, v in RENAMED.items()), ""]
for t in trees:
    md.append(f"## Tree {t['tree']}" + (f" (trees {t['applies_to_trees']})" if t["tree"] in "ABC" else ""))
    md.append("")
    md.append("| Col | Unlock | Research | Max lvl | Effect at max | Description | Image |")
    md.append("|---|---|---|---|---|---|---|")
    for c in t["columns"]:
        for i, r in enumerate(c["researches"]):
            unlock = (c["unlock_requirement"] or "") if i == 0 else ""
            eff = r["effect_at_max"] + (" (additive)" if r["additive"] else "")
            name = r["name"] + (f" (wiki: {r['wiki_name']})" if r.get("wiki_name") else "")
            md.append(f"| {c['column']} | {unlock} | {name} | {r['max_level']} | {eff} | {r['description']} | "
                      f"{r['image'] or ''} |")
    md.append("")
    if t["research_duration"].get("summary"):
        md.append(f"Duration: {t['research_duration']['summary']}")
    if t["total_time_2_slots"]:
        md.append(f"Total time with 2 slots: {t['total_time_2_slots']}")
    md.append(f"Source: {t['source']}")
    md.append("")
(LIB / "firestone_trees.md").write_text("\n".join(md), encoding="utf-8")

missing = sorted({r["name"] for t in trees for c in t["columns"] for r in c["researches"] if not r["image"]})
print(f"{len(trees)} trees, {sum(len(c['researches']) for t in trees for c in t['columns'])} research slots; "
      f"no image: {missing or 'none'}")
for t in trees:
    n = [len(c["researches"]) for c in t["columns"]]
    print(t["tree"], "cols", len(n), n, "dur rows", len(t["research_duration"].get("per_level", [])), t["total_time_2_slots"])
