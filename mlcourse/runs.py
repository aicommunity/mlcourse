"""Student programs run in persistent copies under the current OS account."""
from __future__ import annotations

import json
from contextvars import copy_context
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid

from . import process_tree
from .journal_schema import exception_name
from .submission import completion_file

# Seconds for one program. On a slow computer, the first import of scikit-learn
# alone can take more than 20. The Windows installer waits 65 for a running program.
TIME_LIMIT = 60

# A solution can exit normally during import or inside solve(). Require the
# checker itself to reach its last line. Keep this out of student stdout, which
# can be redirected or truncated and carries the numerical answer.
_CHECK_COMPLETE = """
from mlcourse.submission import completion_file as _completion_file
_completion_file(__file__).touch()
"""


def _plots(folder):
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ('.png', '.svg'))


class Jobs:
    def __init__(self,home,store=None):
        self.store=store
        self.home=Path(home)
        self.items={}
        self.lock=threading.Lock()
        self._process_lock=threading.Lock()
        self._active=None

    def start(self,key,aid,source,check='',attempt=None):
        with self.lock:
            if any(j['status']=='running' for j in self.items.values()):
                raise ValueError('Уже идёт вычисление. Дождитесь окончания или остановите его.')
            jid=uuid.uuid4().hex
            folder=self.home/'results'/key/jid
            folder.mkdir(parents=True)
            (folder/'solution.py').write_text(source,encoding='utf8')
            script='solution.py'
            if check:
                script='check.py'
                check+=_CHECK_COMPLETE
                (folder/script).write_text(check,encoding='utf8')
            env=dict(os.environ,PYTHONIOENCODING='utf-8',PYTHONUTF8='1',MPLBACKEND='Agg',
                     OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',
                     PYTHONPATH=str(Path(__file__).resolve().parents[1]))
            exe=Path(sys.executable)
            if exe.name.lower()=='pythonw.exe':exe=exe.with_name('python.exe')
            process=subprocess.Popen([str(exe),'-u',script],cwd=folder,env=env,stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,start_new_session=os.name!='nt',
                creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            process_tree.attach(process)
            item=dict(id=jid,unit=key,attempt=aid,status='running',output='',process=process,folder=folder,
                      checking=bool(check),source=source,start=time.monotonic())
            if self.store and attempt:
                try:self.store.start_run(item,attempt,check)
                except Exception:
                    process_tree.stop(process)
                    process.wait()
                    process.stdout.close()
                    raise
            self.items[jid]=item
            with self._process_lock:
                self._active=item
            item['worker']=threading.Thread(target=copy_context().run,args=(self.worker,item),daemon=True)
            item['worker'].start()
            return self.public(jid)

    def _interrupt(self,item,reason):
        # A child may still hold stdout after the original interpreter exits.
        # Own the entire tree until both EOF and exit, with just one stop reason.
        with self._process_lock:
            if self._active is not item:return
            self._active=None
            item['reason']=reason
            process_tree.stop(item['process'])

    def worker(self,item):
        p=item['process']
        timer=threading.Timer(TIME_LIMIT,lambda:self._interrupt(item,'timeout'))
        timer.daemon=True
        timer.start()
        try:
            buf=b''
            while data:=p.stdout.read1(8192):
                buf=(buf+data)[-65536:]
                item['output']=buf.decode('utf-8','replace')
            rc=p.wait()
            status='ok' if rc==0 else 'error'
        except OSError as err:
            item['output']+=str(err)
            status='error'
        finally:
            timer.cancel()
            with self._process_lock:
                if self._active is item:
                    self._active=None
                    process_tree.close_descendants(p)
            p.stdout.close()
        status=item.get('reason',status)
        if item['checking']:
            try:
                completion_file(item['folder']/'check.py').unlink()
            except FileNotFoundError:
                if status=='ok':
                    status='error'
                    item['output']+='\nПроверка не завершена. Убедитесь, что программа возвращает результат из solve и не завершает Python досрочно.\n'
            except OSError as err:
                if status=='ok':
                    status='error'
                    item['output']+='\nНе удалось подтвердить окончание проверки. '+str(err)+'\n'
        item['duration']=round(time.monotonic()-item['start'],3)
        # Remain busy until the durable result is visible, even with no polling tab.
        try:
            item['plots']=_plots(item['folder'])
            result=dict(self.public(item['id']),status=status)
            if self.store:
                self.store.finish_run(result)
                self.store.log(item['unit'],'run',item['duration'])
            (item['folder']/'output.txt').write_text(item['output'],encoding='utf8')
            (item['folder']/'run.json').write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')
            item.update(result)
        except Exception as exc:
            item.update(status='error',output='Ошибка записи результата: '+str(exc),write_error=True)
        if self.store and self.store.journal:
            code=None
            # A completed interpreter process may still yield a failed assessment.
            if status=='error' or item.get('write_error'):
                line=(item['output'].strip().splitlines() or [''])[-1]
                code='OSError' if item.get('write_error') else exception_name(line.partition(':')[0])
            self.store.journal.write('run',unit=item['unit'],status=status,duration=item['duration'],
                                     checking=item['checking'],job=item['id'],code=code)

    def public(self,jid):
        item=self.items[jid]
        out={k:v for k,v in item.items() if k not in ('process','folder','source','start','worker')}
        out.setdefault('plots',[])
        return out

    def stop(self,jid):
        self._interrupt(self.items[jid],'cancelled')
        return self.public(jid)

    def close(self):
        # Flush the last output and status before the tray process exits.
        with self.lock:
            for jid in list(self.items):self.stop(jid)
            for item in self.items.values():
                if item['worker'].is_alive():item['worker'].join(timeout=3)
