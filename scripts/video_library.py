"""Render the two whitelisted video library files. No scraping or media downloads."""
from collections import Counter
from datetime import date
from hashlib import sha256
from html import escape
from pathlib import Path
import json
import re
from urllib.parse import urlsplit

from public_output import decoded_scan_text
from validate_archive import scan

ROOT = Path(__file__).resolve().parents[1]
REL = 'research/ai-video'
LIBRARY = ROOT / 'publications' / REL
INPUTS = {
    'text-to-video': '文生视频', 'image-to-video': '图生视频', 'video-to-video': '视频转视频',
    'first-last-to-video': '首尾帧', 'reference-to-video': '参考素材', 'audio-to-video': '音频驱动',
    'mixed': '多模态输入', 'video-edit': '视频编辑',
}
MODES = {'licensed': '原词全文', 'excerpt': '原词节选', 'source-only': '原词见来源'}
ORIGINS = {'official': '官方示例', 'community': '社区作品', 'benchmark': '研究评测'}
MEDIA = {'video': '视频', 'page': '视频页', 'animation': '动图'}
REQUIRED = {
    'id', 'title', 'model', 'type', 'origin', 'sourceName', 'sourceUrl', 'videoUrl', 'mediaKind',
    'locator', 'checkedAt', 'tags', 'settings', 'technique', 'promptMode', 'verification',
}
OPTIONAL = {'inputUrl', 'author', 'license', 'licenseUrl', 'prompt', 'publishedAt', 'mediaSha256', 'noticeId', 'datasetUrl', 'sourceRevision'}


def check(ok, reason):
    if not ok:
        raise ValueError('Video library: ' + reason)


def is_text(value):
    return isinstance(value, str) and value.strip() and not re.search(r'[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]', value)


def public_url(value):
    """External HTTPS public links only. No cookies, query tokens or local targets."""
    check(is_text(value) and value.startswith('https://'), 'public HTTPS URL required')
    raw = decoded_scan_text(value)
    check(not any(c.isspace() for c in value) and not re.search(r'[\x00-\x1f\\<>"]', raw), 'unsafe URL')
    u = urlsplit(value)
    host = u.hostname or ''
    check(re.fullmatch(r'(?:[a-z0-9-]+\.)+[a-z]{2,}', host) and host == u.netloc.lower(), 'invalid hostname')
    check(not host.endswith(('.local', '.internal', '.localhost', '.test', '.invalid')) and
          not re.search(r'(^|\.)(chatgpt\.com|chat\.openai\.com|oaiusercontent\.com|localhost)$', host), 'nonpublic host')
    youtube = host in {'youtube.com', 'www.youtube.com'} and u.path == '/watch' and re.fullmatch('v=[a-zA-Z0-9_-]{11}', u.query)
    check(youtube or ('?' not in raw and not u.query), 'query URLs are not reviewed')
    check(not re.search(r'(?i)(?:signature|access_token|password|token|sig|auth|api[_-]?key)=', raw), 'potential credential')
    check(u.path.strip('/'), 'link must identify a specific resource')
    return u


