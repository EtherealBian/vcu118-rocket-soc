"""Short Windows-only subprocess tests; not Vivado, STA or hardware."""
import datetime
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import unittest

TOOL=Path(__file__).resolve().parents[1]/'scripts/run-build-until.py'

class DeadlineTests(unittest.TestCase):
    def test_offset_required(self):
        instant=runpy.run_path(str(TOOL))['instant']
        with self.assertRaises(ValueError): instant('2026-12-01T09:00:00')
        self.assertEqual(instant('2026-12-01T09:00:00+08:00'),instant('2026-12-01T01:00:00+00:00'))

    @unittest.skipUnless(sys.platform=='win32','requires Windows job objects')
    def test_own_tree_only(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            def invoke(seconds,name,command,code,status):
                end=(datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(seconds=seconds)).isoformat()
                r=subprocess.run([sys.executable,str(TOOL),end,str(root/name),'--',sys.executable,'-c',command],timeout=25)
                self.assertEqual(r.returncode,code)
                rows=[json.loads(l) for l in (root/name/'state.jsonl').read_text().splitlines()];self.assertEqual(rows[-1]['status'],status)
            def mark(path):return 'import pathlib;pathlib.Path('+repr(str(path))+').touch()'
            early=root/'started';late=root/'late';outside=root/'unrelated'
            invoke(-1,'expired',mark(early),124,'expired_before_launch');self.assertFalse(early.exists())
            invoke(8,'normal',mark(early),0,'finished');self.assertTrue(early.exists());early.unlink()
            sub=mark(early)+';import time;time.sleep(5);'+mark(late)
            cmd='import sys,subprocess,time;subprocess.Popen([sys.executable,"-c",'+repr(sub)+']);time.sleep(15)'
            trusted=subprocess.Popen([sys.executable,'-c','import time;time.sleep(6);'+mark(outside)])
            try:
                invoke(2,'timed',cmd,124,'stopped_at_cutoff');self.assertEqual(trusted.wait(timeout=10),0)
                self.assertTrue(early.exists()); self.assertTrue(outside.exists()); self.assertFalse(late.exists())
            finally:
                if trusted.poll() is None:trusted.terminate();trusted.wait()
if __name__=='__main__':unittest.main()
