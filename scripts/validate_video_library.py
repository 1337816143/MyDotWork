"""Check every published pair, permissions, cross-links and offline rendering."""
import copy
import json
import re
import subprocess
from html import escape
from html.parser import HTMLParser

from video_library import ROOT, REL, check_catalog, render, workflow, assistant_family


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
    reviewed = [r for r in rows if 'realismNote' in r]
    assert 'realism' in audit.ids and 'realism-hint' in audit.ids
    assert f'极像实拍<span>{len(reviewed)}</span>' in actual
    assert actual.count('class="realism-note"') == actual.count('class="realism-badge"') == len(reviewed)
    assert '未经人眼盲测' in actual and '不代表平台识别结果' in actual
    cards = re.findall(r'<article\b.*?</article>', actual, re.S)
    assert len(cards) == len(rows)
    for card, row in zip(cards, rows):
        assert ('class="realism-note"' in card) == ('realismNote' in row)
        if 'realismNote' in row:
            assert escape(row['realismNote']) in card
            assert '画面复核 ' + row['realismCheckedAt'] in card
    for attrs,row in zip(audit.articles,rows):
        route = workflow(row)
        assert attrs['data-workflow'] == route
        assert attrs['data-model'] == row.get('model','')
        assert attrs['data-assistant'] == row.get('assistant','') and attrs['data-family'] == assistant_family(row)
        if route == 'code-render':
            assert not attrs['data-model'] and attrs['data-assistant']
    # Exercise both assistant roles without publishing synthetic examples.
    candidate = copy.deepcopy(data)
    candidate['schema'] = 'mydotwork.ai-video.v2'
    def fixture(id, **roles):
        row = {k:v for k,v in rows[0].items() if k not in
               {'prompt','license','licenseUrl','noticeId','sourceRevision','datasetUrl','mediaSha256',
                'inputUrl','assistant','assistantModel','assistantRole','renderer','model',
                'realismNote','realismCheckedAt'}}
        row.update(id=id, origin='community', sourceName='Role fixture',
                   sourceUrl='https://example.org/prompt-'+id, videoUrl='https://example.org/result-'+id,
                   mediaKind='page', promptMode='source-only', **roles)
        return row
    c = fixture('role-code-test', assistant='Claude Code', assistantModel='Test Assistant Model',
                renderer='Example Renderer', type='code-render')
    g = fixture('role-prompt-test', assistant='ChatGPT', assistantModel='Test Prompt Model',
                model='Test Video Model', type='text-to-video', assistantRole='prompt-author')
    a = fixture('role-agent-test', assistant='ChatGPT', assistantModel='Test Prompt Model',
                model='Test Video Model', type='mixed', assistantRole='director')
    candidate['records'] += [c,g,a]
    check_catalog(candidate)
    fixture_html = render(candidate)
    assert 'data-assistant="Claude Code" data-workflow="code-render"' in fixture_html
    assert '代码渲染，非原生文生视频' in fixture_html and 'Example Renderer' in fixture_html
    assert 'data-model="Test Video Model" data-assistant="ChatGPT" data-workflow="assistant-prompt"' in fixture_html
    assert '提示词作者' in fixture_html and '成片模型' in fixture_html
    assert 'data-model="Test Video Model" data-assistant="ChatGPT" data-workflow="assistant-directed"' in fixture_html
    assert '非各镜头提交给视频模型的提示词' in fixture_html
    assert 'data-filter="workflow"' in fixture_html and 'data-filter="family"' in fixture_html
    for which,mutate in [
        (-3,lambda r:r.update(model='Test Video Model')),
        (-3,lambda r:r.pop('renderer')),
        (-3,lambda r:r.pop('assistant')),
        (-3,lambda r:r.update(assistantModel='unknown')),
        (-3,lambda r:r.update(assistantRole='director')),
        (-2,lambda r:r.pop('model')),
        (-2,lambda r:r.pop('assistant')),
        (-2,lambda r:r.update(renderer='Example Renderer')),
        (-2,lambda r:r.update(assistantModel='Test Video Model')),
        (-1,lambda r:r.pop('assistantRole')),
    ]:
        broken = copy.deepcopy(candidate)
        mutate(broken['records'][which])
        try: check_catalog(broken)
        except ValueError: pass
        else: raise AssertionError('Ambiguous assistant role was accepted')
    legacy_with_roles = dict(candidate,schema='mydotwork.ai-video.v1')
    try: check_catalog(legacy_with_roles)
    except ValueError: pass
    else: raise AssertionError('New role fields accepted by v1 schema')

    assert not re.search(r'\b(?:fetch|XMLHttpRequest|EventSource|WebSocket|sendBeacon)\s*\(', actual)
    assert "default-src 'none'" in actual and "connect-src 'none'" in actual
    scripts = re.findall(r'<script>(.*?)</script>', actual, re.S)
    assert len(scripts) == 2
    for script in scripts:
        subprocess.run(['node', '--check', '-'], input=script, check=True, text=True)
    allowed = {u for r in rows for k,u in r.items() if k.endswith('Url')}
    # Editorial sources have a separate, closed link list. They are not prompt pairs.
    note = re.findall(r'<section id="djfilm-case-sources".*?</section>', actual, re.S)
    assert len(note) == 1 and note[0].count('<li>') == 9
    sources = LibraryAudit()
    sources.feed(note[0])
    assert not sources.articles and not sources.copies and not sources.prompts
    assert {u for u in sources.links if u.startswith('https:')} == {
        'https://commons.wikimedia.org/wiki/File:Chinese_Culture_and_Movie_Center_Taipei1.jpg',
        'https://commons.wikimedia.org/wiki/File:Chinese_Culture_and_Movie_Center_Taipei2.jpg',
        'https://commons.wikimedia.org/wiki/File:Chinese_Culture_and_Movie_Center_Taipei3.jpg',
        'https://createmotion.io/motions/x-2131470229683548483/',
        'https://developers.openai.com/api/docs/guides/tools-video-understanding#analyze-an-uploaded-video',
        'https://fa.tfai.org.tw/fa/article/38435',
        'https://github.com/RezAIT00/breakwater/blob/main/post/README.md',
        'https://github.com/RezAIT00/breakwater/releases/download/v1.0.0/BREAKWATER-Trailer.mp4',
        'https://github.com/RezAIT00/breakwater/tree/main/credits',
        'https://historicengland.org.uk/images-books/photos/collection/dlm01',
        'https://metro-paris-simulator.openai.chatgpt.site/',
        'https://openai.com/index/introducing-gpt-6-3-astra/#reconstructing-a-tennis-rally',
        'https://tcmb.culture.tw/zh-tw/detail?id=189162&indexCode=Culture_Place',
        'https://video.twimg.com/amplify_video/2131508721465663488/vid/avc1/1920x1080/yqDuO436H0L32vGv.mp4',
        'https://videos.ctfassets.net/kftzwdyauwt9/312LUZ1caZyRTyJTJAsF7e/8901d99ea8142d18e8d62a562f0f1c2e/audio-video-perception-tennis-rally.mp4',
        'https://www.djfilm.tv/vlog/gpt-astra-rebuilds-cmpc-film-city',
        'https://www.dpm.org.cn/collection/paint/228226.html',
        'https://www.facebook.com/reel/1017199604270757/',
        'https://www.huxiu.com/article/4912937.html',
        'https://www.nps.gov/goga/learn/historyculture/vestiges-sutro-baths.htm',
        'https://www.youtube.com/watch?v=TdEo1-TLIBc',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=117s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=124s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=15s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=17s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=180s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=236s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=23s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=28s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=34s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=411s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=44s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=544s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=566s',
        'https://www.youtube.com/watch?v=UOhQ26BeR_s&t=5s',
        'https://x.com/Dimillian/status/2131468152685121921',
        'https://x.com/Dimillian/status/2131480908460957867',
        'https://x.com/Dimillian/status/2131480914714931497',
        'https://x.com/Khazix0918/status/2131535183144996911',
        'https://x.com/pter/status/2131511624758669562',
        'https://x.com/sharifshameem/status/2131470229683548483',
    }
    assert {u for u in sources.links if u.startswith('#clip-')} == {
        '#clip-astra-sutro-baths', '#clip-astra-crystal-palace', '#clip-astra-breakwater-trailer',
    }
    core = LibraryAudit()
    core.feed(actual.replace(note[0], ''))
    assert {u for u in core.links if u.startswith('https:')} == allowed
    assert '#djfilm-case-sources' in core.links and '#video-top' in sources.links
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
    if reviewed:
        def selected(d):
            return next(r for r in d['records'] if 'realismNote' in r)
        invalid.extend([
            lambda d:selected(d).pop('realismNote'),
            lambda d:selected(d).pop('realismCheckedAt'),
            lambda d:selected(d).update(realismNote='很像实拍'),
            lambda d:selected(d).update(realismCheckedAt='2026-02-30'),
            lambda d:selected(d).update(realismCheckedAt='2999-01-01'),
            lambda d:selected(d)['tags'].append('极像实拍'),
        ])
        if any(r['mediaKind'] != 'page' for r in reviewed):
            invalid.append(lambda d:next(r for r in d['records']
                           if 'realismNote' in r and r['mediaKind'] != 'page').pop('mediaSha256'))
    for mutate in invalid:
        bad = copy.deepcopy(data)
        mutate(bad)
        try:
            check_catalog(bad)
        except (ValueError, AssertionError):
            continue
        raise AssertionError('Rejected video test case was accepted')
    print(f'PASS: {len(rows)} video pairs, {len(full)} attributed full prompts, standalone page, search entries and {len(invalid)} negative checks')
    print('PASS: explicit author, video model, and code renderer roles; eleven unsafe role cases rejected')
    print(f'PASS: {len(reviewed)} visually reviewed clips; separate review dates, badges and disclosure')


if __name__ == '__main__':
    validate_video_library()
