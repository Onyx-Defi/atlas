"""Turn raw pieces into the Atlas numbers: rarity, trait charts, hidden gems, colour families and the health report.
Writes data/<slug>.json for each collection and data/index.json for the list."""
import json, os, math, io, random, collections as C
import numpy as np, requests
from PIL import Image

random.seed(42)

def colour_of(url):
    try:
        r = requests.get(url, timeout=10)
        im = Image.open(io.BytesIO(r.content)).convert('RGB').resize((24, 24))
        a = np.asarray(im).reshape(-1, 3) / 255.
        return a.mean(0).tolist()
    except Exception:
        return None

def kmeans(X, k, iters=30):
    X = np.asarray(X); c = X[np.random.RandomState(0).choice(len(X), k, replace=False)]
    for _ in range(iters):
        lab = ((X[:, None] - c[None]) ** 2).sum(-1).argmin(1)
        c = np.array([X[lab == j].mean(0) if (lab == j).any() else c[j] for j in range(k)])
    return lab, c

def colour_name(rgb):
    r, g, b = rgb; mx, mn = max(rgb), min(rgb); light = (mx + mn) / 2
    if mx - mn < .08: return 'Charcoal' if light < .3 else 'Stone' if light < .7 else 'Pearl'
    h = (math.degrees(math.atan2(math.sqrt(3) * (g - b), 2 * r - g - b)) + 360) % 360
    hue = ['Red', 'Orange', 'Gold', 'Lime', 'Green', 'Teal', 'Sky', 'Blue', 'Violet', 'Pink', 'Red'][int(h // 33.0) if h < 330 else 10]
    return ('Deep ' if light < .35 else 'Pale ' if light > .7 else '') + hue

def analyse(col, pieces):
    pieces = [p for p in pieces if p['traits']]
    n = len(pieces)
    if not n: return {'n': 0}
    types = sorted({t for p in pieces for t in p['traits']})
    for p in pieces:
        for t in types: p['traits'].setdefault(t, 'None')
    counts = {t: C.Counter(p['traits'][t] for p in pieces) for t in types}
    # drop name-like traits (almost every value unique) so they don't wreck rarity
    types = [t for t in types if not (len(counts[t]) > 20 and len(counts[t]) > .5 * n)]
    for p in pieces:
        p['raw'] = sum(n / counts[t][p['traits'][t]] for t in types)
    mx = max(p['raw'] for p in pieces)
    for p in pieces: p['score'] = round(100 * p['raw'] / mx, 1)
    ranked = sorted(pieces, key=lambda p: -p['raw'])
    for i, p in enumerate(ranked): p['rank'] = i + 1
    # hidden gems: every single trait is common (>5%), but a pairing of two of them is unique
    pair = C.Counter()
    for p in pieces:
        for a in range(len(types)):
            for b in range(a + 1, len(types)):
                pair[(types[a], p['traits'][types[a]], types[b], p['traits'][types[b]])] += 1
    common = {t: max(2, sorted(counts[t].values())[len(counts[t]) // 2]) / n for t in types}   # 'common' = at least as frequent as a typical value of that trait
    gems = []
    for p in ranked[::-1]:
        if all(counts[t][p['traits'][t]] / n >= common[t] for t in types):
            for a in range(len(types)):
                hit = False
                for b in range(a + 1, len(types)):
                    if pair[(types[a], p['traits'][types[a]], types[b], p['traits'][types[b]])] == 1:
                        gems.append({'id': p['id'], 'img': p['img'], 'why': f"{p['traits'][types[a]]} + {p['traits'][types[b]]}"}); hit = True; break
                if hit: break
        if len(gems) >= 6: break
    # colour families from a sample of thumbnails
    sample = [p for p in random.sample(pieces, min(300, n)) if p['img']]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(16) as ex:                 # 16 downloads at once instead of one by one
        cols = list(zip(sample, ex.map(lambda p: colour_of(p['img']), sample)))
    cols = [(p, c) for p, c in cols if c]
    clusters = []
    if len(cols) >= 30:
        lab, cent = kmeans([c for _, c in cols], 6)
        for j in range(6):
            k = int((lab == j).sum())
            if k: clusters.append({'name': colour_name(cent[j]), 'share': round(k / len(cols), 3), 'color': [round(v, 3) for v in cent[j]]})
        clusters.sort(key=lambda c: -c['share'])
    # trait charts: every type with its values, most common first
    charts = [{'type': t, 'values': [{'name': v, 'count': c} for v, c in counts[t].most_common()]} for t in types]
    one_of_ones = [{'type': t, 'name': v} for t in types for v, c in counts[t].items() if c == 1 and v != 'None']
    # ---------- health report ----------
    bal = []
    for t in types:
        k = len(counts[t]); 
        if k < 2: bal.append(0); continue
        ps = [c / n for c in counts[t].values()]; ent = -sum(q * math.log(q) for q in ps) / math.log(k)
        top = max(ps); bal.append(ent * (1 - max(0, top - .5)))
    balance = sum(bal) / len(bal) if bal else 0
    scores = sorted(p['raw'] for p in pieces); med = scores[len(scores) // 2]; top1 = np.mean(scores[-max(1, n // 100):])
    curve = max(0, min(1, (top1 / med - 1) / 3))
    variety = len({tuple(p['traits'][t] for t in types) for p in pieces}) / n
    health = round(100 * (.45 * balance + .35 * curve + .20 * variety))
    dominant = max(((t, counts[t].most_common(1)[0]) for t in types), key=lambda x: x[1][1])
    notes = []
    notes.append('Traits are well spread.' if balance > .75 else 'Some traits are very uneven.' if balance < .55 else 'Traits are fairly balanced.')
    notes.append('Clear rare tier at the top.' if curve > .6 else 'Rarity is flat: few pieces stand out.' if curve < .3 else 'A modest rare tier.')
    if variety < .99: notes.append(f'{n - round(variety * n)} pieces share an exact trait set with another.')
    verdict = 'Excellent' if health >= 80 else 'Healthy' if health >= 65 else 'Mixed' if health >= 50 else 'Repetitive'
    return {'slug': col['slug'], 'title': col['title'], 'contract': col['contract'], 'n': n, 'types': types,
            'top10': [{'id': p['id'], 'img': p['img'], 'score': p['score'], 'traits': p['traits']} for p in ranked[:10]],
            'gems': gems, 'charts': charts, 'one_of_ones': one_of_ones[:30], 'n_one_of_ones': len(one_of_ones), 'clusters': clusters,
            'health': {'score': health, 'verdict': verdict, 'balance': round(balance * 100), 'rare_tier': round(curve * 100), 'variety': round(variety * 100),
                       'most_common': {'type': dominant[0], 'name': dominant[1][0], 'share': round(dominant[1][1] / n, 3)}, 'notes': notes},
            'pieces': [{'id': p['id'], 'img': p['img'], 'rank': p['rank'], 'score': p['score'], 't': [p['traits'][t] for t in types]} for p in pieces]}

index = []
resolved = json.load(open('data/contracts.json')) if os.path.exists('data/contracts.json') else {}
for col in json.load(open('collections.json')):
    col['contract'] = col.get('contract') or resolved.get(col['slug'], '')
    path = f"data/raw/{col['slug']}.json"
    if not os.path.exists(path): print('no raw data for', col['slug']); continue
    res = analyse(col, json.load(open(path)))
    if not res['n']: print('no traits found for', col['slug']); continue
    json.dump(res, open(f"data/{col['slug']}.json", 'w'), separators=(',', ':'))
    index.append({k: res[k] for k in ('slug', 'title', 'n')} | {'health': res['health']['score'], 'verdict': res['health']['verdict'], 'cover': res['top10'][0]['img'], 'types': len(res['types'])})
    print(f"{col['slug']}: {res['n']} pieces, health {res['health']['score']} ({res['health']['verdict']})")
json.dump(index, open('data/index.json', 'w'), indent=1)


# ---------------------------------------------------------------- site pack: one summary file + an image sheet per collection
# The website can't rely on loading NFT images from other sites, so GitHub downloads just the images the site shows
# (ten rarest, hidden gems, one example per trait value) into data/sprites/<slug>.png, 96px each.
def site_pack():
    from concurrent.futures import ThreadPoolExecutor
    os.makedirs('data/sprites', exist_ok=True)
    out = []
    def thumb(url):
        try:
            r = requests.get(url, timeout=15)
            return Image.open(io.BytesIO(r.content)).convert('RGB').resize((96, 96), Image.LANCZOS)
        except Exception:
            return None
    for entry in json.load(open('data/index.json')):
        d = json.load(open(f"data/{entry['slug']}.json")); urls = []
        def cell(url):
            urls.append(url); return len(urls) - 1
        top10 = [{'id': p['id'], 'score': p['score'], 'c': cell(p['img'])} for p in d['top10']]
        gems = [{'id': g['id'], 'why': g['why'], 'c': cell(g['img'])} for g in d['gems']]
        # the trait chart: the trait type with a readable number of values (3-14), most even first
        charts = [c for c in d['charts'] if 3 <= len(c['values']) <= 14 and not (c['values'][0]['name'] == 'None' and c['values'][0]['count'] > .5 * d['n'])] or [c for c in d['charts'] if 3 <= len(c['values']) <= 14] or d['charts']
        ch = max(charts, key=lambda c: len(c['values']) - abs(len(c['values']) - 9))
        ti = d['types'].index(ch['type'])
        example = {}
        for p in d['pieces']:
            example.setdefault(p['t'][ti], p['img'])
        items = [{'name': v['name'], 'count': v['count'], 'c': cell(example.get(v['name'], ''))} for v in ch['values'][:9]]
        with ThreadPoolExecutor(16) as ex:
            ims = list(ex.map(thumb, urls))
        cols = 12; sheet = Image.new('RGB', (cols * 96, math.ceil(len(urls) / cols) * 96), (235, 238, 242))
        for i, im in enumerate(ims):
            if im: sheet.paste(im, ((i % cols) * 96, (i // cols) * 96))
        sheet.save(f"data/sprites/{d['slug']}.jpg", quality=86)
        out.append({'slug': d['slug'], 'title': d['title'], 'contract': d['contract'], 'n': d['n'], 'types': d['types'], 'health': d['health'],
                    'top10': top10, 'gems': gems, 'chart': {'type': ch['type'], 'items': items}, 'clusters': d['clusters'],
                    'n_one_of_ones': d['n_one_of_ones'], 'one_of_ones': d['one_of_ones'][:8], 'sprite': {'cols': cols, 'count': len(urls), 'cell': 96}})
        print(f"site pack {d['slug']}: {sum(1 for i in ims if i)}/{len(urls)} images")
    json.dump(out, open('data/site.json', 'w'), separators=(',', ':'))
    traits = []                                   # every trait value of every collection, for the site's trait search
    for entry in out:
        for ch in json.load(open(f"data/{entry['slug']}.json"))['charts']:
            traits += [[entry['slug'], ch['type'], v['name'], v['count']] for v in ch['values'] if v['name'] != 'None']
    json.dump(traits, open('data/traits.json', 'w'), separators=(',', ':'), ensure_ascii=False)

site_pack()
