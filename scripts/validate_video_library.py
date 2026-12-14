"""Check every published pair, permissions, cross-links and offline rendering."""
import copy
import json
import re
import subprocess
from html.parser import HTMLParser

from video_library import ROOT, REL, check_catalog, render


class LibraryAudit(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.links, self.articles = set(), [], []
        self.copies, self.prompts = 0, []
        self.node = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        assert tag not in {'video','img','source','audio','iframe','object','embed','base','link','form'}
        assert not any(k.startswith('on') or k in {'src','ping','srcset','downloadurl'} for k in a)
        if 'id' in a:
            assert a['id'] not in self.ids
            self.ids.add(a['id'])
        if tag == 'article':
            self.articles.append(a)
        if tag == 'a':
            self.links.append(a['href'])
            if a['href'].startswith('https:'):
                assert a['rel'] == 'noopener noreferrer' and a['target'] == '_blank'
        if tag == 'button' and a.get('class') == 'copy':
            self.copies += 1
        if tag == 'blockquote':
            self.node = ''

    def handle_data(self, value):
        if self.node is not None:
            self.node += value

    def handle_endtag(self, tag):
        if tag == 'blockquote':
            self.prompts.append(self.node)
            self.node = None


def validate_video_library():
    dist = ROOT/'dist'
    folder = dist/REL
    actual = (folder/'index.html').read_text(encoding='utf-8')
    data = json.loads((folder/'catalog.json').read_bytes())
    assert actual == render(data), 'Video library differs from source data or template'
    audit = LibraryAudit()
    audit.feed(actual)
    rows = data['records']
    assert [a['id'] for a in audit.articles] == ['clip-' + r['id'] for r in rows]
    assert audit.prompts == [r['prompt'] for r in rows if 'prompt' in r]
    assert audit.copies == sum(r['promptMode'] == 'licensed' for r in rows)
    assert not re.search(r'\b(?:fetch|XMLHttpRequest|EventSource|WebSocket|sendBeacon)\s*\(', actual)
    assert "default-src 'none'" in actual and "connect-src 'none'" in actual
    scripts = re.findall(r'<script>(.*?)</script>', actual, re.S)
    assert len(scripts) == 2
    for script in scripts:
        subprocess.run(['node', '--check', '-'], input=script, check=True, text=True)
    allowed = {u for r in rows for k,u in r.items() if k.endswith('Url')}
    assert {u for u in audit.links if u.startswith('https:')} == allowed
    assert {u for u in audit.links if not u.startswith(('https:', '#'))} == {'../../dashboard/index.html', 'catalog.json'}
    assert all(url[1:] in audit.ids for url in audit.links if url.startswith('#'))
    workbench = json.loads((dist/'dashboard/catalog.json').read_bytes())
    by_id = {v['id']:v for v in workbench['records']}
    for key, suffix in [('ai-video-library','index.html'), ('ai-video-catalog','catalog.json')]:
        entry = by_id[key]
        assert entry['updatedAt'] == data['updatedAt']
        assert entry['url'] == f'../{REL}/{suffix}' and entry['task'] == 'project-4'
    for name, prefix in [('index.html',''),('dashboard/index.html','../')]:
        assert f'href="{prefix}{REL}/index.html"' in (dist/name).read_text(encoding='utf-8')
    # The same input can produce several outputs. Reject duplicate output URLs,
    # not legitimate comparisons made with one prompt.
    def duplicate(d):
        copy_row = dict(d['records'][0], id='duplicate-clip')
        d['records'].append(copy_row)
    invalid = [
        duplicate,
        lambda d:d['records'][0].pop('locator'),
        lambda d:d['records'][0].update(verification='未核'),
        lambda d:d['records'][0].update(checkedAt='2026-02-30'),
        lambda d:d['records'][0].update(model='未知'),
        lambda d:d['records'][0].update(videoUrl=''),
        lambda d:d['records'][0].update(sourceUrl='https://example.org/private?sig=bad'),
        lambda d:d['records'][0].update(sourceUrl='https://example.org/private%253Ftoken%3Dbad'),
        lambda d:d['records'][0].update(videoUrl='https://user@example.org/clip.mp4'),
        lambda d:d['records'][0].update(videoUrl='javascript:void(0)'),
        lambda d:d['records'][0].update(mediaKind='video',videoUrl='https://example.org/still.gif'),
        lambda d:d['records'][0].update(promptMode='source-only', prompt='unauthorized'),
        lambda d:d['records'][0].update(promptMode='excerpt', prompt='test ' * 26),
        lambda d:d['records'][0].update(unknownField=True),
        lambda d:d.update(updatedAt='1970-01-01'),
    ]
    full = [i for i,r in enumerate(rows) if r['promptMode'] == 'licensed']
    if full:
        invalid.extend([lambda d:d['records'][full[0]].pop('licenseUrl'),
                        lambda d:d['records'][full[0]].pop('author')])
    if data['notices']:
        invalid.append(lambda d:d.update(notices={}))
    for mutate in invalid:
        bad = copy.deepcopy(data)
        mutate(bad)
        try:
            check_catalog(bad)
        except (ValueError, AssertionError):
            continue
        raise AssertionError('Rejected video test case was accepted')
    print(f'PASS: {len(rows)} video pairs, {len(full)} attributed full prompts, standalone page, search entries and {len(invalid)} negative checks')


if __name__ == '__main__':
    validate_video_library()
