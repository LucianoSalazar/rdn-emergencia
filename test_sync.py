"""Verify publication safety without contacting or editing WordPress."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sync_mirror as sync
from mirror import editorial_body


class SnapshotTests(unittest.TestCase):
    def test_add_update_delete_only_after_two_matching_inventories(self):
        for stable in (False, True):
            with self.subTest(stable=stable), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                def post(i, stamp='old'):
                    path = f'2026/10/03/archive-{i}/'
                    return {'id':i,'path':path,'date':'2026-10-03','title':str(i),'modified_gmt':stamp,'html':'<p>QA</p>'}

                original = {entry['path']:entry for i in range(1,11) if (entry := post(i))}
                candidate = [post(i,'new' if i in (1,11) else 'old') for i in [*range(1,10),11]]
                inventory = [dict(id=r['id'], modified_gmt=r['modified_gmt'], link=sync.BASE+r['path']) for r in candidate]
                (root/'publicaciones.json').write_text(json.dumps(original), encoding='utf-8')
                (root/'mirror-state.json').write_text('{"complete":true}', encoding='utf-8')
                with patch.object(sync,'ROOT',root), patch.object(sync,'check_home',return_value={'hero':candidate[0]['path']}), patch.object(sync,'wp_list',side_effect=[inventory,[],inventory if stable else inventory[:-1]]), patch.object(sync,'read_article',side_effect=lambda row,_:post(row['id'],'new')), patch.object(sync.time,'sleep'):
                    if stable:
                        sync.synchronize()
                    else:
                        with self.assertRaises(ValueError):
                            sync.synchronize()
                result = json.loads((root/'publicaciones.json').read_text(encoding='utf-8'))
                self.assertEqual(result,{r['path']:r for r in candidate} if stable else original)

    def test_local_media_and_safe_editorial_markup(self):
        url = sync.BASE+'wp-content/uploads/photo.webp'
        cleaned = editorial_body(f'<img src="{url}" onerror="alert(1)"><script>alert(1)</script><img src="https://elsewhere.invalid/img"><p>Texto</p>','../',{url:'media/image.webp'},set())
        self.assertIn('../media/image.webp',cleaned)
        self.assertIn('Texto',cleaned)
        self.assertNotIn('onerror',cleaned)
        self.assertNotIn('elsewhere',cleaned)
        self.assertNotIn('script',cleaned)


if __name__ == '__main__':
    unittest.main()
