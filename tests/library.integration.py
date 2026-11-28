"""Library through the API on a local Worker with real D1 and R2: add, game copy and crop, ND licences refused, edit,
approve without tags, publish, play, withdraw, trash (also of a published photo), delete for good with every row and file, bulk actions."""
from local_db import sql
from description_fixture import describe_fixture
import http.cookiejar
import time
import hashlib
import secrets
import io
import json
import os
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from PIL import Image, ImageOps
from catalog import make_gallery
from game_copy import centred_crop, crop_query, game_copy

base = os.environ['ROS_TEST_BASE']; assert base.startswith('http://127.0.0.1:')
state = os.environ['ROS_TEST_STATE']
token = Path('.dev.vars').read_text().strip().split('=', 1)[1]
gallery_id = make_gallery(base + '/api/admin/library', token, 'Test library')
API = base + '/api/admin/library'

def call(url, data=None, method=None, raw=None, mime='application/json', auth=True, opener=None):
    body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
    headers = {'Content-Type': mime, **({'Authorization': 'Bearer ' + token} if auth else {})}
    req = urllib.request.Request(url, data=body, method=method or ('POST' if body is not None else 'GET'), headers=headers)
    try:
        with (opener or urllib.request.build_opener()).open(req) as r:
            payload = r.read()
            return r.status, (json.loads(payload) if r.headers.get('Content-Type', '').startswith('application/json') else payload), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}'), e.headers
def stored(bucket, key):
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / 'f'
        subprocess.run(['npx', 'wrangler', 'r2', 'object', 'get', f'{bucket}/{key}', '--file', str(target), '--local', '--env', 'local',
                        '--persist-to', state], capture_output=True)
        return target.exists() and target.stat().st_size > 0
QUARANTINE, IMAGES = 'real-or-slop-quarantine-local', 'real-or-slop-approved-local'

def photo(color, size=(64, 40), exif=True, fmt='JPEG'):
    image = Image.new('RGB', size); image.putdata([(color[0], (x * 3) % 256, (y * 5) % 256) for y in range(size[1]) for x in range(size[0])])
    out = io.BytesIO()
    if exif:
        meta = Image.Exif(); meta[0x010f] = 'Canon'; meta[0x013b] = 'Mario Rossi'; meta[0x0112] = 6
        image.save(out, fmt, quality=95, exif=meta)
    else: image.save(out, fmt)
    return out.getvalue()
def upload(source, origin='REAL', title='Fixture photo', gallery=gallery_id):
    return call(f'{API}/upload?' + urllib.parse.urlencode({'gallery_id': gallery, 'origin': origin, 'title': title}), raw=source, mime='image/jpeg')
def copy(item_id, data, mime='image/webp', query=''):
    return call(f'{API}/{item_id}/copy' + query, raw=data, mime=mime)
def patch(item, change):
    return call(f'{API}/{item["id"]}', {'revision': item['revision'], **change}, method='PATCH')

# Access
assert call(API, auth=False)[0] == 401
for wizard in ('real', 'slop'):
    assert call(f'{base}/admin/gallerie/{gallery_id}/{wizard}', auth=False)[0] == 401
assert call(f'{API}/galleries/{gallery_id}', auth=False)[0] == 401
assert call(f'{API}/galleries/{gallery_id}')[1]['title'] == 'Test library'
# Add a REAL photo: original kept as it is, game copy still missing.
real_source = photo((200, 0, 0))
status, real, _ = upload(real_source, title='Rue de Rivoli, 1968')
assert status == 201 and real['status'] == 'new' and real['copy'] is None and real['origin'] == 'REAL', real
assert (real['width'], real['height']) == (40, 64)  # EXIF orientation 6: displayed portrait
assert upload(real_source)[0] == 409  # the same file twice
assert upload(b'not an image')[0] == 415
# Game copy: nearest format (2:3 for the 40×64 photo), cut along a crop (centred by default); dimensions, format and size are checked.
assert copy(real['id'], game_copy(real_source, size=(40, 64)))[0] == 409
assert copy(real['id'], game_copy(real_source, fmt='PNG'), 'image/png')[0] == 415
assert copy(real['id'], b'x' * 4_000_001)[0] == 413
for wrong in ('?crop=1,0,40,60,2:3', '?crop=0,5,40,60,2:3', '?crop=0,0,20,30,2:3', '?crop=0,0,40,50,4:3', '?crop=0,2,40,60',
              '?crop=a'):  # outside, too small, 4:5, old form
    assert copy(real['id'], game_copy(real_source), query=wrong)[0] == 400, wrong
