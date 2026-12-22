import json, urllib.request as url, urllib.error, sys, concurrent.futures, xml.etree.ElementTree as ET
base='http://127.0.0.1:'+sys.argv[1]+'/api/v1/'
class NoRedirect(url.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None
client=url.build_opener(NoRedirect)
def fetch(path,headers=None):
    try:
        with client.open(url.Request(base+path,headers=headers or {}),timeout=35) as r:
            return r.status,r.headers,r.read()
    except urllib.error.HTTPError as e:
        return e.code,e.headers,e.read()
assert fetch('health')[0]==200
q='?repo=LueWasHere/BlueBird&branch=master'
status,h,data=fetch('languages.json'+q)
assert status==200 and json.loads(data)['cache']=='fresh'
sha=json.loads(data)['commit']
assert fetch('languages.json'+q,{'If-None-Match':h['ETag']})[0]==304
def check(i):
    path='languages.svg'+q+'&theme='+('dark' if i%2 else 'light')
    status,h,data=fetch(path,{'CF-Connecting-IP':'192.0.2.1','X-Forwarded-Proto':'https'})
    assert status==200 and h['Content-Type']=='image/svg+xml' and sha[:8].encode() in data
    ET.fromstring(data)
with concurrent.futures.ThreadPoolExecutor(8) as pool:
    list(pool.map(check,range(24)))
assert fetch('languages.json?branch=dev')[0]==401
assert fetch('languages.json?branch=main')[0]==401
assert fetch('languages.json?branch=master&refresh=1')[0]==401
assert fetch('languages.svg'+q,{'CF-Connecting-IP':'192.0.2.1','X-Forwarded-Proto':'http'})[0]==308
print('health, fresh master, ETag, 24 concurrent SVGs, private branches, force authorization, HTTPS OK',sha)
