"""State polling must remain bounded on a long-running booth controller."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def test_repeated_state_reads_and_writes_fit_a_small_file_descriptor_budget(tmp_path):
    program = '''
import gc,resource,sys
from pathlib import Path
from local_sre.store import Store
_,hard=resource.getrlimit(resource.RLIMIT_NOFILE)
resource.setrlimit(resource.RLIMIT_NOFILE,(min(128,hard),hard))
gc.disable()
store=Store(Path(sys.argv[1])/'state.sqlite3',{'count':0})
for n in range(400):
 assert store.read()['count']==n
 with store.transaction() as state:state['count']+=1
assert store.read()['count']==400
'''
    result = subprocess.run([sys.executable, '-c', program, str(tmp_path)],
                            env={'PATH': os.environ.get('PATH', ''), 'PYTHONPATH': str(ROOT / 'src')},
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
