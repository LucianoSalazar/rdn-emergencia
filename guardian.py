"""Check the RDN origin and preserve a public snapshot when it is available."""
import json
import os
import subprocess
import sys
import time
from urllib.request import Request, urlopen

ORIGIN = 'https://rdn.cl/'
INCIDENT_TITLE = 'RDN Guardian: interrupción del sitio principal'


def healthy():
    try:
        with urlopen(Request(ORIGIN, headers={'User-Agent': 'RDN-Guardian/2.0'}), timeout=9) as response:
            html = response.read(180000).lower()
            return response.status == 200 and any(marker in html for marker in (
                b'/wp-content/themes/rdn-newsroom/', b'red de noticias chile', b'rdn.cl/wp-content/'))
    except (OSError, ValueError):
        return False


def gh(*args):
    return subprocess.check_output(['gh', *args], text=True, timeout=30)


def report(online):
    opened = json.loads(gh('issue', 'list', '--state', 'open', '--limit', '40', '--json', 'number,title'))
    incident = next((x for x in opened if x['title'] == INCIDENT_TITLE), None)
    if not online and not incident:
        gh('issue', 'create', '--title', INCIDENT_TITLE, '--body',
           'Dos comprobaciones consecutivas desde GitHub Actions no recibieron una portada válida de https://rdn.cl/. La edición de emergencia conserva su última copia publicada.')
    elif online and incident:
        gh('issue', 'close', str(incident['number']), '--comment',
           'Dos comprobaciones externas volvieron a recibir una portada válida. La sincronización de publicaciones se verifica por separado.')


if __name__ == '__main__':
    first = healthy()
    time.sleep(5)
    second = healthy()
    print(f'Comprobaciones del origen: {first}, {second}')
    if first == second and os.environ.get('GITHUB_ACTIONS') == 'true':
        report(second)
    if first and second:
        try:
            refresh = subprocess.run([sys.executable, 'sync_mirror.py'], timeout=1200)
        except subprocess.TimeoutExpired:
            print('::warning::La captura excedió el tiempo disponible. Se conserva la copia anterior.')
        else:
            if refresh.returncode:
                print('::warning::La sincronización no pasó las verificaciones. Se conserva la copia anterior.')
