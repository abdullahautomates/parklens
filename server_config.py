"""Load optional local credentials from outside the source tree."""
import os
from pathlib import Path


def load_server_secrets():
    if os.environ.get('PARKLENS_DISABLE_VOICE') == '1':
        os.environ.pop('ELEVENLABS_API_KEY', None)
        return
    if not os.environ.get('ELEVENLABS_API_KEY', '').strip():
        path = Path(os.environ.get('PARKLENS_ELEVENLABS_KEY_FILE',
                                   str(Path.home() / '.config/parklens/elevenlabs.key'))).expanduser()
        if path.is_file():
            os.environ['ELEVENLABS_API_KEY'] = path.read_text().strip()
