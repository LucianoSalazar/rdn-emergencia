"""Generate a read-only, public-only mirror from saved RDN pages or its public API."""
import argparse
import json
import re
import shutil
from datetime import date
from html import escape
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
ARTICLE = re.compile(r"^/(20\d\d)/(\d\d)/(\d\d)/([\w-]+)/?$", re.ASCII)


def parse_path(value):
    url = urlsplit(value)
    if url.scheme != 'https' or url.netloc not in {'rdn.cl', 'www.rdn.cl'}:
        return None
    match = ARTICLE.fullmatch(url.path)
    if not match:
        return None
    year, month, day, slug = match.groups()
    try:
        published = date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return None
    return '/'.join((year, month, day, slug)) + '/', published


def clean_text(node):
    return node.get_text(' ', strip=True) if node else ''


def content_blocks(node):
    if not node:
        return []
    for item in node.select('script, style, form, iframe, .sharedaddy, .jp-relatedposts, .wp-block-embed, .elementor-share-buttons, [hidden]'):
        item.decompose()
    return [clean_text(el) for el in node.select('p, h2, h3, li, figcaption')
            if not el.find_parent(['li', 'p']) and clean_text(el)]


def remember(index, url, title, category='', excerpt='', paragraphs=None, author=''):
    parsed = parse_path(url)
    if not parsed or not title:
        return
    route, published = parsed
    row = index.setdefault(route, {'path': route, 'date': published, 'title': title})
    if category and not row.get('category'):
        row['category'] = category.lstrip('#').strip()
    if excerpt and not row.get('excerpt'):
        row['excerpt'] = excerpt
    if paragraphs:
        row.update(title=title, paragraphs=paragraphs, author=author)


def from_captures(folder, index):
    captures = ('smoke_POST_110.html', 'verify_Noticia.html', 'final_Noticia.html',
                'smoke_HOME_110.html', 'final_Home.html', 'verify_Home.html',
                'smoke_CATEGORY_110.html', 'final_Categoria.html', 'verify_Categoria.html',
                'final_RDN_Ciencia.html', 'verify_RDN_Ciencia.html',
                'final_Fotoperiodismo.html', 'verify_Fotoperiodismo.html',
                'rdn-home-101.html', 'rdn-home-102.html', 'rdn-home-final.html')
    for name in captures:
        file = folder / name
        if not file.is_file():
            continue
        soup = BeautifulSoup(file.read_bytes(), 'html.parser')
        canonical = soup.find('meta', property='og:url')
        if canonical:
            remember(index, canonical.get('content', ''), clean_text(soup.select_one('.article-header h1, h1.entry-title')),
                     clean_text(soup.select_one('.article-header .rdn-kicker')),
                     clean_text(soup.select_one('.article-deck')),
                     content_blocks(soup.select_one('main .article-content, main .entry-content')),
                     clean_text(soup.select_one('.article-byline [rel=author], .author-name')))
        for card in soup.select('.rdn-card, .hero-card'):
            link = card.select_one('h2 a[href], h3 a[href], h1 a[href]')
            if link:
                remember(index, link['href'], clean_text(link), clean_text(card.select_one('.rdn-kicker')),
                         clean_text(card.select_one('.rdn-card__body p, .hero-deck')))


def from_api(index):
    base = 'https://rdn.cl/wp-json/wp/v2/posts?per_page=50&_fields=link,title,content,excerpt,date,author,categories'
    with urlopen(Request(base, headers={'User-Agent': 'RDN-Guardian-public-mirror/2.0'}), timeout=20) as response:
        posts = json.load(response)
    if not isinstance(posts, list) or not posts:
        raise ValueError('La API pública no devolvió una lista de publicaciones.')
    for post in posts:
        if post['content'].get('protected'):
            continue
        plain = lambda key: clean_text(BeautifulSoup(post[key]['rendered'], 'html.parser'))
        remember(index, post['link'], plain('title'), excerpt=plain('excerpt'),
                 paragraphs=content_blocks(BeautifulSoup(post['content']['rendered'], 'html.parser')))


