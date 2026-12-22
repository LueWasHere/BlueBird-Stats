import concurrent.futures as futures
import json, tempfile, unittest, time, subprocess
from unittest.mock import patch
from xml.etree import ElementTree as ET
from pathlib import Path
import stats as s

key=('LueWasHere/BlueBird','master')

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=s.ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)
        p=patch.object(s,'CACHE',self.path)
        p.start()
        self.addCleanup(p.stop)
        s.memory.clear()
        s.retry.clear()

    def test_storage(self):
        s.mounted()
        with self.assertRaises(RuntimeError):
            s.mounted(self.path)
        with patch.object(Path,'is_mount',return_value=False),patch.object(s,'refresh') as fn:
            with self.assertRaises(RuntimeError):
                s.get(key)
            fn.assert_not_called()
            self.assertEqual(list(self.path.iterdir()),[])

    def test_allowlist(self):
        for repo,b in [('owner/other','master'),(key[0],'other'),('https://evil','master'),
                       ('../a','main'),(key[0],'--upload-pack'),(key[0],'a/../b'),(key[0],'a;id')]:
            with self.assertRaises((PermissionError,ValueError)):
                s.validate(repo,b)

    def test_tree(self):
        def git(*args):
            return subprocess.check_output(['git',*args],cwd=self.path)
        git('init','-q')
        for name in ['vendor/x.c','build/a.c','docs/a.py','a.min.js','skip.c','gen.c','a.bb','force.zz','ignored.md','x.bb']:
            f=self.path/name
            f.parent.mkdir(exist_ok=True)
            f.write_bytes(b'abc\ndef')
        (self.path/'binary.bb').write_bytes(b'abc\0def')
        (self.path/'link.bb').symlink_to('/etc/passwd')
        (self.path/'.gitattributes').write_text('skip.c linguist-vendored\ngen.c linguist-generated\nforce.zz linguist-language=BlueBird\nx.bb linguist-detectable=false\n')
        git('add','.')
        git('-c','user.name=test','-c','user.email=test@example.invalid','commit','-qm','fixture')
        (self.path/'a.bb').write_text('changed')
        (self.path/'untracked.bb').write_text('ignored')
        r=s.analyze(self.path,*key,'HEAD',time.monotonic()+5)
        self.assertEqual(r['totals'],dict(bytes=14,lines=4,files=2))
        self.assertEqual(r['languages'][0]['language'],'BlueBird')
        self.assertEqual(r['languages'][0]['percentage'],100)

    def test_dedup_and_outage(self):
        with patch.object(s,'isolated',return_value=dict(commit='f'*40,methodology=s.VERSION)) as fn:
            with futures.ThreadPoolExecutor(12) as pool:
                self.assertTrue(all(x['cache']=='fresh' for x in pool.map(s.get,[key]*24)))
            s.memory.clear()
            s.get(key)
            self.assertEqual(fn.call_count,1)
            with patch.dict(s.CFG,refresh=0):
                fn.side_effect=OSError
                self.assertEqual(s.get(key)['cache'],'stale')
                self.assertEqual(s.get(key)['cache'],'stale')
                self.assertEqual(fn.call_count,2)
                with self.assertRaises(RuntimeError):
                    s.get((key[0],'main'))

    def test_change(self):
        old=dict(commit='f'*40,methodology=s.VERSION)
        with patch.object(s,'git',return_value=b'f'*40),patch.object(s,'analyze') as analyze:
            self.assertIs(s.refresh(self.path,key,old),old)
            analyze.assert_not_called()
            old['commit']='a'*40
            s.refresh(self.path,key,old)
            analyze.assert_called_once()

    def test_svg(self):
        for theme in ('dark','light','transparent'):
            for style in ('bar','table'):
                r=dict(repo='<script>',branch='<script>',commit='a'*40,cache='stale',languages=[])
                img=s.svg(r,theme,style)
                ET.fromstring(img)
                self.assertIn(b'STALE',img)
                self.assertNotIn(b'<script>',img)

    def test_limits(self):
        limits=s.Limits()
        self.assertTrue(limits.allow("one",1))
        self.assertFalse(limits.allow("one",1))
        self.assertTrue(limits.allow("two",1))
        with patch.object(s,'git',return_value=b'100644 blob oid 999999999\tbig.bb\0'):
            with self.assertRaisesRegex(RuntimeError,'blob limit'):
                s.analyze(self.path,*key,'HEAD',time.monotonic()+5)
        with patch.dict(s.CFG,diskMiB=0),patch.object(s,'git',return_value=b'a'*40):
            def fake(path,end,*args):
                if 'fetch' in args:
                    (path/'test.pack').write_bytes(b'123')
                return b'a'*40
            with patch.object(s,'git',side_effect=fake):
                with self.assertRaisesRegex(RuntimeError,'storage limit'):
                    s.refresh(self.path,key,None)
                self.assertFalse((self.path/'repo.git').exists())
