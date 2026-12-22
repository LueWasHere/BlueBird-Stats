import stats, tempfile, subprocess
from pathlib import Path
from unittest.mock import patch

with tempfile.TemporaryDirectory(dir=stats.ROOT) as d, patch.object(stats,"isolated",stats.refresh):
    stats.CACHE=Path(d)
    for key in sorted(stats.KEYS):
        r=stats.get(key)
        print(key,r['commit'])
        with patch.dict(stats.CFG,refresh=0),patch.object(stats,'analyze',side_effect=AssertionError):
            assert stats.get(key)==r
    subprocess.run(['du','-sh',d],check=True)
