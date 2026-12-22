import hashlib, json, os, re, shutil, subprocess, threading, time
from datetime import datetime, timezone
from pathlib import Path
import sys,signal,resource,ipaddress
from collections import OrderedDict
from http import HTTPStatus
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parent/'.deps/waitress.whl')]
import credentials

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / 'cache'
raw = (ROOT/'config/settings.json').read_bytes()
CFG = json.loads(raw)
VERSION = '1.0-' + hashlib.sha256(raw + Path(__file__).read_bytes()).hexdigest()[:12]
LANG = CFG['languages']
EXT = {ext:name for name,(_, *extensions) in LANG.items() for ext in extensions}
KEYS = {(repo,b) for repo,branches in CFG['repos'].items() for b in branches}
LOCKS = {k:threading.Lock() for k in KEYS}
retry = {}
memory = {}
MIB = 1024**2
ATTR = ['linguist-language','linguist-vendored','linguist-generated','linguist-documentation','linguist-detectable','binary','diff']
SKIP = set('vendor vendors third_party third-party node_modules deps .venv venv .git build dist target out bin obj __pycache__ coverage'.split())

def mounted(path=Path('/mnt/storage')):
    if path != Path("/mnt/storage") or not path.is_mount() or path not in ROOT.parents or ROOT.stat().st_dev != path.stat().st_dev:
        raise RuntimeError('storage unavailable')

def validate(repo,b):
    if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}',repo)
        or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_./-]{0,127}',b)
        or '..' in repo+b or any(not p or p.startswith('.') or p.endswith(('.', '.lock')) for p in b.split('/'))):
        raise ValueError
    if (repo,b) not in KEYS:
        raise PermissionError
    return repo,b

def git(path,end,*args,data=None):
    env=dict(PATH='/usr/bin:/bin', HOME='/nonexistent', GIT_CONFIG_NOSYSTEM='1',
             GIT_CONFIG_GLOBAL='/dev/null',GIT_TERMINAL_PROMPT='0',GIT_ALLOW_PROTOCOL='https',
             GIT_ATTR_NOSYSTEM='1',TMPDIR=str(path),LC_ALL='C')
    return subprocess.run(['git','-c','http.followRedirects=false','-c','core.hooksPath=/dev/null',
        '-c','gc.auto=0','-c','fetch.unpackLimit=1',*args],cwd=path,env=env,input=data,
        stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=max(.01,end-time.monotonic())).stdout

def classify(path,a,blob):
    parts=path.lower().split('/')
    f=parts[-1]
    override,v,g,d,detect,binary,diff=a
    def flag(value,default=False):
        return default if value=='unspecified' else value.lower() not in ('false','unset','0')
    if (not blob or b'\0' in blob or flag(binary) or diff=='unset' or not flag(detect,True)
        or flag(v, bool(set(parts[:-1]) & SKIP))
        or flag(d, bool(set(parts[:-1]) & {'doc','docs','documentation'}))
        or flag(g, '.min.' in f or '.generated.' in f or f.endswith(('.g.c','.pb.go'))
                or b'@generated' in blob[:512] or b'code generated' in blob[:512].lower())):
        return
    try:
        blob.decode()
    except UnicodeDecodeError:
        return
    if override not in ('unspecified','unset','set'):
        return next((k for k in LANG if k.lower()==override.replace('-',' ').lower()),None)
    return EXT.get(f) or EXT.get(Path(f).suffix)

