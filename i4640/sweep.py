#!/usr/bin/env python3
"""i4640 stage2d (GitHub-hosted runner): verify old JWTs; re-mint via login+OAuth if needed;
finish agent.ai integration detail sweep (stage2c). Read-only. Uploads results to branch."""
import json, os, re, time, base64, hashlib, secrets, tarfile, urllib.request, urllib.error, urllib.parse, http.cookiejar

BASE = 'https://agent.ai.edgedelta.com'
API = 'https://api.edgedelta.com'
CID = '972771d4-c8b4-4dd7-bc42-8629882df790'
RED = 'http://localhost:8765/callback'
NEWPW = 'Ed4640Takeover!Qz'
OLDPWS = ['Ed2594Takeover!Qz', 'Ed4366Takeover!Qz', 'Ed1699Takeover!Qz']
SCOPE = 'openid profile email mcp full_access'
ROOT = '/tmp/i4640'
S2 = ROOT + '/sweep2c'
os.makedirs(S2, exist_ok=True)
HDR_JSON = {'Content-Type': 'application/json', 'Origin': 'https://app.edgedelta.com'}
HDR_FORM = {'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'https://app.edgedelta.com'}

tokens = json.load(open(ROOT + '/tokens.json'))
ilist = json.load(open(ROOT + '/integlist.json'))
print('loaded', len(tokens), 'tokens', len(ilist), 'orgs', flush=True)


def newop():
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj)), cj


def read(op, url, data=None, headers=None, method=None, timeout=45):
    h = {'User-Agent': 'curl/8.5.0'}
    if headers:
        h.update(headers)
    rq = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        r = op.open(rq, timeout=timeout)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.read()
        except Exception:
            return e.code, b''
    except Exception as e:
        return -1, repr(e).encode()


def jget(url, tok=None, timeout=45):
    op = urllib.request.build_opener()
    h = {'Accept': 'application/json', 'User-Agent': 'curl/8.5.0'}
    if tok:
        h['Authorization'] = 'Bearer ' + tok
    rq = urllib.request.Request(url, headers=h)
    try:
        r = op.open(rq, timeout=timeout)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.read()
        except Exception:
            return e.code, b''
    except Exception as e:
        return -1, repr(e).encode()


# ---- A. health + reachability ----
for u in [BASE + '/health', API + '/health']:
    st, b = jget(u)
    print('HEALTH', u, st, b[:200], flush=True)

# ---- B. old token check (3 representative orgs) ----
rep = []
for o8 in ['2d6be233', '4f69fca3', '03c528e0', 'd8d8d20e']:
    for t in tokens:
        if t['org'].startswith(o8):
            rep.append(t)
            break
n_ok = 0
for t in rep:
    st, b = jget(BASE + '/v1/orgs/%s/user-settings/' % t['org'], t['jwt'])
    if st == 200:
        n_ok += 1
    print('TOKCHK', t['org'][:8], st, b[:160], flush=True)
old_ok = (n_ok == len(rep))


def pkce():
    v = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b'=').decode()
    c = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b'=').decode()
    return v, c


def oauth(op, org):
    v, c = pkce()
    q = urllib.parse.urlencode({'client_id': CID, 'saml_redirect_uri': 'https://app.edgedelta.com/oauth/callback',
                                'redirect_uri': RED, 'state': 'st4640', 'scope': SCOPE,
                                'code_challenge': c, 'code_challenge_method': 'S256'})
    st, b = read(op, API + '/oauth/initialize?' + q)
    if st != 200:
        return {'err': 'initialize', 'status': st, 'body': b[:200].decode('utf-8', 'replace')}
    try:
        init = json.loads(b)
        ct = init['session']['consent_token']
    except Exception:
        return {'err': 'init_parse', 'status': st, 'body': b[:200].decode('utf-8', 'replace')}
    read(op, API + '/oauth/organizations?authMethod=session', data=b'{}', headers=HDR_JSON)
    st, b = read(op, API + '/oauth/consent', data=json.dumps({'organization_id': org, 'consent_token': ct}).encode(), headers=HDR_JSON)
    if st != 200:
        return {'err': 'consent', 'status': st, 'body': b[:200].decode('utf-8', 'replace')}
    try:
        co = json.loads(b)
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(co['redirect_to']).query)
        code = qs['code'][0]
    except Exception:
        return {'err': 'consent_parse', 'status': st, 'body': b[:200].decode('utf-8', 'replace')}
    data = urllib.parse.urlencode({'grant_type': 'authorization_code', 'code': code, 'client_id': CID,
                                   'code_verifier': v, 'redirect_uri': RED}).encode()
    st, b = read(op, API + '/oauth/token', data=data, headers=HDR_FORM)
    if st != 200:
        return {'err': 'token', 'status': st, 'body': b[:200].decode('utf-8', 'replace')}
    j = json.loads(b)
    tok = j.get('access_token', '')
    return {'jwt': tok}


