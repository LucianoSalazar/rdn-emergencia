"""Cache the original RDN city list's MET Norway forecast on the CI runner."""
import json
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from mirror import ROOT

NOW = datetime.now(timezone.utc)
URL = 'https://api.met.no/weatherapi/locationforecast/2.0/compact'


def describe(code):
    for fragment, icon, name in [('thunder','⛈️','Tormenta'),('snow','❄️','Nieve'),('sleet','🌨️','Aguanieve'),
                                 ('rain','🌧️','Lluvia'),('fog','🌫️','Niebla'),('partlycloudy','⛅','Parcialmente nublado'),
                                 ('fair','🌤️','Poco nuboso'),('clearsky','☀️','Despejado')]:
        if fragment in code:
            return icon, name
    return '☁️', 'Nublado'


def get_city(city, old):
    if old and datetime.fromisoformat(old['expires']) > NOW:
        return old
    name, lat, lon, tz = city
    headers = {'User-Agent':'RDN-Tiempo/2.0 https://lucianosalazar.github.io/rdn-emergencia/'}
    if old and old.get('last_modified'):
        headers['If-Modified-Since'] = old['last_modified']
    try:
        with urlopen(Request(f'{URL}?lat={lat}&lon={lon}', headers=headers), timeout=7) as response:
            raw = json.load(response)
            expiry = response.headers.get('Expires')
            last_modified = response.headers.get('Last-Modified')
    except HTTPError as error:
        if error.code == 304 and old:
            return old | {'expires':(NOW + timedelta(hours=2)).isoformat()}
        raise
    series = raw['properties']['timeseries']
    values = defaultdict(list)
    local = ZoneInfo(tz)
    today = NOW.astimezone(local).date()
    for entry in series:
        moment = datetime.fromisoformat(entry['time']).astimezone(local)
        if today <= moment.date() <= today + timedelta(days=4):
            values[moment.date()].append(entry['data']['instant']['details']['air_temperature'])
    current_entry = min(series,key=lambda item: abs(datetime.fromisoformat(item['time'])-NOW))
    current = current_entry['data']
    code = next((current[name]['summary']['symbol_code'] for name in ('next_1_hours','next_6_hours','next_12_hours') if name in current),'cloudy')
    icon, summary = describe(code)
    expiry_time = max(parsedate_to_datetime(expiry) if expiry else NOW, NOW + timedelta(hours=2))
    return {'name':name, 'timezone':tz, 'temp':round(current['instant']['details']['air_temperature']),
            'observed':raw['properties']['meta']['updated_at'], 'summary':summary, 'icon':icon,
            'days':[{'date':d.isoformat(),'max':round(max(temps)),'min':round(min(temps))} for d,temps in sorted(values.items())],
            'last_modified':last_modified, 'expires':expiry_time.isoformat()}


if __name__ == '__main__':
    path = ROOT / 'weather-state.json'
    current = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    cities = json.loads((ROOT / 'cities.json').read_text(encoding='utf-8'))
    for id, city in cities.items():
        try:
            current[id] = get_city(city, current.get(id))
        except (OSError, ValueError, KeyError) as error:
            print(f'Pronóstico de {city[0]} sin actualizar: {type(error).__name__}.')
        time.sleep(.2)
    path.write_text(json.dumps(current, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'{len(current)} ciudades con pronóstico guardado.')