def analyze(path,repo,b,sha,end):
    def run(*args,**kw):
        return git(path,end,*args,**kw)
    rows=run('ls-tree','-rlz',sha).split(b'\0')[:-1]
    if len(rows)>CFG['maxFiles']:
        raise RuntimeError('tree limit')
    files=[]
    size=0
    for row in rows:
        meta,name=row.split(b'\t',1)
        mode,_,oid,n=meta.split()
        if mode in (b'100644',b'100755'):
            size+=int(n)
            files.append((name,oid,int(n)))
    if size>CFG['sourceMiB']*MIB:
        raise RuntimeError('blob limit')
    attrs=iter(run('check-attr','--source='+sha,'-z','--stdin',*ATTR,
                   data=b''.join(n+b'\0' for n,_,_ in files)).split(b'\0')[2::3])
    blobs=run('cat-file','--batch=%(objectsize)',data=b''.join(o+b'\n' for _,o,_ in files))
    index=0
    counts={}
    for name,_,n in files:
        start=blobs.index(b'\n',index)+1
        blob=blobs[start:start+n]
        index=start+n+1
        lang=classify(os.fsdecode(name),[next(attrs).decode(errors='replace') for _ in ATTR],blob)
        if lang:
            x=counts.setdefault(lang,dict(language=lang,bytes=0,lines=0,files=0))
            x['bytes']+=n
            x['lines']+=blob.count(b'\n')+int(not blob.endswith(b'\n'))
            x['files']+=1
    totals={k:sum(x[k] for x in counts.values()) for k in ('bytes','files','lines')}
    for x in counts.values():
        x['percentage']=100*x['bytes']/totals['bytes']
    return dict(repo=repo,branch=b,commit=sha,analyzed_at=datetime.now(timezone.utc).isoformat(),
                methodology=VERSION,totals=totals,languages=sorted(counts.values(),key=lambda x:(-x['bytes'],x['language'])))

import logging

from html import escape

from urllib.parse import parse_qs, urlsplit, urlencode
from logging.handlers import RotatingFileHandler

BASE=os.getenv('PUBLIC_BASE_URL','http://127.0.0.1:8797').rstrip('/')
refresh_slot=threading.Lock()

def refresh(folder,key,old):
    repo,b=key
    end=time.monotonic()+CFG['timeout']
    url='https://github.com/'+repo+'.git'
    ref='refs/heads/'+b
    sha=git(folder,end,'ls-remote','--exit-code',url,ref).split()[0].decode()
    if not re.fullmatch('[a-f0-9]{40}',sha):
        raise RuntimeError
    if old and old['commit']==sha and old['methodology']==VERSION:
        return old
    path=folder/'repo.git'
    if path.exists():
        shutil.rmtree(path)
    path.mkdir()
    git(path,end,'init','--bare','-q')
    try:
        git(path,end,'-c','transfer.fsckObjects=true','fetch','--depth=1','--no-tags','--no-recurse-submodules',url,ref+':refs/heads/snapshot')
        sha=git(path,end,'rev-parse','refs/heads/snapshot').decode().strip()
        if sum(f.stat().st_size for f in path.rglob('*'))>CFG['diskMiB']*MIB//len(KEYS):
            raise RuntimeError('storage limit')
        return analyze(path,repo,b,sha,end)
    except Exception:
        shutil.rmtree(path)
        raise

def get(key,force=False):
    mounted()
    folder=CACHE/hashlib.sha256(repr(key).encode()).hexdigest()
    with LOCKS[key]:
        file=folder/'result.json'
        if key not in memory:
            folder.mkdir(exist_ok=True)
            memory[key]=json.loads(file.read_bytes()) if file.exists() else (0,None)
        checked,old=memory[key]
        if not force and old and old['methodology']==VERSION and 0<=time.time()-checked<CFG['refresh']:
            return dict(old,cache='fresh')
        if retry.get(key,0)<=time.monotonic():
            try:
                with refresh_slot:
                    result=isolated(folder,key,old)
                entry=(time.time(),result)
                tmp=folder/'new.json'
                tmp.write_text(json.dumps(entry))
                tmp.replace(file)
                memory[key]=entry
                logging.info('verified %s %s',key,result['commit'])
                return dict(result,cache='fresh')
            except Exception as e:
                logging.warning('refresh failed %s %s',key,type(e).__name__)
                retry[key]=time.monotonic()+CFG['retry']
        if old:
            return dict(old,cache='stale')
        raise RuntimeError