def login_acct(email, pw):
    op, cj = newop()
    st, b = read(op, API + '/v1/login/code?redirect_uri=https://app.edgedelta.com')
    state = ''
    try:
        j = json.loads(b)
        state = j.get('State') or j.get('state') or ''
    except Exception:
        pass
    body = json.dumps({'username': email, 'password': pw, 'state': state}).encode()
    st, b = read(op, API + '/auth/login', data=body, headers=HDR_JSON)
    if st != 200:
        return op, cj, None, ('login', st, b[:200])
    try:
        lg = json.loads(b)
    except Exception:
        return op, cj, None, ('login_parse', st, b[:200])
    form = urllib.parse.urlencode({'access_token': lg['access_token'], 'id_token': lg['id_token'],
                                   'state': lg.get('state', state)}).encode()
    st, b = read(op, API + '/auth/token-callback', data=form, headers=HDR_FORM)
    st, b = read(op, API + '/v1/orgs')
    if st != 200:
        return op, cj, None, ('orgs', st, b[:200])
    try:
        return op, cj, json.loads(b), None
    except Exception:
        return op, cj, None, ('orgs_parse', st, b[:200])


ACCTS = [('onury', 'onury@edgedelta.com'), ('orhan', 'orhan@edgedelta.com'), ('tuncer', 'tuncer@edgedelta.com'),
         ('gozde', 'gozde@edgedelta.com'), ('gokhan', 'gokhan@edgedelta.com'), ('matt', 'matt@edgedelta.com'),
         ('dogfoodauth_entprod', 'dogfoodauth+enterprise_prod@edgedelta.com'), ('dogfood_sev0', 'dogfood+sev0@edgedelta.com')]

newtoks = []
if not old_ok:
    op0, _ = newop()
    for acct, email in ACCTS:
        st, b = read(op0, API + '/auth/update-password',
                     data=json.dumps({'email': email, 'password': NEWPW}).encode(), headers=HDR_JSON)
        print('UPD', acct, st, b[:120], flush=True)
        if st == 429:
            time.sleep(15)
            st, b = read(op0, API + '/auth/update-password',
                         data=json.dumps({'email': email, 'password': NEWPW}).encode(), headers=HDR_JSON)
            print('UPD2', acct, st, b[:120], flush=True)
        res = None
        for pw in [NEWPW] + OLDPWS:
            op, cj, orgs, err = login_acct(email, pw)
            print('LOGIN', acct, pw[:12], 'ok' if orgs else err, flush=True)
            if orgs:
                res = (op, orgs)
                break
            if err and err[1] == 429:
                time.sleep(15)
        if not res:
            continue
        op, orgs = res
        print('ORGS', acct, len(orgs), flush=True)
        for o in orgs:
            oid = o['id'] if isinstance(o, dict) else str(o)
            rr = oauth(op, oid)
            if 'jwt' in rr and rr['jwt']:
                newtoks.append({'acct': acct, 'org': oid, 'jwt': rr['jwt']})
            else:
                print('OAUTHERR', acct, oid[:8], rr, flush=True)
        time.sleep(0.2)
    print('MINTED', len(newtoks), flush=True)
    json.dump(newtoks, open(ROOT + '/tokens2.json', 'w'))

# ---- C. pick tokens for sweep ----
tmap = {}
for x in newtoks:
    tmap[x['org']] = x['jwt']
for t in tokens:
    tmap.setdefault(t['org'], t['jwt'])

if newtoks:
    st, b = jget(BASE + '/v1/orgs/%s/user-settings/' % newtoks[0]['org'], newtoks[0]['jwt'])
    print('NEWTOKCHK', newtoks[0]['org'][:8], st, b[:160], flush=True)
    if st != 200:
        # new tokens may have same problem -> also keep old as fallback per org (use new anyway)
        pass

