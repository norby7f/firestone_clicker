import sys, os, json, UnityPy
b, out = sys.argv[1:3]
env = UnityPy.load(b)
objs = {}
for obj in env.objects:
    if obj.type.name == 'MonoBehaviour':
        try: objs[obj.path_id] = obj.read_typetree()
        except Exception: pass
roster = next(v for v in objs.values() if v.get('m_Name') == 'HeroRoster')
heroes = []
for ref in roster['unlockOrder']:
    h = objs.get(ref['m_PathID'])
    spells = [objs.get(s['m_PathID'], {}) for s in h.get('spells', [])]
    heroes.append({'name': h['m_Name'], 'heroCode': h.get('heroCode'), 'resourceType': h.get('resourceType'),
                   'spells': [{k: v for k, v in s.items() if k not in ('m_GameObject','m_Script','m_Enabled')} for s in spells]})
json.dump(heroes, open(out, 'w', encoding='utf-8'), indent=1, default=str)
print(json.dumps(heroes[:2], indent=1, default=str)[:3000])
print([ (h['name'], h['resourceType']) for h in heroes])
comp = next((v for v in objs.values() if v.get('m_Name') == 'HeroComposition'), None)
print(json.dumps(comp, default=str)[:1500])
