import sys, os, json, UnityPy
from collections import Counter
root = sys.argv[1]; out = sys.argv[2]
files = []
for dp, dn, fn in os.walk(root):
    for f in fn:
        if f.endswith(('.bundle', '.assets')) or f.startswith('level') and '.' not in f:
            files.append(os.path.join(dp, f))
rows = []; types = Counter()
for p in files:
    try:
        env = UnityPy.load(p)
    except Exception as e:
        print("ERR", p, e, file=sys.stderr); continue
    for obj in env.objects:
        t = obj.type.name; types[t] += 1
        if t in ('Texture2D', 'Sprite', 'TextAsset', 'MonoBehaviour', 'AudioClip', 'Font'):
            try:
                name = obj.peek_name() if hasattr(obj, 'peek_name') else None
                if name is None:
                    name = obj.read().m_Name
            except Exception as e:
                name = f"<err {e}>"
            rows.append((t, name, os.path.basename(p), obj.path_id))
with open(out, 'w', encoding='utf-8') as f:
    for r in rows: f.write("\t".join(map(str, r)) + "\n")
print(types.most_common())