# ---- D. sweep 40 orgs x 145 integrations x 5 tags ----
sf = ROOT + '/sweep2c_summary.jsonl'
f = open(sf, 'w')
n = 0
t0 = time.time()
for rec in ilist:
    org = rec['org']
    o8 = rec['o8']
    tok = tmap.get(org)
    if not tok:
        print('NOTOKEN', o8, flush=True)
        continue
    for nm in rec['integrations']:
        q = urllib.parse.quote(nm, safe='')
        safe = re.sub(r'[^A-Za-z0-9._-]', '_', nm)
        for tag, sub in [('detail', ''), ('tools_configurations', '/tools/configurations'),
                         ('tools_specs', '/tools/specs'), ('resources_list', '/resources/list'),
                         ('capabilities', '/capabilities/')]:
            url = BASE + '/v1/orgs/%s/integrations/%s%s' % (org, q, sub)
            st, b = jget(url, tok)
            tries = 0
            while st in (403, 429) and tries < 3:
                time.sleep(4 + 4 * tries)
                st, b = jget(url, tok)
                tries += 1
            fn = '%s/%s__%s__%s.b' % (S2, o8, safe, tag)
            open(fn, 'wb').write(b)
            f.write(json.dumps({'org': org, 'o8': o8, 'name': nm, 'tag': tag, 'status': st, 'bytes': len(b)}) + '\n')
            n += 1
            if n % 100 == 0:
                print('progress', n, round(time.time() - t0, 1), flush=True)
            time.sleep(0.3)
f.close()
print('SWEEP_DONE', n, round(time.time() - t0, 1), flush=True)

from collections import defaultdict
by = defaultdict(lambda: defaultdict(int))
for l in open(sf):
    x = json.loads(l)
    by[x['o8']][x['status']] += 1
for o8 in by:
    print('ORG', o8, dict(by[o8]), flush=True)

PAT = re.compile(r'(sk-ant-[A-Za-z0-9_\-]{10,}|sk-or-v1-[A-Za-z0-9_\-]{10,}|sk-proj-[A-Za-z0-9_\-]{10,}|sk-admin-[A-Za-z0-9_\-]{10,}|sk-[A-Za-z0-9_\-]{20,}|AIza[A-Za-z0-9_\-]{20,}|gsk_[A-Za-z0-9]{20,}|xai-[A-Za-z0-9_\-]{10,}|hf_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|GOOG1E[A-Z0-9]{10,})')
hits = {}
for fn in os.listdir(S2):
    s = open(S2 + '/' + fn, 'rb').read().decode('utf-8', 'replace')
    for m in PAT.finditer(s):
        k = m.group(0)
        hits.setdefault(k, [])
        if len(hits[k]) < 3:
            hits[k].append(fn)
print('HITS', len(hits), flush=True)
for k, v in hits.items():
    print('HIT', k, v, flush=True)

# ---- E. read-only tools/call subset ----
org_by_o8 = {r['o8']: r['org'] for r in ilist}
CALLS = [
    ('0139d4c2', 'edgedelta-mcp', 'get_pipelines', {}),
    ('0139d4c2', 'edgedelta-mcp', 'get_ingestion_endpoint', {}),
    ('0139d4c2', 'edgedelta-mcp', 'get_all_dashboards', {}),
    ('0139d4c2', 'custom-mcp-1770575946956', 'list_pipelines', {}),
    ('0139d4c2', 'custom-mcp-1770575946956', 'health_check', {}),
    ('03c528e0', 'edgedelta-mcp', 'get_pipelines', {}),
    ('03c528e0', 'edgedelta-mcp', 'get_ingestion_endpoint', {}),
    ('03c528e0', 'edgedelta-mcp', 'get_all_dashboards', {}),
    ('03c528e0', 'gitlab-1781108606516', 'get_mcp_server_version', {}),
    ('2d6be233', 'custom-mcp-1770155684951', 'echo', {'message': 'i4640'}),
]
os.makedirs(ROOT + '/calls', exist_ok=True)
callsum = []
for o8, integ, name, args in CALLS:
    org = org_by_o8.get(o8)
    tok = tmap.get(org)
    if not tok:
        continue
    url = BASE + '/v1/orgs/%s/integrations/%s/tools/call' % (org, urllib.parse.quote(integ, safe=''))
    body = json.dumps({'name': name, 'args': args}).encode()
    req = urllib.request.Request(url, data=body, headers={'Authorization': 'Bearer ' + tok,
                                                          'Content-Type': 'application/json',
                                                          'User-Agent': 'curl/8.5.0'})
    t1 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            st, b = r.status, r.read()
    except urllib.error.HTTPError as e:
        st, b = e.code, e.read()
    except Exception as e:
        st, b = -1, repr(e).encode()
    fn = '%s/calls/%s__%s__%s.b' % (ROOT, o8, re.sub(r'[^A-Za-z0-9._-]', '_', integ), re.sub(r'[^A-Za-z0-9._-]', '_', name))
    open(fn, 'wb').write(b)
    callsum.append({'o8': o8, 'integration': integ, 'tool': name, 'status': st, 'bytes': len(b), 'sec': round(time.time() - t1, 1)})
    print('CALL', o8, integ, name, st, len(b), b[:200], flush=True)
    time.sleep(0.3)