def check_catalog(data):
    check(isinstance(data, dict) and set(data) == {'schema', 'updatedAt', 'records', 'notices'} and
          data['schema'] == 'mydotwork.ai-video.v1', 'invalid envelope')
    rows = data['records']
    check(isinstance(rows, list) and rows, 'no reviewed pairs')
    notices = data['notices']
    check(isinstance(notices, dict) and
          all(re.fullmatch(r'[a-z0-9-]+', k) and isinstance(v, dict) and set(v) == {'title','text'}
              and is_text(v['title']) and isinstance(v['text'], str) and len(v['text']) >= 64
              for k,v in notices.items()), 'invalid license notice')
    check({r.get('noticeId') for r in rows if isinstance(r,dict)} - {None} == set(notices), 'unlinked license notice')
    quoted, ids, videos, digests = Counter(), set(), set(), set()
    for item in rows:
        check(isinstance(item, dict) and REQUIRED <= set(item) <= REQUIRED | OPTIONAL, 'missing or unapproved field')
        check(all(is_text(item[k]) for k in set(item) - {'tags', 'settings'}), 'blank or invalid text')
        rid = item['id']
        check(re.fullmatch(r'[a-z0-9][a-z0-9-]{2,85}', rid) and rid not in ids, 'invalid or duplicate id')
        ids.add(rid)
        check(item['type'] in INPUTS and item['promptMode'] in MODES and item['origin'] in ORIGINS and
              item['mediaKind'] in MEDIA, 'unknown input, rights, origin or media kind')
        check(len(item['model'].strip()) >= 3 and not re.search(r'(?i)未核|未知|未披露|不明|unknown|^AI$|^N/?A$', item['model']), 'unconfirmed model')
        check(len(item['verification'].strip()) >= 8 and len(item['technique'].strip()) >= 8, 'missing proof or technique')
        check(isinstance(item['tags'], list) and 1 <= len(item['tags']) <= 8 and
              all(is_text(t) and len(t) <= 28 for t in item['tags']) and len(set(item['tags'])) == len(item['tags']), 'invalid tags')
        check(isinstance(item['settings'], dict) and all(is_text(k) and is_text(v) for k,v in item['settings'].items()), 'invalid settings')
        day = date.fromisoformat(item['checkedAt'])
        check(day.isoformat() == item['checkedAt'], 'use ISO dates')
        if 'sourceRevision' in item:
            check(re.fullmatch(r'[0-9a-f]{40}', item['sourceRevision']), 'invalid source revision')
        if 'publishedAt' in item:
            check(date.fromisoformat(item['publishedAt']) <= day, 'publication after review')
        for key in ('sourceUrl','videoUrl','inputUrl','licenseUrl','datasetUrl'):
            if key in item:
                public_url(item[key])
        video = item['videoUrl']
        check(video != item.get('inputUrl'), 'input is not the result')
        check(video != item['sourceUrl'] or item['mediaKind'] == 'page', 'direct media link is the source page')
        key = video.split('#')[0] if item['mediaKind'] != 'page' else video
        proof = (item['sourceUrl'].split('#')[0], item['locator'].strip().casefold())
        check(key not in videos, 'duplicate output')
        videos.add(key)
        suffix = Path(urlsplit(video).path).suffix.lower()
        if suffix in {'.mp4','.webm','.mov','.gif','.webp'}:
            expected = 'animation' if suffix in {'.gif','.webp'} else 'video'
            check(item['mediaKind'] == expected, 'media label does not match link')
        if 'mediaSha256' in item:
            digest = item['mediaSha256']
            check(re.fullmatch(r'[0-9a-f]{64}', digest) and digest not in digests, 'invalid or duplicate media checksum')
            digests.add(digest)
        mode = item['promptMode']
        check(('prompt' in item) == (mode != 'source-only'), 'prompt/rights mismatch')
        if mode == 'licensed':
            check({'license', 'licenseUrl', 'author'} <= set(item), 'missing prompt license or attribution')
            if re.search('MIT|Apache|workflow', item['license'], re.I):
                check('noticeId' in item, 'missing copyright and license notice')
        elif mode == 'excerpt':
            quoted[proof[0]] += len(re.findall(r'[\u3400-\u9fff]|[^\W\u3400-\u9fff]+', item['prompt']))
            check(quoted[proof[0]] <= 25, 'excerpt budget exceeded for source')
        for field, val in item.items():
            if field not in {'sourceUrl','videoUrl','inputUrl','licenseUrl','datasetUrl'}:
                check('://' not in json.dumps(val, ensure_ascii=False), 'unexpected URL inside text field')
    check(data['updatedAt'] == max(r['checkedAt'] for r in rows), 'catalog date must equal latest check')
    text = decoded_scan_text(json.dumps(data, ensure_ascii=False))
    check(not re.search(r'(?i)libfile_|/workspace/|file_000000|sentinel_|(?:^|\W)(?:cookie|authorization)\s*[:=]|[\w.%+-]+@[\w.-]+\.[a-z]{2,}', text), 'private metadata')
    scan(text)


def link(url, label, css=''):
    return f'<a class="{css}" href="{escape(url)}" target="_blank" rel="noopener noreferrer">{escape(label)}<span aria-hidden="true"> ↗</span></a>'


def media_label(row):
    suffix = Path(urlsplit(row['videoUrl']).path).suffix.lower()
    if suffix in {'.mp4','.webm','.mov','.gif','.webp'}:
        return suffix[1:].upper()
    return MEDIA[row['mediaKind']]


