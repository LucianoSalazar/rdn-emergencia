from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

root = Path('dist').resolve()
pages = sorted(root.rglob('*.html'))
assert root / 'index.html' in pages, 'Falta la portada'
for page in pages:
    doc = BeautifulSoup(page.read_text(encoding='utf-8'), 'html.parser')
    assert doc.select_one('main h1'), page.name
    assert not doc.select('iframe, object, embed, script:not([src]), form:not(.search-form)'), page.name
    assert not any(key.lower().startswith('on') for tag in doc.find_all(True) for key in tag.attrs), page.name
    for element in doc.select('[href], [src], form[action]'):
        url = urlsplit(element.get('href', element.get('src', element.get('action'))))
        if url.scheme or url.netloc or not url.path:
            continue
        target = (page.parent / url.path).resolve()
        assert target.is_relative_to(root), target
        assert target.is_file() or (target / 'index.html').is_file(), target
print(f'{len(pages)} páginas con enlaces y recursos locales válidos')
