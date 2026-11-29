"""Build the offline Newsroom edition from public editorial data and local media."""
import argparse
import json
import re
import shutil
import unicodedata
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from build import clean_text, from_captures, parse_path, remember

ROOT = Path(__file__).resolve().parent
BASE = 'https://rdn.cl/'
NAV = [('Inicio', ''), ('Nacional', 'category/nacionak/'), ('Política', 'category/politica/'),
       ('Policial', 'category/policial/'), ('Internacional', 'category/internacional/'),
       ('Deportes', 'category/deportes/'), ('Magazine', 'category/cultura/'),
       ('Investiga', 'category/investiga/'), ('RDN Futuro', 'category/rdn-futuro/'),
       ('Fotoperiodismo', 'category/fotoperiodismo/'), ('Bajo la lupa', 'category/investiga/bajolalupa/'),
       ('RDN Tiempo', 'category/rdn-tiempo/')]
BRANDS = {'Magazine': ('magazine-block', 'rdn-magazine-oficial.png'),
          'Deportes': ('section-deportes', 'rdn-deportes-oficial.png'),
          'RDN Futuro': ('future-block', 'rdn-futuro-oficial.png'),
          'Bajo la lupa': ('lupa-block', 'bajo-la-lupa-oficial.png'),
          'Investiga': ('investiga-mirror', 'rdn-investiga-oficial.png')}
ALLOWED_BODY = {'p', 'h2', 'h3', 'h4', 'strong', 'b', 'em', 'i', 'blockquote', 'ul', 'ol', 'li',
                'a', 'br', 'hr', 'figure', 'figcaption', 'img', 'video', 'source', 'audio', 'sup', 'sub'}


def slug(label):
    plain = unicodedata.normalize('NFKD', label.casefold()).encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '-', plain).strip('-')


def label(value):
    return 'Bajo la lupa' if slug(value) == 'bajolalupa' else value


def category_path(name):
    return dict(NAV).get(name, f'category/{slug(name)}/')


def editorial_body(markup, relative, media, routes, news_path=''):
    soup = BeautifulSoup(markup, 'html.parser')
    for tag in soup.select('script, style, iframe, form, object, embed, template, svg, .sharedaddy, .jp-relatedposts, [hidden]'):
        if tag.parent:
            tag.decompose()
    for tag in list(soup.find_all(True)):
        if not tag.parent:
            continue
        if tag.name not in ALLOWED_BODY:
            tag.unwrap()
            continue
        attrs = tag.attrs
        tag.attrs = {}
        if tag.name in {'img', 'source', 'video', 'audio'}:
            local = media.get(public_media_url(attrs.get('src', '')))
            if not local:
                if tag.name == 'source' or tag.name == 'img' or not tag.find('source'):
                    tag.decompose()
                    continue
            else:
                tag['src'] = relative + local
            if tag.name == 'img':
                tag['alt'] = attrs.get('alt', '')
                tag['loading'] = 'lazy'
                tag['decoding'] = 'async'
                for key in ('width', 'height'):
                    if str(attrs.get(key, '')).isdigit():
                        tag[key] = attrs[key]
            if tag.name in {'audio', 'video'}:
                tag['controls'] = ''
                tag['preload'] = 'none'
        elif tag.name == 'a':
            href = attrs.get('href', '')
            url = urlsplit(href)
            route = url.path.strip('/')
            if href.startswith('#') and re.fullmatch(r'#[\w-]+', href):
                tag['href'] = href
            elif url.netloc in {'rdn.cl', 'www.rdn.cl'} and route + '/' in routes:
                tag['href'] = relative + route + '/'
            elif url.scheme == 'https' and url.hostname and not url.username:
                tag['href'] = href
                tag['rel'] = ['noopener', 'noreferrer']
            else:
                tag.unwrap()
    return str(soup)


def public_media_url(value):
    url = urlsplit(value)
    if url.scheme == 'https' and url.netloc in {'rdn.cl', 'www.rdn.cl'} and url.path.startswith('/wp-content/uploads/'):
        return BASE.rstrip('/') + url.path
    return None


def media_in(markup):
    soup = BeautifulSoup(markup, 'html.parser')
    return {url for tag in soup.select('img[src], video[src], audio[src], source[src]')
            if (url := public_media_url(tag['src']))}


