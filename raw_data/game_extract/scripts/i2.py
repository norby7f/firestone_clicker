import sys, json
from collections import Counter
d = json.load(open(sys.argv[1], encoding="utf-8"))
src = d["mSource"]
print(list(src.keys()))
langs = [l["Name"] for l in src["mLanguages"]]
print(langs)
en = langs.index("English")
terms = {}
for t in src["mTerms"]:
    terms[t["Term"]] = t["Languages"][en]
json.dump(terms, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=0)
print(len(terms))
c = Counter(k.split("/")[0] if "/" in k else k.split("_")[0] for k in terms)
print(c.most_common(150))
