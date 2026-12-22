import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import stats as s
import credentials as c

class API(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(dir=s.ROOT)
        self.addCleanup(temp.cleanup)
        db=patch.object(c,'DB',Path(temp.name)/'auth/db')
        db.start()
        self.addCleanup(db.stop)
        for name in ['clients','global_limit','quotas']:
            getattr(s,name).rows.clear()

    def call(self,q='',token='',**kw):
        e=dict(REQUEST_METHOD='GET',QUERY_STRING=q,PATH_INFO='/api/v1/languages.json',REMOTE_ADDR='127.0.0.1')
        if token:
            e['HTTP_AUTHORIZATION']='Bearer '+token
        e.update(kw)
        headers={}
        def start(status,h):
            headers.update(h)
            headers['status']=int(status.split()[0])
        with patch.object(s,'get',return_value=dict(cache='fresh')):
            data=b''.join(s.application(e,start))
        return headers['status'],headers,data

    def test_permissions(self):
        self.assertEqual(self.call('branch=dev')[0],401)
        self.assertEqual(self.call('branch=dev&key=redacted')[0],400)
        self.assertEqual(self.call('repo=other/repo')[0],403)
        self.assertEqual(self.call('branch=master')[0],200)
        self.assertEqual(self.call('branch=master&refresh=1')[0],401)
        kid,key=c.issue('test','read',5,1)
        code,h,body=self.call('branch=dev',key)
        self.assertEqual(code,200)
        self.assertIn('no-store',h['Cache-Control'])
        self.assertNotIn(key.encode(),body)
        self.assertNotIn(key.encode(),c.DB.read_bytes())
        self.assertEqual(self.call('refresh=1',key)[0],403)
        other,new=c.issue('test','refresh',10,2,replace=kid)
        self.assertEqual(self.call('branch=dev',key)[0],401)
        self.assertEqual(self.call('refresh=1',new)[0],200)
        self.assertEqual(self.call('refresh=1',new)[0],429)
        with c.connection() as db:
            c.revoke(db,other)
        self.assertEqual(self.call('branch=dev',new)[0],401)

    def test_expiry(self):
        kid,key=c.issue('test','read',1,1)
        self.assertEqual(self.call('branch=main',key)[0],200)
        self.assertEqual(self.call('branch=main',key)[0],429)
        with patch.object(c.time,'time',return_value=9999999999):
            self.assertIsNone(c.authenticate('Bearer '+key))

    def test_transport(self):
        with patch.object(s,'BASE','https://example.org'):
            args={'HTTP_CF_CONNECTING_IP':'192.0.2.1','wsgi.url_scheme':'http'}
            code,h,_=self.call('branch=master',**args)
            self.assertEqual(code,308)
            self.assertTrue(h['Location'].startswith('https://example.org/'))
            self.assertEqual(self.call(token='invalid',**args)[0],400)
            self.assertEqual(self.call(REQUEST_METHOD='POST')[0],405)
