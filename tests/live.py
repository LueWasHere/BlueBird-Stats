"""Run from the project root with python3 -B -m tests.live on an isolated checkout."""
import collections, tarfile, urllib.request, tempfile
from pathlib import Path
import stats
from unittest.mock import patch
repo='LueWasHere/BlueBird'
data={}
with tempfile.TemporaryDirectory(dir=stats.ROOT) as tmp, patch.object(stats,"isolated",stats.refresh):
    stats.CACHE=Path(tmp)
    for branch in ('master','dev','main'):
        data[branch]=stats.get((repo,branch))
        print(branch,data[branch]['commit'])
for branch,r in data.items():
    counts=collections.defaultdict(lambda:[0,0,0])
    with urllib.request.urlopen('https://codeload.github.com/'+repo+'/tar.gz/'+r['commit'],timeout=20) as response, tarfile.open(fileobj=response,mode='r|gz') as tar:
        for member in tar:
            if not member.isfile():continue
            f=Path(member.name)
            lang='Makefile' if f.name=='Makefile' else {'.h':'C','.c':'C','.py':'Python','.bb':'BlueBird','.sh':'Shell'}.get(f.suffix)
            if lang:
                row=counts[lang]
                row[0]+=member.size
                row[1]+=1
                row[2]+=sum(1 for _ in tar.extractfile(member))
    print(branch,dict(counts))
    assert counts=={x['language']:[x['bytes'],x['files'],x['lines']] for x in r['languages']}