def page(title, body, relative):
    return f'''<!doctype html>
<html lang="es-CL"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,follow"><title>{escape(title)} | RDN Chile</title>
<link rel="stylesheet" href="{relative}assets/rdn.css"></head><body>
<a class="skip" href="#contenido">Saltar al contenido</a>
<header class="brand"><div class="shell"><a href="{relative}index.html"><img src="{relative}assets/rdn-logo.png" alt="Red de Noticias Chile" width="235" height="32"></a><span>Edición de emergencia</span></div></header>
<main id="contenido" class="shell">{body}</main>
<footer class="shell">Red de Noticias Chile · Información sin límites.</footer></body></html>'''


def render(index, logo):
    output = ROOT / 'dist'
    assets = output / 'assets'
    assets.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / 'rdn.css', assets / 'rdn.css')
    shutil.copyfile(logo, assets / 'rdn-logo.png')
    ordered = sorted(index.values(), key=lambda row: (row['date'], row['title']), reverse=True)
    full = [row for row in ordered if row.get('paragraphs')]
    partial = [row for row in ordered if not row.get('paragraphs')]
    if not full:
        raise ValueError('Se necesita al menos una noticia con texto completo recuperado.')

    def card(row):
        return f'''<article class="card"><p class="meta">{escape(row.get('category', 'RDN Chile'))} · {row['date']}</p>
        <h3><a href="{row['path']}">{escape(row['title'])}</a></h3>
        {f'<p>{escape(row["excerpt"])}</p>' if row.get('excerpt') else ''}
        <a class="more" href="{row['path']}">{'Leer noticia' if row.get('paragraphs') else 'Ver ficha de archivo'} →</a></article>'''

    for row in ordered:
        relative = '../../../../'
        article_body = ''.join(f'<p>{escape(line)}</p>' for line in row.get('paragraphs', []))
        if not article_body:
            article_body = '<p class="notice">De esta publicación solo se recuperó la información mostrada en el listado de RDN.</p>'
        deck = f'<p class="deck">{escape(row["excerpt"])}</p>' if row.get('excerpt') else ''
        author = f' · {escape(row["author"])}' if row.get('author') else ''
        body = f'''<article class="story"><a class="more" href="{relative}index.html">← Portada de emergencia</a>
        <p class="meta">{escape(row.get('category', 'RDN Chile'))} · <time datetime="{row['date']}">{row['date']}</time>{author}</p>
        <h1>{escape(row['title'])}</h1>{deck}<div class="copy">{article_body}</div>
        <p><a class="more" href="https://rdn.cl/{row['path']}">Fuente original en RDN.cl ↗</a></p></article>'''
        directory = output / row['path']
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'index.html').write_text(page(row['title'], body, relative), encoding='utf-8')

    sections = []
    for label in sorted({row.get('category') or 'Otras noticias' for row in partial}):
        rows = [row for row in partial if (row.get('category') or 'Otras noticias') == label]
        sections.append(f'<section><h3 class="category">{escape(label)}</h3><div class="grid">{"".join(map(card, rows))}</div></section>')
    home = f'''<h1>Noticias recuperadas</h1><p class="notice">Esta edición de solo lectura reúne publicaciones de RDN recuperadas durante la interrupción de RDN.cl. Última fecha disponible: <time datetime="{ordered[0]['date']}">{ordered[0]['date']}</time>.</p>
    <h2>Noticias con texto completo</h2><div class="grid">{"".join(map(card, full))}</div>
    {f'<h2>Archivo por categoría</h2><p>Estas fichas contienen los titulares y bajadas que se pudieron recuperar.</p>{"".join(sections)}' if partial else ''}'''
    (output / 'index.html').write_text(page('Edición de emergencia', home, ''), encoding='utf-8')
    (output / 'edicion.json').write_text(json.dumps({'articulos_completos': len(full), 'fichas': len(partial), 'fecha_mas_reciente': ordered[0]['date']}, ensure_ascii=False), encoding='utf-8')
    return len(full), len(partial)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--captures', type=Path)
    parser.add_argument('--logo', type=Path, default=ROOT / 'rdn-logo.png')
    parser.add_argument('--snapshot', type=Path, default=ROOT / 'publicaciones.json')
    parser.add_argument('--refresh', action='store_true')
    args = parser.parse_args()
    rows = json.loads(args.snapshot.read_text(encoding='utf-8')) if args.snapshot.exists() else {}
    if args.captures:
        from_captures(args.captures, rows)
    if args.refresh:
        from_api(rows)
    complete, summaries = render(rows, args.logo)
    args.snapshot.write_text(json.dumps(rows, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(f'{complete} artículos completos y {summaries} fichas')
