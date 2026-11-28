"""Publishes a small catalogue of REAL (with credits) and SLOP (with prompt and model) photos through the admin API of the local Worker, for
the game checks, and removes it afterwards."""
from description_fixture import describe_fixture
import io
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from PIL import Image
from game_copy import game_copy

def _call(api, token, path, data=None, raw=None, mime='application/json', method=None):
    body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
    req = urllib.request.Request(api + path, data=body, method=method or ('POST' if body is not None else 'GET'),
                                 headers={'Content-Type': mime, 'Authorization': 'Bearer ' + token})
    with urllib.request.urlopen(req) as r: return json.loads(r.read())

def make_gallery(api, token, title):
    return _call(api,token,'/galleries',{'title':title})['id']

def open_gallery(page, gallery_id):
    page.locator(f'[data-gallery-open="{gallery_id}"]').click()


def wait_observed(api, token, gallery_id, ids):
    """Fixture readiness: background approval work must finish before direct fixture SQL or UI actions."""
    if not ids: return
    pipeline = api.removesuffix('/library') + '/pipeline'
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        state = _call(pipeline, token, '/' + gallery_id + '/observations')
        selected = [photo for photo in state['images'] if photo['id'] in ids]
        if len(selected) == len(ids) and all(photo['observed'] and not photo['job'] for photo in selected): return
        failures = [photo for photo in selected if photo['job'] and photo['job']['state'] not in ('queued','dispatching','working')]
        assert not failures, failures
        time.sleep(.1)
    raise AssertionError('Fixture observations did not finish: ' + str(selected))


def publish(api, token, prefix, real=10, slop=10, seed=0):
    """Uploads, copies (nearest format, spec `copie-di-gioco`), describes, approves and publishes `real` REAL and `slop` SLOP photos; returns their ids by origin."""
    ids = {'REAL': [], 'SLOP': []}
    gallery_id=make_gallery(api,token,'Gallery '+prefix)
    for index, origin in enumerate(['REAL'] * real + ['SLOP'] * slop):
        picture = Image.new('RGB', (40, 50)); n = seed * 1000 + index
        picture.putdata([((n * 37 + x) % 256, (n * 11 + y * 3) % 256, (n * 5) % 256) for y in range(50) for x in range(40)])
        out = io.BytesIO(); picture.save(out, 'PNG')
        item = _call(api, token, '/upload?' + urllib.parse.urlencode({'gallery_id': gallery_id, 'origin': origin, 'title': f'{prefix}-{origin}-{index}',
                     'prompt': f'A street scene number {index}, 1960s' if origin == 'SLOP' else '',
                     'model': 'gpt-image-2' if origin == 'SLOP' else '',
                     'description': f'Testo Commons della foto {index}' if origin == 'REAL' else ''}), raw=out.getvalue(), mime='image/png')
        item = _call(api, token, f'/{item["id"]}/copy', raw=game_copy(out.getvalue()), mime='image/webp')
        credits = {'author': f'Autrice {index}', 'source_url': f'https://commons.wikimedia.org/wiki/File:{prefix}-{index}.jpg',
                   'license_name': 'CC BY 4.0', 'license_url': 'https://creativecommons.org/licenses/by/4.0/'} if origin == 'REAL' else {}
        if credits: item = _call(api, token, f'/{item["id"]}', {'revision': item['revision'], **credits}, method='PATCH')
        if origin == 'REAL': describe_fixture(item['id'])
        _call(api, token, f'/{item["id"]}/approve', {'rights_confirmed': True})
        _call(api, token, f'/{item["id"]}/publish', {})
        ids[origin].append(item['id'])
    wait_observed(api, token, gallery_id, ids['SLOP'])
    return ids

def remove(api, token, ids):
    """Withdraws, trashes and deletes for good the given photos; returns what the server answered."""
    every = ids['REAL'] + ids['SLOP']
    for image_id in every:
        for action in ('withdraw', 'trash'):
            try: _call(api, token, f'/{image_id}/{action}', {})
            except urllib.error.HTTPError: pass
    return _call(api, token, '/bulk', {'action': 'delete', 'ids': every})
