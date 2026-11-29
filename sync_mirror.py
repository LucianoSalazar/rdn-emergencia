"""Fetch a verified public WordPress snapshot without altering the origin."""
import hashlib
import io
import json
import re
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from bs4 import BeautifulSoup
from PIL import Image, ImageOps

from build import clean_text, parse_path
from mirror import BASE, ROOT, media_in, public_media_url

API = BASE + 'wp-json/wp/v2/'
USER_AGENT = 'RDN-Guardian/2.0 (+https://rdn.cl/)'


class SameHost(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != 'https' or target.hostname != urlsplit(req.full_url).hostname or target.username:
            raise ValueError('Redirección fuera del host autorizado.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit=12_000_000, extra_headers=None):
    headers = {'User-Agent': USER_AGENT} | (extra_headers or {})
    with build_opener(SameHost()).open(Request(url, headers=headers), timeout=12) as result:
        content = result.read(limit + 1)
        if len(content) > limit or result.status != 200:
            raise ValueError('Falló la descarga o superó el tamaño admitido.')
        return content, result.headers


def wp_list(resource, **params):
    options = dict(per_page=100, order='asc', orderby='id', **params)
    first, headers = fetch(API + resource + '?' + urlencode(options | {'page': 1}))
    count, pages = int(headers['X-WP-Total']), int(headers['X-WP-TotalPages'])
    if pages < 0 or pages > 250 or pages != (count + 99) // 100:
        raise ValueError(f'Paginación no válida para {resource}.')
    rows = json.loads(first)
    if not isinstance(rows,list) or len(rows) != min(count,100):
        raise ValueError(f'Primera página incompleta de {resource}.')
    for number in range(2, pages + 1):
        time.sleep(.25)
        data, page_headers = fetch(API + resource + '?' + urlencode(options | {'page': number}))
        page = json.loads(data)
        if not isinstance(page,list) or len(page) != min(100,count - 100*(number-1)) or int(page_headers['X-WP-Total']) != count or int(page_headers['X-WP-TotalPages']) != pages:
            raise ValueError(f'El catálogo cambió durante la lectura de {resource}.')
        rows.extend(page)
    ids = [row['id'] for row in rows]
    if len(ids) != count or ids != sorted(set(ids)):
        raise ValueError(f'Inventario incompleto o duplicado de {resource}.')
    return rows


def check_home():
    source, _ = fetch(BASE, limit=2_500_000)
    doc = BeautifulSoup(source, 'html.parser')
    lead = doc.select_one('.lead-story h1 a[href]')
    if not doc.select_one('.site-header') or not doc.select_one('main#contenido') or not lead:
        raise ValueError('El origen no devuelve una portada Newsroom válida.')
    paths = [parsed[0] for a in doc.select('.featured-grid h3 a[href]') if (parsed := parse_path(a['href']))]
    return {'hero': (parse_path(lead['href']) or ['', ''])[0], 'featured': paths}


def read_article(row, categories):
    canonical = parse_path(row['link'])
    if canonical is None:
        raise ValueError('El origen devolvió un enlace editorial no admitido.')
    html, _ = fetch(row['link'], limit=3_500_000)
    doc = BeautifulSoup(html, 'html.parser')
    body = doc.select_one('main .article-content')
    head = doc.select_one('main .article-header h1')
    uri = doc.select_one('link[rel=canonical]')
    if not body or not head or not uri or parse_path(uri['href']) != canonical:
        raise ValueError(f'Captura no válida del artículo {row["id"]}.')
    approved = doc.select_one('.rdn-comment-list')
    if approved:
        for item in approved.select('.rdn-comment__pending, .unapproved, .comment-awaiting-moderation'):
            if item.parent:
                item.decompose()
    for tag in body.select('script,style,iframe,form,object,embed,.sharedaddy,.jp-relatedposts,[hidden]'):
        if tag.parent:
            tag.decompose()
    names = [categories[item]['name'] for item in row['categories'] if item in categories]
    image = doc.select_one('.article-hero img[src]')
    when = doc.select_one('.article-byline time[datetime]')
    if not clean_text(body) and not media_in(str(body)):
        raise ValueError(f'Artículo vacío: {row["id"]}.')
    # Persist only the independently whitelisted public fields. The renderer also
    # sanitizes at output, after resolving local media and article links.
    body_markup = redact_fragment(body)
    comments_markup = redact_fragment(approved) if approved else ''
    display_category = clean_text(doc.select_one('.article-header .rdn-kicker')) or (names[0] if names else '')
    return {'id':row['id'], 'path':canonical[0], 'date':canonical[1],
            'hour':when['datetime'][11:16] if when else '', 'title':clean_text(head),
            'excerpt':clean_text(doc.select_one('.article-deck')),
            'author':clean_text(doc.select_one('.article-byline [rel=author]')),
            'category':display_category.lstrip('#').strip(), 'categories':names,
            'image':public_media_url(image['src']) or '' if image else '',
            'image_alt':image.get('alt','') if image else '', 'html':body_markup,
            'comments':comments_markup, 'modified_gmt':row['modified_gmt']}


def redact_fragment(fragment):
    from mirror import ALLOWED_BODY
    doc = BeautifulSoup(str(fragment), 'html.parser')
    for tag in doc.select('script,style,iframe,form,object,embed,svg,[hidden],.rdn-comment__reply'):
        if tag.parent:
            tag.decompose()
    for tag in doc.find_all(True):
        if tag.name not in ALLOWED_BODY:
            tag.unwrap()
        else:
            approved = {'a':{'href'},'img':{'src','alt','width','height'},'video':{'src'},'audio':{'src'},'source':{'src'}}
            tag.attrs = {k:v for k,v in tag.attrs.items() if k in approved.get(tag.name,set())}
            for key in ('href','src'):
                if key in tag.attrs:
                    value = tag[key]
                    url = urlsplit(value)
                    if key == 'src' and not public_media_url(value):
                        del tag[key]
                    elif key == 'href' and (url.scheme != 'https' or not url.hostname or url.username or url.query):
                        del tag[key]
    return str(doc)


def download_media(url, pending):
    data, headers = fetch(url, limit=24_000_000)
    kind = headers.get_content_type()
    if kind in {'image/jpeg','image/png','image/webp','image/avif','image/gif'}:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > 45_000_000:
                raise ValueError('Fotografía demasiado grande para optimización en memoria.')
            if getattr(image,'is_animated',False):
                ext = {'image/gif':'gif','image/webp':'webp','image/png':'png','image/avif':'avif'}[kind]
            else:
                orientation = ImageOps.exif_transpose(image)
                orientation.thumbnail((1600,1600), Image.Resampling.LANCZOS)
                optimized = io.BytesIO()
                orientation.convert('RGBA' if 'A' in orientation.getbands() else 'RGB').save(optimized, 'WEBP', quality=84)
                data = optimized.getvalue()
                ext = 'webp'
    else:
        ext = {'video/mp4':'mp4','video/webm':'webm','audio/mpeg':'mp3','audio/ogg':'ogg'}.get(kind)
        if not ext:
            raise ValueError(f'Formato multimedia no admitido: {kind}.')
    local = 'media/' + hashlib.sha256(data).hexdigest() + '.' + ext
    (pending / Path(local).name).write_bytes(data)
    return local


def synchronize():
    previous = json.loads((ROOT / 'publicaciones.json').read_text(encoding='utf-8'))
    config_path = ROOT / 'mirror-state.json'
    config = json.loads(config_path.read_text(encoding='utf-8'))
    editorial = check_home()
    fields = 'id,modified_gmt,link,categories'
    inventory = wp_list('posts', _fields=fields, status='publish')
    if not inventory or (config.get('complete') and len(inventory) < len(previous) * .85):
        raise ValueError('Inventario vacío o reducción masiva; se conserva el último respaldo válido.')
    if not config.get('complete') and len(inventory) < len(previous):
        raise ValueError('El inventario es menor que el material recuperado.')
    categories = {row['id']:row for row in wp_list('categories', _fields='id,name,slug,link')}
    old = {item.get('id'):item for item in previous.values() if item.get('id')}
    queued = ROOT / '.mirror-candidate'
    queued.mkdir(exist_ok=True)
    pending = queued / 'media'
    pending.mkdir(exist_ok=True)
    known_media = config.get('media',{})
    media = {}
    now = {}
    for row in inventory:
        saved = old.get(row['id'])
        path = parse_path(row['link'])
        if saved and path and saved['path'] == path[0] and saved['modified_gmt'] == row['modified_gmt']:
            item = saved
        else:
            time.sleep(.2)
            item = read_article(row, categories)
        if item['path'] in now:
            raise ValueError('Dos artículos comparten la misma URL.')
        now[item['path']] = item
        refs = media_in(item['html'])
        if item.get('image'):
            refs.add(item['image'])
        for url in sorted(refs):
            if url in media:
                continue
            if url in known_media and (ROOT / known_media[url]).is_file():
                media[url] = known_media[url]
            else:
                time.sleep(.15)
                media[url] = download_media(url, pending)
    if wp_list('posts', _fields=fields, status='publish') != inventory or editorial.get('hero') not in now:
        raise ValueError('El catálogo cambió durante la copia o quedó fuera la noticia principal.')
    # Protect the hosting plan and preserve the currently deployed edition.
    def bytes_for(path):
        live = ROOT / path
        return (live if live.is_file() else pending / Path(path).name).stat().st_size
    total_bytes = sum(bytes_for(path) for path in set(media.values()))
    if total_bytes > 700_000_000:
        raise ValueError('El archivo multimedia requiere un alojamiento de mayor capacidad.')
    import shutil
    target = ROOT / 'media'
    target.mkdir(exist_ok=True)
    for path in set(media.values()):
        filename = Path(path).name
        if not (target / filename).is_file():
            shutil.copyfile(pending / filename, target / filename)
    config.update(complete=True, editorial=editorial, media=media)
    for file, data in [('publicaciones.json',now), ('mirror-state.json',config)]:
        candidate = queued / file
        candidate.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)+'\n',encoding='utf-8')
        candidate.replace(ROOT / file)
    print(f'Inventario verificado dos veces: {len(now)} publicaciones y {len(media)} referencias multimedia.')


if __name__ == '__main__':
    synchronize()