status, real, _ = copy(real['id'], game_copy(real_source))
assert status == 201 and (real['copy']['width'], real['copy']['height']) == (40, 50) and real['copy']['crop'] == centred_crop(40, 64), real
assert real['copy']['crop']['format'] == '4:5' and 'view' not in real['copy'] and 'redo' not in real['copy'], real
assert not {"caption", "generated_caption", "copy_view", "explanation"} & {r["name"] for r in sql("PRAGMA table_info(images)")}
assert copy(real['id'], game_copy(real_source))[1]['already_prepared'] is True
# Another crop remakes the copy: new file, the previous one leaves the quarantine.
first_copy = sql(f"SELECT copy_key FROM images WHERE id='{real['id']}'")[0]['copy_key']
frame = {'x': 0, 'y': 14, 'width': 40, 'height': 50, 'format': '4:5'}  # the lowest crop instead of the centred one
status, real, _ = copy(real['id'], game_copy(real_source, frame), query=crop_query(frame, {'x': 0, 'y': 0, 'height': 5}))  # view ignored
assert status == 201 and real['copy']['crop'] == frame and 'view' not in real['copy'], real
assert not stored(QUARANTINE, first_copy)
frame = centred_crop(40, 64)
status, real, _ = copy(real['id'], game_copy(real_source, frame), query=crop_query(frame)); assert status == 201, real
# No view any more: the route is gone.
assert call(f'{API}/{real["id"]}/view', {'revision': real['revision'], 'view': {'x': 0, 'y': 10, 'height': 50}})[0] == 404
status, served, headers = call(base + real['file'])
assert status == 200 and served[:4] == b'RIFF' and b'Canon' not in served
# Edit in place: removed fields refused (captions, tags), optimistic revision.
for change in ({'caption': 'Parigi, 1968.'}, {'tags': ['paris']}, {'tag_categories': {}}):
    status, result, _ = patch(real, change); assert status == 400 and 'Unexpected fields' in result['error'], result
status, real, _ = patch(real, {'title': 'Barricate in rue de Rivoli', 'description': 'Owner-written description.'})
assert status == 200 and 'tags' not in real and 'caption' not in real, real
assert patch({**real, 'revision': real['revision'] - 1}, {'title': 'Stale'})[0] == 409
# A copy of an earlier recipe (4:5 frame without format, or no frame) and a licence without derivatives block the approval.
for old in ("'" + json.dumps({'x': 0, 'y': 7, 'height': 50}) + "'", 'NULL'):
    sql(f"UPDATE images SET copy_crop={old} WHERE id='{real['id']}'")
    status, result, _ = call(f'{API}/{real["id"]}/approve', {'rights_confirmed': True}); assert status == 409 and '4:5' in result['error'], result
sql(f"UPDATE images SET copy_crop='{json.dumps(centred_crop(40, 64))}',license_name='CC BY-ND 4.0' WHERE id='{real['id']}'")
status, result, _ = call(f'{API}/{real["id"]}/approve', {'rights_confirmed': True}); assert status == 409 and 'ND' in result['error'], result
status, view, _ = call(f'{API}/{real["id"]}'); assert view['no_derivatives'] is True
sql(f"UPDATE images SET license_name='' WHERE id='{real['id']}'")
status, real, _ = call(f'{API}/{real["id"]}')
# Approve: a REAL needs the rights confirmation; a later edit keeps it approved (owner decision of 2026-11-11).
status, result, _ = call(f'{API}/{real["id"]}/approve', {}); assert status == 409 and 'rights' in result['error'], result
# Commons text does not satisfy the private visual-description prerequisite.
for missing in ('NULL', "''", "'{}'", "'not json'"):
    sql(f"UPDATE images SET visual_description={missing} WHERE id='{real['id']}'")
    status, result, _ = call(f'{API}/{real["id"]}/approve', {'rights_confirmed': True})
    assert status == 409 and 'visual description' in result['error'], result
    assert call(f'{API}/{real["id"]}')[1]['status'] == 'new'
    bulk = call(f'{API}/bulk', {'action': 'set-approved', 'ids': [real['id']], 'rights_confirmed': True})[1]
    assert bulk['done'] == 0 and 'visual description' in bulk['failed'][0]['error'], bulk
