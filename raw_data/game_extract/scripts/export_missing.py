import sys, os, re, UnityPy
root, out, missf = sys.argv[1:4]
missing = set(open(missf, encoding='utf-8').read().split('\n')) - {''}
paths = []
for dp, dn, fn in os.walk(root):
    for f in fn:
        if f.endswith(('.bundle', '.assets')): paths.append(os.path.join(dp, f))
env = UnityPy.load(*paths)
ok = 0; errs = {}
for obj in env.objects:
    if obj.type.name != 'Sprite': continue
    try: name = obj.peek_name()
    except Exception: continue
    name = re.sub(r'[^\w\-. ]', '_', name).strip()
    if name not in missing: continue
    try:
        img = obj.read().image
        img.save(os.path.join(out, name + ".png")); ok += 1; missing.discard(name)
    except Exception as e:
        errs[name] = str(e)
print("ok", ok, "still missing", len(missing))
for k, v in list(errs.items())[:10]: print(k, v)
