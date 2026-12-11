import subprocess
import sys
from pathlib import Path


def test_env_script_generates_secret_and_preserves_settings(tmp_path):
    root = Path(__file__).resolve().parents[1]
    (tmp_path/'scripts').mkdir()
    (tmp_path/'scripts'/'init_env.py').write_text((root/'scripts'/'init_env.py').read_text())
    (tmp_path/'.env.example').write_text('JWT_SECRET=replace-with-generated-secret\n')
    (tmp_path/'.env').write_text('COOKIE_SECURE=true\nDATABASE_PATH=/data/existing.db\n')
    result = subprocess.run([sys.executable,str(tmp_path/'scripts'/'init_env.py')],capture_output=True,text=True,check=True)
    text = (tmp_path/'.env').read_text()
    assert 'COOKIE_SECURE=true' in text
    assert 'DATABASE_PATH=/data/existing.db' in text
    secret = text.split('JWT_SECRET=')[1].strip()
    assert len(secret)>=43 and secret not in result.stdout
    subprocess.run([sys.executable,str(tmp_path/'scripts'/'init_env.py')],capture_output=True,text=True,check=True)
    assert (tmp_path/'.env').read_text() == text