assert sql(f"SELECT COUNT(*) AS n FROM paid_calls WHERE image_id='{real['id']}'")[0]['n'] == 0
# A legacy approved REAL also cannot be newly published without its description.
sql(f"UPDATE images SET status='approved' WHERE id='{real['id']}'")
status, result, _ = call(f'{API}/{real["id"]}/publish', {})
assert status == 409 and 'visual description' in result['error'], result
sql(f"UPDATE images SET status='new',visual_description=NULL WHERE id='{real['id']}'")
describe_fixture(real['id'])
status, real, _ = call(f'{API}/{real["id"]}/approve', {'rights_confirmed': True}); assert real['status'] == 'approved', real
status, real, _ = patch(real, {'description': 'Fotografia scattata durante il maggio francese.'}); assert real['status'] == 'approved', real
# A SLOP image: no rights checkbox, but the copy is required; no tags (owner decision of 2026-11-20).
slop_source = photo((0, 0, 200), (48, 48), exif=False, fmt='PNG')
status, slop, _ = call(f'{API}/upload?' + urllib.parse.urlencode({'gallery_id': gallery_id, 'origin': 'SLOP', 'prompt': 'A street in 1968'}),
                       raw=slop_source, mime='image/png')
assert status == 201 and slop['prompt'] == 'A street in 1968', slop
assert sql("SELECT title FROM images WHERE id='"+slop['id']+"'")[0]['title'] is None
assert not {'title', 'source_url', 'author', 'license_name', 'license_url', 'commons_description', 'explanation'} & slop.keys(), slop
assert not {'prompt', 'model', 'explanation'} & real.keys(), real
for item, change in [(real, {'explanation': 'Unused'}), (real, {'prompt': 'Not a REAL field'}), (slop, {'author': 'Not a SLOP field'}), (slop, {'title': 'Not a SLOP field'})]:
    status, result, _ = patch(item, change)
    assert status == 400 and 'Unexpected fields' in result['error'], result
assert call(f'{API}/{slop["id"]}/approve', {})[0] == 409  # no copy
status, slop, _ = copy(slop['id'], game_copy(slop_source)); assert status == 201
status, slop, _ = call(f'{API}/{slop["id"]}/approve', {}); assert slop['status'] == 'approved', slop
# Publish: the approved copy goes to the game bucket; published images are read-only.
for item in (real, slop):
    status, published, _ = call(f'{API}/{item["id"]}/publish', {}); assert published['status'] == 'published', published
real_keys = sql(f"SELECT original_key,copy_key FROM images WHERE id='{real['id']}'")[0]
assert stored(IMAGES, real_keys['copy_key']) and stored(QUARANTINE, real_keys['original_key'])
assert call(f'{API}/{real["id"]}', {'revision': 99, 'title': 'x'}, method='PATCH')[0] == 409
# Play: a game in progress with these two photos, seeded in the local D1; the round shows only the photo, never the origin; the file
# has no metadata.
cookie = secrets.token_hex(16); sid = 'lib-game-' + secrets.token_hex(4)
sql(f"INSERT INTO game_sessions(id,mode,level,created_at,owner_hash,phase,timing_mode,round_seconds) VALUES('{sid}','levels','facile',"
    f"{int(time.time() * 1000)},'{hashlib.sha256(cookie.encode()).hexdigest()}','active','per-image',20); "
    f"INSERT INTO game_rounds(id,session_id,image_id,position,copy_key) SELECT '{sid}-0','{sid}',id,0,copy_key FROM images WHERE id='{real['id']}'; "
    f"INSERT INTO game_rounds(id,session_id,image_id,position,copy_key) SELECT '{sid}-1','{sid}',id,1,copy_key FROM images WHERE id='{slop['id']}'")