def svg(r,theme,style):
    bg,fg,muted={'dark':('#0d1117','#f0f6fc','#a2afbd'),'light':('#ffffff','#1f2328','#57606a'),
                 'transparent':('none','#808892','#808892')}[theme]
    table=style=='table'
    rows=r['languages']
    h=114+28*max(1,len(rows))
    branch=r['branch']
    if len(branch)>26:
        branch=branch[:23]+'...'
    status='STALE / ' if r['cache']=='stale' else ''
    out=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 580 {h}" width="580" style="max-width:100%;height:auto" role="img">',
         f'<title>{escape(r["repo"])} languages by source bytes</title>',
         f'<rect x=".5" y=".5" width="579" height="{h-1}" rx="12" fill="{bg}" stroke="{muted}" stroke-opacity=".35"/>',
         f'<g font-family="system-ui,sans-serif" font-size="14" fill="{fg}">',
         '<text x="22" y="31" font-weight="700" font-size="17">Languages</text>',
         f'<text x="558" y="30" text-anchor="end" font-size="12" fill="{muted}">{status}{escape(branch)} / {r["commit"][:8]}</text>',
         '<clipPath id="bar"><rect x="22" y="46" width="536" height="11" rx="5.5"/></clipPath>']
    if table:
        for x,label in zip((255,355,448,558),('Share','Files','Lines','Bytes')):
            out.append(f'<text x="{x}" y="77" text-anchor="end" fill="{muted}" font-size="12">{label}</text>')
    if not rows:
        out.append('<text x="22" y="91">No recognized source</text>')
    x=22
    for i,row in enumerate(rows):
        lang=row['language']
        color=LANG.get(lang,['#888888'])[0]
        if not re.fullmatch('#[0-9A-Fa-f]{6}',color):
            raise ValueError
        pct=row['percentage']
        w=5.36*pct
        y=98+i*28 if table else 85+i*28
        out.extend([f'<rect clip-path="url(#bar)" x="{x}" width="{w}" y="46" height="11" fill="{color}"/>',
                    f'<circle cx="28" cy="{y-5}" r="5" fill="{color}"/>',
                    f'<text x="42" y="{y}" font-weight="600">{escape(lang)}</text>'])
        vals=[f'{pct:.2f}%']
        if table:
            vals.extend(f'{row[k]:,}' for k in ('files','lines','bytes'))
        for pos,value in zip((255,355,448,558) if table else (558,),vals):
            out.append(f'<text x="{pos}" y="{y}" text-anchor="end">{value}</text>')
        x+=w
    out.append(f'<text x="22" y="{h-12}" font-size="11" fill="{muted}">BlueBird Stats / source bytes</text></g></svg>')
    return ''.join(out).encode()

