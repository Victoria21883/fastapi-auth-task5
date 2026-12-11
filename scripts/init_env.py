"""Create .env or add the missing JWT secret without overwriting OAuth keys."""
from pathlib import Path
import secrets
import re

root = Path(__file__).resolve().parents[1]
path = root / '.env'
text = path.read_text() if path.exists() else (root / '.env.example').read_text()
match = re.search(r'^JWT_SECRET=(.*)$', text, flags=re.MULTILINE)
if not match:
    text = text.rstrip() + '\nJWT_SECRET=' + secrets.token_urlsafe(48) + '\n'
elif not match[1].strip(" '\"") or match[1].strip(" '\"").startswith('replace-'):
    text = text[:match.start()] + 'JWT_SECRET=' + secrets.token_urlsafe(48) + text[match.end():]
else:
    print('Existing JWT_SECRET preserved; existing OAuth settings preserved.')
path.write_text(text)
path.chmod(0o600)
print('.env ready. The secret was not printed. Keep this file private.')