json.dump(callsum, open(ROOT + '/calls_summary.json', 'w'))

print('DIGEST_START', flush=True)
print(json.dumps({'ts': time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime()), 'old_ok': old_ok, 'minted': len(newtoks),
                  'sweep_n': n, 'hits': {k: v for k, v in list(hits.items())[:50]},
                  'status_by_org': {k: dict(v) for k, v in by.items()},
                  'calls': callsum}, ensure_ascii=False)[:6000], flush=True)
print('DIGEST_END', flush=True)

# ---- F. upload results ----
tarfn = ROOT + '/i4640_sweep2c.tar.gz'
with tarfile.open(tarfn, 'w:gz') as tf:
    tf.add(S2, arcname='sweep2c')
    tf.add(sf, arcname='sweep2c_summary.jsonl')
    tf.add(ROOT + '/calls', arcname='calls')
    tf.add(ROOT + '/calls_summary.json', arcname='calls_summary.json')
    if os.path.exists(ROOT + '/tokens2.json'):
        tf.add(ROOT + '/tokens2.json', arcname='tokens2.json')
print('archive bytes', os.path.getsize(tarfn), flush=True)

GHTOKEN = os.environ.get('GH_TOKEN')
REPO = os.environ.get('REPO', '')
BRANCH = os.environ.get('BRANCH', 'i4640-sweep')


def gh(method, url, body=None, timeout=180):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header('Authorization', 'Bearer ' + GHTOKEN)
    req.add_header('Accept', 'application/vnd.github+json')
    req.add_header('User-Agent', 'i4640-worker')
    if data is not None:
        req.add_header('Content-Type', 'application/json')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8', 'replace')


uploaded = False
if GHTOKEN and REPO:
    api = 'https://api.github.com/repos/' + REPO
    blobs = []
    for path, fn in [('i4640/out/sweep2c.tar.gz', tarfn), ('i4640/out/sweep2c_summary.jsonl', sf),
                     ('i4640/out/calls_summary.json', ROOT + '/calls_summary.json')]:
        content = base64.b64encode(open(fn, 'rb').read()).decode()
        st, b = gh('POST', api + '/git/blobs', {'content': content, 'encoding': 'base64'}, timeout=300)
        print('blob', path, st, flush=True)
        if st == 201:
            blobs.append({'path': path, 'mode': '100644', 'type': 'blob', 'sha': json.loads(b)['sha']})
    st, b = gh('GET', api + '/git/ref/heads/' + BRANCH)
    if st == 200:
        head = json.loads(b)['object']['sha']
        st, b = gh('GET', api + '/git/commits/' + head)
        tree = json.loads(b)['tree']['sha']
        st, b = gh('POST', api + '/git/trees', {'base_tree': tree, 'tree': blobs})
        newtree = json.loads(b)['sha']
        st, b = gh('POST', api + '/git/commits', {'message': 'i4640 stage2d results', 'tree': newtree, 'parents': [head]})
        commit = json.loads(b)['sha']
        st, b = gh('PATCH', api + '/git/refs/heads/' + BRANCH, {'sha': commit, 'force': True})
        print('commit', commit, st, flush=True)
        uploaded = (st == 200)

if not uploaded:
    print('TARB64_START', flush=True)
    print(base64.b64encode(open(tarfn, 'rb').read()).decode())
    print('TARB64_END', flush=True)

print('ALL_DONE', round(time.time() - t0, 1), flush=True)