def render_pair(row, number, related):
    data = {k:escape(v) for k,v in row.items() if isinstance(v, str)}
    slug = 'clip-' + data['id']
    kind, mode, origin = INPUTS[row['type']], MODES[row['promptMode']], ORIGINS[row['origin']]
    n = f'{number:02d}'
    entry = f"""<a href="#{slug}" class="item"><span class="number">{n}</span><span class="entry"><b>{data['title']}</b>
    <span class="meta">{data['model']} · {kind} · {media_label(row)}</span></span><span class="arrow" aria-hidden="true">›</span></a>"""
    chips = ''.join(f'<span>{escape(tag)}</span>' for tag in row['tags'])
    settings = ''.join(f'<div><dt>{escape(k)}</dt><dd>{escape(v)}</dd></div>' for k,v in row['settings'].items())
    if settings:
        settings = '<dl class="settings">' + settings + '</dl>'
    source = link(row['sourceUrl'], '查看原提示词', 'source')
    medium, format_label = MEDIA[row['mediaKind']], media_label(row)
    play_label = '打开视频页' if row['mediaKind'] == 'page' else '看' + medium
    if medium != format_label:
        play_label += ' ' + format_label
    play = link(row['videoUrl'], play_label, 'play')
    reference = link(row['inputUrl'], '参考素材', 'source') if 'inputUrl' in row else ''
    copy = '<button class="copy" type="button" hidden>复制原词</button>' if row['promptMode'] == 'licensed' else ''
    prompt = f'<blockquote>{data["prompt"]}</blockquote>' if 'prompt' in row else ''
    license_line = ''
    if 'license' in row and 'licenseUrl' in row:
        license_line = f'<div><dt>提示词许可</dt><dd>{link(row["licenseUrl"], row["license"])}</dd></div>'
    if 'datasetUrl' in data:
        license_line += f'<div><dt>原始数据</dt><dd>{link(row["datasetUrl"], "打开数据来源")}</dd></div>'
    if 'sourceRevision' in data:
        license_line += f'<div><dt>来源版本</dt><dd>{data["sourceRevision"]}</dd></div>'
    if 'noticeId' in data:
        license_line += f'<div><dt>版权声明</dt><dd><a href="#notice-{data["noticeId"]}">阅读完整许可</a></dd></div>'
    parallels = ''
    if len(related) > 1:
        other = [f'<a href="#clip-{x["id"]}">{escape(x["model"])} · {n:02d}</a>'
                 for n,x in related if x['id'] != row['id']]
        parallels = '<div class="related"><h3>同一提示词的其他结果</h3>' + ''.join(other) + '</div>'
    byline = data['sourceName']
    if data.get('author') and data['author'] != byline:
        byline += ' · ' + data['author']
    if data.get('publishedAt'):
        byline += ' · ' + data['publishedAt']
    return entry, f"""<article id="{slug}" data-origin="{data['origin']}" data-type="{data['type']}" data-model="{data['model']}"
    data-mode="{data['promptMode']}" data-medium="{data['mediaKind']}" tabindex="-1">
  <header class="scene-top"><span class="scene-id">SHOT {n}</span><span>{origin}</span><span>{kind}</span>
    <a class="permalink" href="#{slug}" aria-label="定位到本条">#</a></header>
  <h2>{data['title']}</h2>
  <div class="descriptor"><strong>{data['model']}</strong><div class="chips">{chips}</div></div>
  <div class="actions">{play}{source}{reference}</div>
  <section class="prompt">
    <div class="prompt-top"><h3>{mode}</h3>{copy}</div>{prompt}
    <p class="locator"><b>原文位置：</b>{data['locator']}</p>
  </section>
  <section class="technique"><h3>写法拆解</h3><p>{data['technique']}</p></section>
  {settings}{parallels}
  <details><summary>来源与核查<span>{data['checkedAt']}</span></summary>
    <dl><div><dt>发布来源</dt><dd>{byline}</dd></div>
    <div><dt>对应依据</dt><dd>{data['verification']}</dd></div>{license_line}</dl>
  </details>
</article>"""


def render(data):
    check_catalog(data)
    rows = data['records']
    prompts = {}
    for i,item in enumerate(rows, 1):
        if item['promptMode'] == 'licensed':
            prompts.setdefault(item['prompt'], []).append((i,item))
    entries, panels = zip(*(render_pair(item, i, prompts.get(item.get('prompt'), []))
                            for i,item in enumerate(rows, 1)))
    notices = ''.join(f'<details class="notice" id="notice-{key}"><summary>{escape(v["title"])}</summary>'
                      f'<pre>{escape(v["text"])}</pre></details>' for key,v in data['notices'].items())
    labels = {'model':'全部模型','type':'全部输入方式','origin':'全部来源','promptMode':'全部提示词', 'mediaKind':'全部媒介'}
    dictionaries = {'model':{},'type':INPUTS,'origin':ORIGINS,'promptMode':MODES,'mediaKind':MEDIA}
    names = {'model':'模型','type':'输入方式','origin':'来源','promptMode':'提示词可见范围','mediaKind':'媒介'}
    filters = []
    for key in labels:
        values = sorted({r[key] for r in rows})
        if len(values) <= 1:
            continue
        opts = ''.join(f'<option value="{escape(v)}">{escape(dictionaries[key].get(v,v))}</option>' for v in values)
        field = {'promptMode':'mode', 'mediaKind':'medium'}.get(key,key)
        filters.append(f'<select aria-label="{names[key]}" data-filter="{field}"><option value="">{labels[key]}</option>{opts}</select>')
    fields = {
        'BOOT': (ROOT/'src/appearance-boot.js').read_text(encoding='utf-8').strip(),
        'NOTICES': notices, 'DATE': data['updatedAt'], 'COUNT': str(len(rows)), 'MODELS': str(len({r['model'] for r in rows})),
        'FILTERS': '\n'.join(filters), 'ENTRIES': '\n'.join(entries), 'PANELS': '\n'.join(panels),
    }
    template = (ROOT/'src/ai-video.html').read_text(encoding='utf-8')
    # Replace once; a prompt that looks like a template token stays literal.
    return re.sub(r'__([A-Z]+)__', lambda m:fields[m[1]], template)


def materialize():
    data = json.loads((LIBRARY/'catalog.json').read_bytes())
    page = render(data)
    scan(page)
    (LIBRARY/'index.html').write_bytes(page.encode('utf-8'))
    for name in ('index.html', 'catalog.json'):
        checksum = sha256((LIBRARY/name).read_bytes()).hexdigest()
        print(f"    ('{REL}/{name}', '{checksum}'),")


if __name__ == '__main__':
    materialize()