player = urllib.request.build_opener(); player.addheaders = [('Cookie', 'ros_owner=' + cookie)]
session = {'id': sid}
status, view, _ = call(base + '/api/sessions/' + sid, auth=False, opener=player)
question = view['question']
assert 'caption' not in question, question
assert not any(key in json.dumps(view) for key in ('origin', 'prompt', 'license', 'REAL"', '"AI"')), view
status, image, headers = call(base + question['image'], auth=False, opener=player)
assert status == 200 and headers['Content-Type'] == 'image/webp' and b'Canon' not in image and b'Mario Rossi' not in image
assert call(base + f'/api/sessions/{sid}/media/{sid}-1', auth=False, opener=player)[0] == 404  # not its turn yet
assert call(base + f'/api/sessions/{sid}/ready', {'roundId': question['id']}, auth=False, opener=player)[0] == 200
status, answer, _ = call(base + f'/api/sessions/{sid}/answer', {'roundId': question['id'], 'choice': 'REAL'}, auth=False, opener=player)
assert status == 200 and answer == {'correct': True, 'answer': 'REAL'}, answer
# Trash of a published photo: out of publication at once; the game in progress keeps its copy; restored, it is approved.
slop_copy = sql(f"SELECT copy_key FROM images WHERE id='{slop['id']}'")[0]['copy_key']
status, slop, _ = call(f'{API}/{slop["id"]}/trash', {})
assert status == 200 and slop['status'] == 'trash' and slop['trashed_from'] == 'approved' and slop['published_at'] is None, slop
assert stored(IMAGES, slop_copy)  # still needed by the game in progress
status, slop, _ = call(f'{API}/{slop["id"]}/restore', {}); assert slop['status'] == 'approved', slop
# Withdraw while the game is in progress: the copy stays in the game bucket, the game keeps its copy.
status, real, _ = call(f'{API}/{real["id"]}/withdraw', {}); assert real['status'] == 'approved'
in_game = sql(f"SELECT count(*) AS n FROM game_rounds r JOIN game_sessions s ON s.id=r.session_id WHERE s.id='{session['id']}' AND r.image_id='{real['id']}' AND s.phase='active'")[0]['n']
assert stored(IMAGES, real_keys['copy_key']) == bool(in_game)
status, real, _ = patch(real, {'description': 'Description new, dopo la game.'}); assert real['status'] == 'approved', real
status, view, _ = call(base + '/api/sessions/' + session['id'], auth=False, opener=player)
if view['question']: assert 'caption' not in view['question'], view
if in_game:
    assert real['in_play'] == 1, real
    status, real, _ = call(f'{API}/{real["id"]}/trash', {})
    status, result, _ = call(f'{API}/{real["id"]}', method='DELETE'); assert status == 409 and 'active games' in result['error'], result
    status, real, _ = call(f'{API}/{real["id"]}/restore', {})
# The game ends: nothing holds the copy any more.
sql(f"UPDATE game_sessions SET phase='completed',completed=1 WHERE id='{session['id']}'")
call(API)  # every listing sweeps the retired copies
assert not stored(IMAGES, real_keys['copy_key'])
assert sql(f"SELECT count(*) AS n FROM retired_copies WHERE image_id='{real['id']}'")[0]['n'] == 0
# Trash, restore, trash again, delete for good: every row and every file goes.
status, real, _ = call(f'{API}/{real["id"]}/trash', {}); assert real['status'] == 'trash'
status, real, _ = call(f'{API}/{real["id"]}/restore', {}); assert real['status'] == 'approved'
status, real, _ = call(f'{API}/{real["id"]}/trash', {})
assert call(f'{API}/{slop["id"]}', method='DELETE')[0] == 409  # only from the trash
status, result, _ = call(f'{API}/{real["id"]}', method='DELETE'); assert status == 200 and result['deleted'] == 1, result
for table, column in (('images', 'id'), ('game_rounds', 'image_id')):
    assert sql(f"SELECT count(*) AS n FROM {table} WHERE {column}='{real['id']}'")[0]['n'] == 0, table
