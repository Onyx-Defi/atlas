"""Pull every piece of each collection (traits + hosted image link) from Alchemy. Runs on GitHub, not your laptop.
Needs the ALCHEMY_KEY secret. Saves data/raw/<slug>.json. Skips a collection already fetched unless --refresh."""
import json, os, sys, time, requests

KEY = os.environ.get('ALCHEMY_KEY', '').strip()
if not KEY:
    sys.exit('ALCHEMY_KEY secret is missing')
BASE = f'https://eth-mainnet.g.alchemy.com/nft/v3/{KEY}/getNFTsForContract'
os.makedirs('data/raw', exist_ok=True)

def get(params, tries=6):
    for i in range(tries):
        try:
            r = requests.get(BASE, params=params, timeout=60)
            if r.status_code == 200:
                return r.json()
            print(f'  HTTP {r.status_code}, retrying')
        except requests.RequestException as e:
            print('  network error, retrying:', type(e).__name__)
        time.sleep(2 ** i)
    raise RuntimeError('Alchemy kept failing')

def fetch(col):
    out, page = [], None
    while True:
        params = {'contractAddress': col['contract'], 'withMetadata': 'true', 'limit': 100}
        if page: params['startToken'] = page
        d = get(params)
        for n in d.get('nfts', []):
            meta = (n.get('raw') or {}).get('metadata') or {}
            attrs = meta.get('attributes') or []
            traits = {}
            if isinstance(attrs, list):
                for a in attrs:
                    if isinstance(a, dict) and a.get('trait_type') not in (None, ''):
                        traits[str(a['trait_type'])] = str(a.get('value'))
            img = n.get('image') or {}
            out.append({'id': n.get('tokenId'), 'traits': traits,
                        'img': img.get('thumbnailUrl') or img.get('pngUrl') or img.get('cachedUrl') or ''})
        page = d.get('pageKey')
        print(f"  {col['slug']}: {len(out)} pieces so far")
        if not page:
            break
        time.sleep(.25)
    return out

refresh = '--refresh' in sys.argv
for col in json.load(open('collections.json')):
    path = f"data/raw/{col['slug']}.json"
    if os.path.exists(path) and not refresh:
        print('already have', col['slug']); continue
    print('fetching', col['slug'])
    pieces = fetch(col)
    with_traits = sum(1 for p in pieces if p['traits'])
    print(f"  done: {len(pieces)} pieces, {with_traits} with traits")
    json.dump(pieces, open(path, 'w'), separators=(',', ':'))