def import_history(folder, rows):
    from_captures(folder, rows)
    home = BeautifulSoup((folder / 'hotfix_HOME_111.out').read_bytes(), 'html.parser')
    for file in sorted(folder.iterdir()):
        if file.suffix not in {'.out', '.html'} or not file.is_file():
            continue
        data = BeautifulSoup(file.read_bytes(), 'html.parser')
        main = data.find('main')
        if not main or not data.select_one('header.site-header'):
            continue
        for block in main.select('.rdn-card, .lead-story, .latest-panel li'):
            a = block.select_one('h1 a[href],h2 a[href],h3 a[href],time + div a[href],div > a[href]')
            if a and parse_path(a['href']):
                category = block.select_one('.rdn-kicker, time + div span')
                remember(rows, a['href'], clean_text(a), clean_text(category),
                         clean_text(block.select_one('.rdn-card__body p,.lead-overlay p')))
                key = parse_path(a['href'])[0]
                image = block.select_one('img[src]')
                if image and public_media_url(image['src']):
                    rows[key].setdefault('image', public_media_url(image['src']))
                    rows[key].setdefault('image_alt', image.get('alt', ''))
                stamp = block.select_one('time[datetime]')
                if stamp and len(stamp['datetime']) >= 16:
                    rows[key]['hour'] = stamp['datetime'][11:16]
        canon = data.select_one('link[rel=canonical]')
        article = data.select_one('.article-content')
        if canon and article and (path := parse_path(canon['href'])) and path[0] in rows:
            rows[path[0]]['html'] = editorial_body(str(article), '', {}, set(rows))
    hero = home.select_one('.lead-story h1 a[href]')
    featured = home.select('.featured-grid h3 a[href]')
    paths = [p[0] for a in featured if (p := parse_path(a['href']))]
    return {'hero': parse_path(hero['href'])[0] if hero and parse_path(hero['href']) else '', 'featured': paths}


def layout(title, main, relative='', body_class=''):
    nav = ''.join(f'<li><a href="{relative}{path or "index.html"}">{escape(name)}</a></li>' for name, path in NAV)
    return f'''<!doctype html><html lang="es-CL"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,follow">
<title>{escape(title)} | RDN Chile</title><link rel="stylesheet" href="{relative}assets/css/newsroom.css"><link rel="stylesheet" href="{relative}assets/mirror.css">
<script defer src="{relative}assets/js/newsroom.js"></script><script defer src="{relative}assets/mirror.js"></script></head>
<body class="{body_class}"><a class="screen-reader-text" href="#contenido">Saltar al contenido</a>
<header class="site-header"><div class="rdn-shell header-inner">
<a class="brand" href="{relative}index.html" aria-label="RDN Chile — Inicio"><img class="brand-logo" src="{relative}assets/img/rdn-logo-horizontal.png" width="1387" height="203" alt="Red de Noticias Chile"></a>
<button class="nav-toggle" type="button" aria-expanded="false" aria-controls="primary-nav"><span></span><span></span><span></span><b class="screen-reader-text">Menú</b></button>
<nav id="primary-nav" class="primary-nav" aria-label="Navegación principal"><ul>{nav}</ul></nav>
<button class="search-toggle" type="button" aria-expanded="false" aria-controls="header-search">Buscar</button></div>
<div id="header-search" class="header-search" hidden><div class="rdn-shell"><form class="search-form" role="search" method="get" action="{relative}buscar/">
<label><span class="screen-reader-text">Buscar noticias</span><input class="search-field" name="s" type="search" placeholder="Buscar …" required></label><button type="submit">Buscar</button></form></div></div></header>
<main id="contenido">{main}</main><footer class="site-footer"><div class="rdn-shell footer-grid">
<div class="footer-brand"><a href="{relative}index.html"><img src="{relative}assets/img/rdn-logo-institucional.png" alt="Red de Noticias Chile" width="280" height="141"></a><p>Información sin límites.</p></div>
<nav aria-label="Información institucional"><a href="{relative}quienes-somos/">Acerca de RDN</a> <a href="{relative}quienes-somos/nuestro-equipo/">Nuestro equipo</a></nav></div>
<div class="rdn-shell footer-bottom"><span>© RDN Chile</span><span>Edición espejo</span></div></footer></body></html>'''


def media_tag(row, prefix, mapping, eager=False):
    path = mapping.get(public_media_url(row.get('image', '')))
    if not path:
        return '<span class="rdn-placeholder" aria-hidden="true"></span>'
    return (f'<img src="{prefix}{path}" alt="{escape(row.get("image_alt", ""))}" '
            f'loading="{"eager" if eager else "lazy"}" decoding="async">')


