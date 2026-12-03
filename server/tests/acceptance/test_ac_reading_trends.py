"""Acceptance checks for reading, discovery, and trend empty states."""
from datetime import UTC, datetime

from .conftest import admin, rfc822, rows

PARAGRAPHS = [
    '示例实验室表示，这并不意味着模型适用于所有场景。研究人员说：“这是一次示例测试。”' * 2,
    '示例测量记录了 42 个样本和 2026 年的结果，代码示例是 model.run(42)。' * 2,
    '示例团队进一步讨论了显存带宽和推理过程，并提醒读者结果仍需独立验证。' * 2,
]


def source(pipe, *, rights='full'):
    pipe.source('reading_sample', rights_mode=rights,
                rights_basis='owned_fixture' if rights == 'full' else 'public_feed_summary',
                items=[{'slug': 'one', 'title': '示例 QuantumModel42 长上下文测试',
                        'paragraphs': PARAGRAPHS, 'date': rfc822(datetime.now(UTC))}])


def article(client):
    items = client.get('/api/latest').json()['items']
    assert len(items) == 1
    response = client.get(f"/api/articles/{items[0]['id']}")
    assert response.status_code == 200
    return response.json()


def test_ac07_translation_provenance_and_alignment(pipe, client):
    """AC-06/07: a reviewed translation aligns with source and records model provenance."""
    source(pipe)
    pipe.drain()
    doc = article(client)
    assert doc['mode'] == 'full'
    assert doc['reading']['segments']
    assert all(s['id'] and s['zh'] and s['en'] for s in doc['reading']['segments'])
    translation = doc['provenance']['translation']
    assert translation['review']['result'] in ('passed', 'passed_minor')
    run = translation['run']
    assert run['requested_model'] and run['resolved_model'] == 'fake/' + run['requested_model']
    assert run['started_at'] and run['completed_at']


def test_ac12_empty_trends(client):
    """AC-12: an empty installation reports no invented trends."""
    trends = client.get('/api/home').json()['trending']
    assert trends['status'] in ('empty', 'never')
    assert trends['items'] == []


def test_ac19_redirect_and_featured_word(client):
    """AC-19: retired entries resolve to their replacement and featured terms are approved."""
    entries = rows("SELECT id FROM glossary_entries WHERE status = 'approved' ORDER BY id LIMIT 2")
    old, target = (entry['id'] for entry in entries)
    admin(client)
    response = client.post(f'/api/admin/glossary/{old}/retire',
                           json={'reason': 'Synthetic acceptance test', 'redirect_to': target})
    assert response.status_code == 200, response.text
    assert client.get(f'/api/glossary/{old}').json()['id'] == target
    featured = client.get('/api/featured-word').json()
    assert featured is not None
    assert featured['entry']['status'] == 'approved'


def test_ac27_search_and_withdrawal(pipe, client):
    """AC-27: searchable Chinese, English and model IDs disappear after withdrawal."""
    source(pipe)
    pipe.drain()
    doc = article(client)
    for term in ('长上下文', 'QuantumModel42', 'Sample'):
        assert doc['id'] in {hit['id'] for hit in client.get('/api/search', params={'q': term}).json()['items']}
    admin(client)
    response = client.post(f"/api/admin/articles/{doc['id']}/withdraw", json={'reason': 'Synthetic test'})
    assert response.status_code == 200, response.text
    for term in ('长上下文', 'QuantumModel42', 'Sample'):
        assert doc['id'] not in {hit['id'] for hit in client.get('/api/search', params={'q': term}).json()['items']}
    assert doc['id'] not in {item['id'] for item in client.get('/api/latest').json()['items']}


def test_ac06_major_translation_finding_blocks_reading(pipe, client, fake):
    """AC-06: a major omission in a translation is recorded and prevents its display."""
    from cain.providers.fake_generators import translation_output

    def omitted_negation(user, rng):
        result = translation_output(user, rng)
        for segment in result['segments']:
            segment['text'] = segment['text'].replace('并不意味着', '意味着')
        return result

    fake.generators['TranslationOutput'] = omitted_negation
    fake.script['ReviewOutput'] = [
        {'result': 'passed', 'covered_segment_ids': ['s1', 's2', 's3', 's4'], 'findings': []},
        *[{'result': 'issues', 'covered_segment_ids': ['s1', 's2', 's3', 's4'], 'findings': [
            {'severity': 'major', 'category': 'negation', 'segment_ids': ['s1'],
             'explanation': 'Sample translation omits the negation.'}]} for _ in range(5)],
    ]
    source(pipe)
    pipe.drain()
    # D-038: an unreviewed translation does not downgrade the story to a card — it is not on the site
    assert client.get('/api/latest').json()['items'] == []
    reviews = rows("SELECT findings FROM review_versions WHERE target_type = 'translation'")
    assert any(f['severity'] == 'major' for review in reviews for f in review['findings'])
