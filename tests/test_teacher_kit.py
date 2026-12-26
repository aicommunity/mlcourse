from pathlib import PurePosixPath
import csv
import io
import posixpath
import re
import subprocess
import sys
import zipfile

from mlcourse import __version__
from tools.pilot import FIELDS
from tools.teacher_kit import build


def test_teacher_kit_is_self_contained(tmp_path):
    with zipfile.ZipFile(build(tmp_path)) as pack:
        files=pack.namelist()
        assert len(set(files))==len(files)
        assert not any('synthetic' in p or 'review' in p or p.startswith('/') or '..' in PurePosixPath(p).parts
                       for p in files)
        assert sum(name.endswith('.csv') for name in files)==4
        for n in range(5,9):
            with io.TextIOWrapper(pack.open(f'sheets/group-{n}.csv'),encoding='utf-8-sig',newline='') as stream:
                header,*rows=csv.reader(stream, delimiter=';')
            assert tuple(header)==FIELDS
            assert len(rows)==n*16 and all(not any(row[4:]) for row in rows)
            assert all(row[3]==('0' if row[2]=='first' else '') for row in rows)
        for name in files:
            if not name.endswith('.html'):
                continue
            text=pack.read(name).decode()
            assert __version__ in text
            for href in re.findall(r'href="([^"]+)"',text):
                if href.startswith('https://'):
                    continue
                route,_,part=href.partition('#')
                path=posixpath.normpath(posixpath.join(posixpath.dirname(name),route)) if route else name
                assert path in files,(name,href)
                if part:
                    assert f'id="{part}"' in pack.read(path).decode(), (name,href)
            if name in ('docs/pilot/FOLLOWUP.html','docs/pilot/TASKS.html'):
                assert 'href=' not in text and 'SESSION' not in text
                assert text.count('<h2 ')==8
        pack.extractall(tmp_path)
    subprocess.run([sys.executable,'-I','tools/pilot.py','rehearse','--out','trial'],
                   cwd=tmp_path,check=True)
    assert (tmp_path/'trial/synthetic.md').is_file()