def card(row, prefix, mapping, kind=''):
    url = prefix + row['path']
    cat = label(row.get('category', '')) or 'RDN Chile'
    excerpt = escape(row.get('excerpt', ''))
    kicker = f'<a class="rdn-kicker" href="{prefix}{category_path(cat)}">{escape(cat)}</a>' if cat != 'RDN Chile' else ''
    return f'''<article class="rdn-card {kind}"><a class="rdn-card__media" href="{url}" aria-label="{escape(row['title'])}">{media_tag(row, prefix, mapping)}</a>
<div class="rdn-card__body">{kicker}<h3><a href="{url}">{escape(row['title'])}</a></h3>{f'<p>{excerpt}</p>' if excerpt else ''}
<div class="rdn-meta"><time datetime="{row['date']}">{row['date']}</time>{'<span>Ficha de archivo</span>' if not row.get('html') and not row.get('paragraphs') else ''}</div></div></article>'''


def weather(prefix):
    return f'''<div class="tiempo-card"><div class="tiempo-card__header"><div class="tiempo-card__header-main"><h2><img class="tiempo-brand-logo" src="{prefix}assets/img/rdn-tiempo-logo.png" alt="RDN Tiempo" width="220" height="53"></h2><a class="tiempo-header-link" href="{prefix}category/rdn-tiempo/">Ver todo el pronóstico →</a></div></div>
<div class="mirror-weather" data-weather="{prefix}weather.json"><label>Ciudad <select aria-label="Ciudad del pronóstico"></select></label><p role="status">Consultando el pronóstico guardado…</p><div data-weather-days></div>
<small>Fuente: <a href="https://www.met.no/en">MET Norway</a> · datos procesados, <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></small></div></div>'''


def home(rows, mapping, editorial):
    by_path = {r['path']: r for r in rows}
    lead = by_path.get(editorial.get('hero')) or rows[0]
    featured = [by_path[p] for p in editorial.get('featured', []) if p in by_path and p != lead['path']]
    if not featured:
        featured = [r for r in rows if r != lead][:4]
    latest = ''.join(f'<li><time datetime="{r["date"]}">{escape(r.get("hour", r["date"][5:]))}</time><div><span>{escape(label(r.get("category", "")))}</span><a href="{r["path"]}">{escape(r["title"])}</a></div></li>' for r in rows[:6])
    cat = label(lead.get('category', ''))
    first = f'''<section class="live-strip"><div class="rdn-shell"><span>RDN</span><strong>Edición espejo · archivo hasta {rows[0]['date']}</strong><a href="#lo-ultimo">Ver ahora →</a></div></section>
<div class="rdn-shell hero-layout"><article class="lead-story"><a class="lead-media" href="{lead['path']}" aria-label="{escape(lead['title'])}">{media_tag(lead, '', mapping, True)}</a>
<div class="lead-overlay">{f'<a class="rdn-kicker" href="{category_path(cat)}">{escape(cat)}</a>' if cat else ''}<h1><a href="{lead['path']}">{escape(lead['title'])}</a></h1><p>{escape(lead.get('excerpt',''))}</p><div class="rdn-meta"><time datetime="{lead['date']}">{lead['date']}</time></div></div></article>
<aside id="lo-ultimo" class="latest-panel"><div class="section-heading compact"><h2>Lo último</h2><a href="archivo/">Todas</a></div><ol>{latest}</ol></aside></div>
<section class="rdn-shell editorial-block"><div class="section-heading"><h2>Destacados editoriales</h2></div><div class="card-grid featured-grid">{''.join(card(r,'',mapping) for r in featured[:4])}</div></section>'''
    blocks = []
    for name in ('Política', 'Nacional', 'Economía', 'Internacional', 'Deportes', 'Tendencias', 'RDN Futuro', 'Magazine', 'RDN Tiempo', 'Bajo la lupa', 'Investiga', 'Fotoperiodismo'):
        if name == 'RDN Tiempo':
            blocks.append(f'<section class="rdn-shell editorial-block tiempo-block">{weather("")}</section>')
            continue
        entries = [r for r in rows if label(r.get('category', '')) == name][:4]
        if not entries:
            continue
        css, logo = BRANDS.get(name, ('', ''))
        heading = f'<img class="section-brand" src="assets/img/{logo}" alt="{name}">' if logo else escape(name)
        blocks.append(f'''<section class="rdn-shell editorial-block section-block {css}"><div class="section-heading"><h2>{heading}</h2><a href="{category_path(name)}">Ver sección →</a></div>
<div class="section-grid">{card(entries[0], '', mapping, 'rdn-card--large')}<div class="section-secondary">{''.join(card(r,'',mapping,'rdn-card--compact') for r in entries[1:])}</div></div></section>''')
    return first + ''.join(blocks)