def isolated(folder,key,old):
    """Limit the complete git process group, including HTTPS helpers."""
    env={'PATH':'/usr/bin:/bin','TMPDIR':str(folder),'HOME':'/nonexistent'}
    with subprocess.Popen([sys.executable,'-I','-S','-B',str(ROOT/'stats.py'),'worker'],
                          cwd=folder,start_new_session=True,env=env,stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
        try:
            out,_=proc.communicate(json.dumps([key,old]).encode(),timeout=CFG['timeout']+2)
            if proc.returncode:
                raise RuntimeError('worker failure')
            return json.loads(out)
        finally:
            try:
                os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError:
                pass

def worker():
    mounted()
    key,old=json.load(sys.stdin)
    key=validate(*key)
    folder=Path.cwd()
    if folder.parent!=CACHE or folder.name!=hashlib.sha256(repr(key).encode()).hexdigest():
        raise ValueError
    for k,v in [(resource.RLIMIT_AS,320*MIB),(resource.RLIMIT_CPU,15),
                (resource.RLIMIT_FSIZE,min(32,CFG['packMiB'],CFG['diskMiB']//len(KEYS))*MIB)]:
        resource.setrlimit(k,(v,v))
    json.dump(refresh(folder,key,old),sys.stdout)

class Limits:
    def __init__(self):
        self.rows=OrderedDict()
        self.lock=threading.Lock()

    def allow(self,key,rpm):
        with self.lock:
            now=time.monotonic()
            tokens,last=self.rows.pop(key,(rpm,now))
            tokens=min(rpm,tokens+(now-last)*rpm/60)
            ok=tokens>=1
            self.rows[key]=(tokens-int(ok),now)
            if len(self.rows)>8192:
                self.rows.popitem(last=False)
            return ok

clients=Limits()
quotas=Limits()
global_limit=Limits()
def respond(start,status,data,mime='application/json',headers=()):
    h=[('Content-Type',mime),('Content-Length',str(len(data))),
       ('X-Content-Type-Options','nosniff'),('Referrer-Policy','no-referrer'),
       ('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; sandbox")]
    if not any(k=='Cache-Control' for k,_ in headers):
        h.append(('Cache-Control','private, no-store'))
    start(f'{status} {HTTPStatus(status).phrase}',h+list(headers))
    return [data]

def handle(e,start):
    def error(code):
        extra={401:[('WWW-Authenticate','Bearer')],429:[('Retry-After','60')]}.get(code,[])
        return respond(start,code,json.dumps({'error':HTTPStatus(code).phrase}).encode(),headers=extra)
    if e['REQUEST_METHOD']!='GET':
        return error(405)
    path=e['PATH_INFO']
    query=e.get('QUERY_STRING','')
    if path not in ('/api/v1/health','/api/v1/languages.json','/api/v1/languages.svg'):
        return error(404)
    if len(query)>512:
        return error(400)
    p=parse_qs(query,strict_parsing=True,keep_blank_values=True,max_num_fields=5)
    if p.keys()-{'repo','branch','theme','style','refresh'} or any(len(v)!=1 for v in p.values()):
        return error(400)
    p={k:v[0] for k,v in p.items()}
    auth=e.get('HTTP_AUTHORIZATION','')
    peer=e['REMOTE_ADDR']
    # The service binds only to loopback. Cloudflare sets these at the edge.
    edge=ipaddress.ip_address(peer).is_loopback and 'HTTP_CF_CONNECTING_IP' in e
    if edge:
        peer=str(ipaddress.ip_address(e['HTTP_CF_CONNECTING_IP']))
        if e['wsgi.url_scheme']!='https':
            if auth or not BASE.startswith('https://'):
                return error(400)
            return respond(start,308,b'',headers=[('Location',BASE+path+('?'+urlencode(p) if p else ''))])
    if not clients.allow(peer,600 if auth else CFG['clientRPM']):
        return error(429)
    if not global_limit.allow('all',CFG['globalRPM']):
        return error(429)
    mounted()
    if path.endswith('/health'):
        return respond(start,200,b'{"status":"ok"}')
    repo=p.get('repo',next(iter(CFG['repos'])))
    branch=p.get('branch',CFG['repos'].get(repo,['master'])[0])
    key=validate(repo,branch)
    theme=p.get('theme','light')
    style=p.get('style','bar')
    force=p.get('refresh','0')
    if theme not in ('light','dark','transparent') or style not in ('bar','table') or force not in ('0','1'):
        return error(400)
    public=branch in CFG['public'].get(repo,[])
    if auth or not public or force=='1':
        identity=credentials.authenticate(auth)
        if not identity:
            return error(401)
        kid,scope,rpm=identity
        if not quotas.allow(kid,rpm):
            return error(429)
        if force=='1':
            if scope!='refresh':
                return error(403)
            if not quotas.allow(('force',key),1):
                return error(429)
            logging.info('refresh requested key_id=%s target=%s',kid,key)
    result=get(key,force=='1')
    if path.endswith('.svg'):
        data=svg(result,theme,style)
        mime='image/svg+xml'
    else:
        result['svg']=BASE+'/api/v1/languages.svg?'+urlencode(dict(repo=repo,branch=branch,theme=theme,style=style))
        data=json.dumps(result).encode()
        mime='application/json'
    headers=[('Vary','Authorization')]
    if public and not auth and result['cache']=='fresh':
        tag='"'+hashlib.sha256(data).hexdigest()+'"'
        headers.extend([('ETag',tag),('Cache-Control','public, max-age=30, must-revalidate')])
        if e.get('HTTP_IF_NONE_MATCH') in (tag,'*'):
            return respond(start,304,b'',headers=headers)
    return respond(start,200,data,mime,headers)

def application(e,start):
    try:
        return handle(e,start)
    except ValueError:
        status=400
    except PermissionError:
        status=403
    except Exception as exc:
        logging.error('unavailable: %s',type(exc).__name__)
        status=503
    return respond(start,status,b'{"error":"request failed"}')

if __name__=='__main__':
    mounted()
    if sys.argv[1:]==['worker']:
        worker()
    else:
        from waitress import serve
        logging.basicConfig(level=logging.INFO,format='%(asctime)s %(message)s',
                            handlers=[RotatingFileHandler(ROOT/'logs/service.log',maxBytes=MIB,backupCount=2)])
        logging.getLogger('waitress').setLevel(logging.CRITICAL)
        serve(application,host='127.0.0.1',port=int(os.getenv('STATS_PORT','8797')),
              threads=8,connection_limit=48,channel_timeout=12,cleanup_interval=3,
              max_request_header_size=16384,max_request_body_size=1024,
              trusted_proxy='127.0.0.1',trusted_proxy_headers={'x-forwarded-proto'},
              clear_untrusted_proxy_headers=True,ident='BlueBird')
