import sys, os, re, UnityPy
root = sys.argv[1]; out = sys.argv[2]
os.makedirs(out, exist_ok=True)
best = {}  # name -> area
n = 0
for dp, dn, fn in os.walk(root):
    for f in fn:
        if not (f.endswith(('.bundle', '.assets'))): continue
        try: env = UnityPy.load(os.path.join(dp, f))
        except Exception: continue
        for obj in env.objects:
            if obj.type.name not in ('Sprite',): continue
            try:
                s = obj.read()
                name = re.sub(r'[^\w\-. ]', '_', s.m_Name).strip() or f"noname_{obj.path_id}"
                img = s.image
                area = img.width * img.height
                if area <= 1 or best.get(name, 0) >= area: continue
                img.save(os.path.join(out, name + ".png"))
                best[name] = area; n += 1
            except Exception as e:
                print("ERR", f, obj.path_id, e, file=sys.stderr)
print("saved", n, "unique", len(best))