assert not stored(QUARANTINE, real_keys['original_key']) and not stored(QUARANTINE, real_keys['copy_key'])
# The deleted photo can be uploaded again, e.g. after a mistake.
status, again, _ = upload(real_source, title='Ricaricata'); assert status == 201 and again['id'] != real['id'], again
# Bulk: tag actions no longer exist; trash, empty the trash.
status, result, _ = call(f'{API}/bulk', {'action': 'tag-add', 'ids': [again['id']], 'tags': ['barricade']}); assert result['done'] == 0 and result['failed'], result
status, result, _ = call(f'{API}/bulk', {'action': 'trash', 'ids': [again['id']]}); assert result['done'] == 1, result
status, listing, _ = call(f'{API}?status=trash'); assert [i['id'] for i in listing['items']] == [again['id']], listing
status, result, _ = call(f'{API}/trash/empty', {}); assert result['deleted'] == 1 and result['postponed'] == 0, result
assert call(f'{API}/tags/merge', {'from': 'a', 'into': 'b'})[0] == 404
assert call(f'{API}/commons', {'url': 'https://example.com/not-commons.jpg'})[0] in (400, 404)

# Gallery deletion is atomic, covers every image state and leaves other galleries' trash alone.
target = make_gallery(API, token, 'Gallery da eliminare')
route = f'{API}/galleries/{target}'
confirmation = {'confirm': True, 'revision': 0}
assert call(route, confirmation, method='DELETE', auth=False)[0] == 401
assert call(route, {'revision': 0}, method='DELETE')[0] == 400
assert call(route, {**confirmation, 'revision': 1}, method='DELETE')[0] == 409
assert call(f'{API}/{slop["id"]}/trash', {})[0] == 200
assert call(f'{API}/trash/empty?gallery={target}', {})[1]['deleted'] == 0
assert call(f'{API}?gallery={gallery_id}&status=trash')[1]['items'][0]['id'] == slop['id']
assert call(f'{API}?gallery={target}&status=trash')[1]['items'] == []

status, live, _ = upload(real_source, gallery=target)
assert status == 201 and copy(live['id'], game_copy(real_source))[0] == 201
live = call(f'{API}/{live["id"]}')[1]
publish = {'action': 'set-published', 'ids': [live['id']]}
denied = call(f'{API}/bulk', publish)[1]
assert denied['done'] == 0 and 'rights' in denied['failed'][0]['error'], denied
assert call(f'{API}/{live["id"]}')[1]['status'] == 'new'
denied = call(f'{API}/bulk', {**publish, 'rights_confirmed': True})[1]
assert denied['done'] == 0 and 'visual description' in denied['failed'][0]['error'], denied
describe_fixture(live['id'])
assert call(f'{API}/bulk', {**publish, 'rights_confirmed': True})[1] == {'done': 1, 'failed': []}
assert call(f'{API}/{live["id"]}')[1]['status'] == 'published'
assert call(f'{API}/bulk', publish)[1] == {'done': 1, 'failed': []}
status, discarded, _ = upload(photo((13, 0, 0)), origin='SLOP', gallery=target)
assert status == 201 and call(f'{API}/{discarded["id"]}/trash', {})[0] == 200
keys = sql(f"SELECT original_key,copy_key FROM images WHERE id='{live['id']}'")[0]
sql(f"""INSERT INTO game_sessions(id,mode,created_at,owner_hash,phase) VALUES('gallery-delete-game','training',{int(time.time()*1000)},'fixture','active');
    INSERT INTO game_rounds(id,session_id,image_id,position,copy_key)
    SELECT 'gallery-delete-round','gallery-delete-game',id,0,copy_key FROM images WHERE id='{live['id']}'""")
status, blocked, _ = call(route, confirmation, method='DELETE')
assert status == 409 and 'active games' in blocked['error'], blocked
assert call(f'{API}/{live["id"]}')[1]['status'] == 'published'
assert call(f'{API}/{discarded["id"]}')[1]['status'] == 'trash'
assert stored(IMAGES, keys['copy_key'])
sql("DELETE FROM game_sessions WHERE id='gallery-delete-game'")
assert call(route, confirmation, method='DELETE')[0] == 200
assert call(route, confirmation, method='DELETE')[1] == {'deleted': True}
assert not sql(f"SELECT id FROM galleries WHERE id='{target}'")
assert not sql(f"SELECT id FROM images WHERE gallery_id='{target}'")
assert not sql("SELECT object_key FROM gallery_files_to_delete")
assert not stored(IMAGES, keys['copy_key']) and not stored(QUARANTINE, keys['copy_key']) and not stored(QUARANTINE, keys['original_key'])
assert call(f'{API}/{slop["id"]}')[1]['status'] == 'trash'
assert call(f'{API}/{slop["id"]}/restore', {})[0] == 200
# Nightly check of the Commons sources (spec `libreria-immagini`, section 9): only a flag, no withdrawal; a corrected address
# leaves the flag and waits for the next night.
def commons_log():
    with urllib.request.urlopen(os.environ['ROS_TEST_FAKE_OPENAI'] + '/control') as r: return json.loads(r.read())['log']
