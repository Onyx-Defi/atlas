"""Pull every piece of each collection (traits + hosted image link) from Alchemy. Runs on GitHub, not your laptop.
Needs the ALCHEMY_KEY secret. Saves data/raw/<slug>.json. Skips a collection already fetched unless --refresh."""
import json, os, sys, time, requests

KEY = os.environ.get('ALCHEMY_KEY', '').strip()
if not KEY:
    sys.exit('ALCHEMY_KEY secret is missing')
ROOT = f'https://eth-mainnet.g.alchemy.com/nft/v3/{KEY}'
BASE = ROOT + '/getNFTsForContract'
os.makedirs('data/raw', exist_ok=True)

def get(params, tries=6, url=None):
    for i in range(tries):
        try:
            r = requests.get(url or BASE, params=params, timeout=60)
            if r.status_code == 200:
                return r.json()
            print(f'  HTTP {r.status_code}, retrying')
        except requests.RequestException as e:
            print('  network error, retrying:', type(e).__name__)
        time.sleep(2 ** i)
    raise RuntimeError('Alchemy kept failing')

GATEWAYS = ['https://ipfs.io/ipfs/', 'https://cloudflare-ipfs.com/ipfs/', 'https://gateway.pinata.cloud/ipfs/', 'https://dweb.link/ipfs/', 'https://nftstorage.link/ipfs/']

def parse_traits(meta):
    if isinstance(meta, str):
        try: meta = json.loads(meta)
        except Exception: return {}
    if not isinstance(meta, dict): return {}
    attrs = meta.get('attributes') or meta.get('traits') or meta.get('properties') or []
    traits = {}
    if isinstance(attrs, dict):
        attrs = [{'trait_type': k, 'value': v} for k, v in attrs.items()]
    if isinstance(attrs, list):
        for a in attrs:
            if isinstance(a, dict):
                t = a.get('trait_type') or a.get('type') or a.get('key') or a.get('name')
                if t not in (None, ''): traits[str(t)] = str(a.get('value'))
    return traits

def direct(uri):
    """Read the metadata file straight from its own link (used only when Alchemy has no traits for a piece)."""
    if not uri: return {}
    urls = [g + uri.split('ipfs://', 1)[1].removeprefix('ipfs/') for g in GATEWAYS] if uri.startswith('ipfs://') else [uri]
    if '/ipfs/' in uri and not uri.startswith('ipfs://'):
        cid = uri.split('/ipfs/', 1)[1]; urls = [uri] + [g + cid for g in GATEWAYS]
    for u in urls:
        try:
            r = requests.get(u, timeout=8)
            if r.status_code == 200 and r.text.lstrip().startswith('{'):
                return parse_traits(r.json())
        except Exception:
            pass
    return {}

def fetch(col):
    out, page, shown = [], None, False
    while True:
        params = {'contractAddress': col['contract'], 'withMetadata': 'true', 'limit': 100}
        if page: params['startToken'] = page
        d = get(params)
        for n in d.get('nfts', []):
            raw = n.get('raw') or {}
            traits = parse_traits(raw.get('metadata'))
            if not shown:   # one sample line so we can see what Alchemy sends (no secrets in it)
                print('  sample piece keys:', sorted(n.keys()), '| raw keys:', sorted(raw.keys()), '| traits found:', len(traits),
                      '| metadata error:', raw.get('error'), '| token uri:', (raw.get('tokenUri') or '')[:80]); shown = True
            img = n.get('image') or {}
            out.append({'id': n.get('tokenId'), 'traits': traits, 'uri': raw.get('tokenUri') or '',
                        'img': img.get('thumbnailUrl') or img.get('pngUrl') or img.get('cachedUrl') or ''})
        page = d.get('pageKey')
        print(f"  {col['slug']}: {len(out)} pieces so far")
        if not page:
            break
        time.sleep(.25)
    missing = [p for p in out if not p['traits']]
    if missing:
        from concurrent.futures import ThreadPoolExecutor
        print(f'  {len(missing)} pieces came without traits; testing their own links on 40 pieces first')
        with ThreadPoolExecutor(20) as ex:
            probe = missing[:40]
            for p, t in zip(probe, ex.map(lambda p: direct(p['uri']), probe)): p['traits'] = t
            ok = sum(1 for p in probe if p['traits'])
            print(f'  {ok}/40 links worked')
            if ok >= 10:
                rest = missing[40:3000]       # a 3,000-piece sample is plenty for the analysis
                print(f'  reading {len(rest)} more')
                for p, t in zip(rest, ex.map(lambda p: direct(p['uri']), rest)): p['traits'] = t
            else:
                print('  links are not answering; skipping this collection for now')
    for p in out: p.pop('uri', None)
    return out

def resolve(col):
    """Find a collection's contract by name: only OpenSea-verified ERC-721 contracts, exact name first, then the biggest."""
    d = get({'query': col['search']}, url=ROOT + '/searchContractMetadata')
    best = []
    for c in d.get('contracts', []):
        os_ = c.get('openSeaMetadata') or {}
        if os_.get('safelistRequestStatus') != 'verified' or c.get('tokenType') != 'ERC721':
            continue
        names = {(c.get('name') or '').lower(), (os_.get('collectionName') or '').lower()}
        exact = col['search'].lower() in names
        best.append((exact, int(c.get('totalSupply') or 0), c['address'], os_.get('collectionName') or c.get('name')))
    if not best:
        print(f"  could not find a verified contract for {col['search']}"); return None
    best.sort(reverse=True); exact, supply, addr, name = best[0]
    print(f"  {col['search']} -> {name} {addr} (supply {supply}{', exact name' if exact else ''})")
    return addr

refresh = '--refresh' in sys.argv
resolved = json.load(open('data/contracts.json')) if os.path.exists('data/contracts.json') else {}
for col in json.load(open('collections.json')):
    if not col.get('contract'):
        col['contract'] = resolved.get(col['slug']) or resolve(col)
        if not col['contract']: continue
    resolved[col['slug']] = col['contract']
    json.dump(resolved, open('data/contracts.json', 'w'), indent=1)
    path = f"data/raw/{col['slug']}.json"
    if os.path.exists(path) and not refresh:
        print('already have', col['slug']); continue
    print('fetching', col['slug'])
    pieces = fetch(col)
    with_traits = sum(1 for p in pieces if p['traits'])
    print(f"  done: {len(pieces)} pieces, {with_traits} with traits")
    json.dump(pieces, open(path, 'w'), separators=(',', ':'))