def build(rows, config, weather_data):
    out = ROOT / 'dist'
    staging = ROOT / '.dist-staging'
    if staging.exists():
        shutil.rmtree(staging)
    shutil.copytree(ROOT / 'theme-assets', staging / 'assets')
    for file in ('mirror.css', 'mirror.js'):
        shutil.copyfile(ROOT / file, staging / 'assets' / file)
    mapping = config.get('media', {})
    for local in set(mapping.values()):
        dest = staging / local
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / local, dest)
    rows = sorted(rows.values(), key=lambda r: (r['date'], r.get('hour',''), r['path']), reverse=True)
    if not rows or not any(r.get('paragraphs') or r.get('html') for r in rows):
        raise ValueError('No hay noticias completas: se conserva la edición publicada.')
    routes = {r['path'] for r in rows}

    def emit(route, title, fragment, body_class=''):
        relative = '../' * len(route.strip('/').split('/')) if route else ''
        dest = staging / route
        dest.mkdir(parents=True, exist_ok=True)
        (dest / 'index.html').write_text(layout(title, fragment, relative, body_class), encoding='utf-8')

    emit('', 'Red de Noticias Chile', home(rows, mapping, config.get('editorial', {})), 'home')
    groups = {n: [] for n, p in NAV if p and n != 'RDN Tiempo'}
    authors = {}
    for row in rows:
        cat = label(row.get('category', ''))
        if cat:
            groups.setdefault(cat, []).append(row)
        for name in row.get('categories', []):
            if name and label(name) != cat:
                group = groups.setdefault(label(name), [])
                if row not in group:
                    group.append(row)
        author = row.get('author', '')
        if author:
            authors.setdefault(author, []).append(row)
        relative = '../../../../'
        body = editorial_body(row.get('html', ''), relative, mapping, routes)
        if not body and row.get('paragraphs'):
            body = ''.join(f'<p>{escape(p)}</p>' for p in row['paragraphs'])
        if not body:
            body = '<p class="mirror-note">Ficha de archivo. El cuerpo de la noticia no está en las copias recuperadas.</p>'
        comments = f'''<section id="comentarios-rdn" class="rdn-comments"><header class="rdn-comments__header"><img src="{relative}assets/img/rdn-logo-horizontal.png" alt="Red de Noticias Chile" width="190" height="28"><div class="rdn-comments__intro"><h2>RDN te escucha</h2><p>Comenta, opina y súmate a la conversación.</p></div></header>
<p class="rdn-comments__closed">La edición espejo es de lectura. <a href="{BASE}{row['path']}#comentarios-rdn">Ver conversación en el sitio principal</a>.</p></section>'''
        if row.get('comments'):
            comments_markup = editorial_body(row['comments'], relative, {}, routes)
            comments = comments.replace('<p class="rdn-comments__closed">', f'<div class="rdn-comment-list">{comments_markup}</div><p class="rdn-comments__closed">', 1)
        cover = media_tag(row, relative, mapping, True)
        cover = f'<figure class="article-hero">{cover}</figure>' if cover.startswith('<img') else ''
        byline = f'<a rel="author" href="{relative}author/{slug(author)}/">{escape(author)}</a>' if author else ''
        emit(row['path'], row['title'], f'''<div class="rdn-shell article-page"><article><header class="article-header">{f'<a class="rdn-kicker" href="{relative}{category_path(cat)}">{escape(cat)}</a>' if cat else ''}
<h1>{escape(row['title'])}</h1><p class="article-deck">{escape(row.get('excerpt',''))}</p><div class="article-byline">{byline}<time datetime="{row['date']}">{row['date']}</time></div></header>{cover}<div class="article-layout"><div class="article-content">{body}</div><aside class="article-aside"><strong>RDN Chile</strong><p><a href="{BASE}{row['path']}">Ver publicación original ↗</a></p></aside></div></article>{comments}</div>''')

    def list_page(route, name, listing, extra=''):
        _, logo = BRANDS.get(name, ('', ''))
        chunks = [listing[i:i+24] for i in range(0,len(listing),24)] or [[]]
        route_at = lambda number: route if number == 1 else f'{route}page/{number}/'
        for number, chunk in enumerate(chunks, 1):
            current = route_at(number)
            prefix = '../' * len(current.strip('/').split('/'))
            branding = f'<div class="mirror-section-brand"><img src="{prefix}assets/img/{logo}" alt="" width="290"></div>' if logo else ''
            deck = ''.join(card(r, prefix, mapping) for r in chunk) or '<p class="mirror-note">Esta sección aún no tiene publicaciones recuperadas.</p>'
            previous = f'<a href="{prefix}{route_at(number-1)}">← Anterior</a>' if number > 1 else ''
            following = f'<a href="{prefix}{route_at(number+1)}">Siguiente →</a>' if number < len(chunks) else ''
            emit(current, name, f'''<div class="rdn-shell listing-page"><header class="page-header"><nav class="breadcrumbs" aria-label="Migas de pan"><a href="{prefix}index.html">Inicio</a><span>›</span>{escape(name)}</nav>{branding}<h1>{escape(name)}</h1></header>{extra if number == 1 else ''}<div class="card-grid archive-grid">{deck}</div><nav class="mirror-pagination" aria-label="Paginación">{previous}{following}</nav></div>''')

    for name, listing in groups.items():
        if name != 'RDN Tiempo':
            list_page(category_path(name), name, listing)
    list_page('category/rdn-tiempo/', 'RDN Tiempo', groups.get('RDN Tiempo', []), weather('../../'))
    for author, listing in authors.items():
        list_page(f'author/{slug(author)}/', author, listing)
    list_page('archivo/', 'Archivo de publicaciones', rows)
    emit('buscar/', 'Buscar', '<div class="rdn-shell listing-page"><header class="page-header"><h1>Buscar</h1></header><div data-search="../search-index.json" class="archive-grid" aria-live="polite"><p>Preparando los resultados…</p></div></div>')
    for route, heading in [('quienes-somos/', 'Acerca de RDN'), ('quienes-somos/nuestro-equipo/', 'Nuestro equipo')]:
        institutional = editorial_body(config.get('institutional', {}).get(route, ''), '../' * len(route.strip('/').split('/')), mapping, routes)
        message = institutional or f'<p><a href="{BASE}{route}">Ver información institucional en RDN.cl</a></p>'
        emit(route, heading, f'<div class="rdn-shell article-page"><h1>{heading}</h1><div class="article-content">{message}</div></div>')
    (staging / 'search-index.json').write_text(json.dumps([{k:r.get(k,'') for k in ('path','title','category','excerpt','date')} for r in rows], ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    (staging / 'weather.json').write_text(json.dumps(weather_data, ensure_ascii=False), encoding='utf-8')
    (staging / 'edicion.json').write_text(json.dumps({'articulos_completos':sum(bool(r.get('html') or r.get('paragraphs')) for r in rows), 'fichas':sum(not (r.get('html') or r.get('paragraphs')) for r in rows), 'fecha_mas_reciente':rows[0]['date'], 'origen_verificado':config.get('complete',False), 'multimedia':len(mapping)}, ensure_ascii=False), encoding='utf-8')
    if out.exists():
        shutil.rmtree(out)
    staging.rename(out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--captures', type=Path)
    args = parser.parse_args()
    snapshot = ROOT / 'publicaciones.json'
    rows = json.loads(snapshot.read_text(encoding='utf-8'))
    metadata = ROOT / 'mirror-state.json'
    config = json.loads(metadata.read_text(encoding='utf-8')) if metadata.is_file() else {}
    if args.captures:
        config['editorial'] = import_history(args.captures, rows)
        config['institutional'] = {}
        for route, name in [('quienes-somos/', 'hotfix_ACERCA_111.out'), ('quienes-somos/nuestro-equipo/', 'hotfix_EQUIPO_111.out')]:
            doc = BeautifulSoup((args.captures / name).read_bytes(), 'html.parser')
            if box := doc.select_one('main .article-content, main .entry-content, main .institution-copy'):
                config['institutional'][route] = editorial_body(str(box), '', {}, set(rows))
        snapshot.write_text(json.dumps(rows, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        metadata.write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    wx = ROOT / 'weather-state.json'
    build(rows, config, json.loads(wx.read_text(encoding='utf-8')) if wx.is_file() else {})