checked = {}
for name in ('Present', 'Gone'):
    status, item, _ = upload(photo((90 if name == 'Gone' else 70, 0, 0)), title=f'Fonte {name}')
    assert status == 201 and item['source_checked_at'] is None and item['source_missing_at'] is None, item
    status, item, _ = patch(item, {'source_url': f'https://commons.wikimedia.org/wiki/File:Source{name}.jpg'}); assert status == 200, item
    checked[name] = item
req = urllib.request.Request(os.environ['ROS_TEST_FAKE_OPENAI'] + '/control', data=b'{"queue": []}', headers={'Content-Type': 'application/json'})
urllib.request.urlopen(req).read()
with urllib.request.urlopen(base + '/cdn-cgi/handler/scheduled?cron=17+3+*+*+*') as r: assert r.status == 200
for _ in range(40):
    gone = call(f'{API}/{checked["Gone"]["id"]}')[1]
    if gone['source_checked_at']: break
    time.sleep(0.25)
present = call(f'{API}/{checked["Present"]["id"]}')[1]
assert present['source_checked_at'] and present['source_missing_at'] is None, present
assert gone['source_missing_at'] and gone['status'] == 'new', gone
asked = [t for entry in commons_log() if entry.get('path') == '/commons' for t in entry['titles']]
assert {'File:SourcePresent.jpg', 'File:SourceGone.jpg'} <= set(asked), asked
assert next(g for g in call(f'{API}/galleries')[1]['galleries'] if g['id'] == gallery_id)['source_missing'] == 1
status, gone, _ = patch(gone, {'source_url': 'https://commons.wikimedia.org/wiki/File:SourceMoved.jpg'})
assert status == 200 and gone['source_missing_at'] is None and gone['source_checked_at'] is None, gone
for item in (present, gone):
    call(f'{API}/{item["id"]}/trash', {}); assert call(f'{API}/{item["id"]}', method='DELETE')[0] == 200
print('Library integration 1.9.0 passed: no captions; no initial view; trash withdraws a published photo; level game seeded; copies with 4:5 crop, ND refused; add, copy, edit kept approved, publish, play without captions, withdraw with the game in progress, trash, delete with every row and file, upload again, bulk.')

# Automatic copy uploads only fill a missing copy and preserve an already reviewed frame/treatment.
from concurrent.futures import ThreadPoolExecutor
raw=photo((49,137,201),size=(80,100),exif=False)
code,item,_=upload(raw,title='Automatic copy concurrency');assert code==201
encoded=game_copy(raw)
with ThreadPoolExecutor(max_workers=2) as pool:
    responses=list(pool.map(lambda _:copy(item['id'],encoded,query='?if_missing=1'),range(2)))
assert all(response[0] in (200,201) for response in responses),responses
saved=call(f'{API}/{item["id"]}')[1]
assert saved['revision']==1 and saved['copy'] and call(f'{API}/{item["id"]}/file')[0]==200
# Even a stale/invalid new body cannot replace a copy already saved by another tab.
code,kept,_=copy(item['id'],b'not an image',query='?if_missing=1');assert code==200 and kept['already_prepared']
assert kept['revision']==saved['revision'] and kept['copy']==saved['copy'] and kept['treatment']==saved['treatment']
call(f'{API}/{item["id"]}/trash',{});assert call(f'{API}/{item["id"]}',method='DELETE')[1]['deleted']==1
print('Automatic copy upload passed: concurrent fill-only uploads, stored file retained, existing copy/frame/treatment unchanged.')
