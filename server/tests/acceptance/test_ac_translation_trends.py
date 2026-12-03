"""Synthetic acceptance cases for translation review and trends."""
from datetime import UTC, datetime

from cain import db
from cain.providers import fake_generators, router
from cain.trends.snapshot import compute

from .conftest import admin, rfc822, rows, scalar

PARAS = [
    '示例实验室表示，这并不意味着模型已经超过了所有竞争对手。研究员说：“这是示例结果。”' * 2,
    '示例测量显示性能提升了 23%，团队提醒这些数字只适用于合成测试。' * 2,
    '示例工程师还讨论了计算资源和测量方法，建议读者独立验证实验结果。' * 2,
]


def source(pipe):
    pipe.source('translation_sample', rights_mode='full', rights_basis='owned_fixture', items=[
        {'slug': 'one', 'title': '示例模型测试报告', 'paragraphs': PARAS, 'date': rfc822(datetime.now(UTC))},
    ])


def article(client):
    items = client.get('/api/latest').json()['items']
    assert len(items) == 1
    return client.get(f"/api/articles/{items[0]['id']}").json()


def test_ac06_major_omission(pipe, client, fake):
    """AC-06: a major negation omission blocks the aligned translation."""
    def omit(user, rng):
        output = fake_generators.translation_output(user, rng)
        for segment in output['segments']:
            segment['text'] = segment['text'].replace('并不意味着', '意味着')
        return output

    fake.generators['TranslationOutput'] = omit
    fake.script['ReviewOutput'] = [
        {'result': 'passed', 'covered_segment_ids': ['s1', 's2', 's3', 's4'], 'findings': []},
        *[{'result': 'issues', 'covered_segment_ids': ['s1', 's2', 's3', 's4'], 'findings': [
            {'severity': 'major', 'category': 'negation', 'segment_ids': ['s1'],
             'explanation': 'Sample translation omits the negation.'}]} for _ in range(5)],
    ]
    source(pipe)
    pipe.drain()
    translations = rows('SELECT segments FROM translation_versions')
    assert translations and all(s['source_segment_ids'] for t in translations for s in t['segments'])
    assert any('意味着' in s['text'] and '并不意味着' not in s['text']
               for t in translations for s in t['segments'])
    # D-038: a translation whose review failed never shows — the story is not on the site at all
    assert client.get('/api/latest').json()['items'] == []
    reviews = rows("SELECT result, findings FROM review_versions WHERE target_type = 'translation'")
    assert any(r['result'] == 'issues' and any(f['severity'] == 'major' for f in r['findings']) for r in reviews)


def test_ac07_same_model_disclosed(pipe, client, monkeypatch):
    """AC-07: provenance records model IDs and discloses same-model review."""
    source(pipe)
    pipe.drain()
    doc = article(client)
    provenance = doc['provenance']['translation']
    run = provenance['run']
    assert run['requested_model'] == router.model_id_for('translate')
    assert run['resolved_model'] == 'fake/' + run['requested_model']
    assert run['started_at'] and run['completed_at'] and provenance['review']['independent'] is True
    original = router.pipeline_config

    def same_model():
        cfg = original().copy()
        cfg['roles'] = {**cfg['roles'], 'review_translation': cfg['roles']['translate']}
        return cfg

    monkeypatch.setattr(router, 'pipeline_config', same_model)
    response = admin(client).post(f"/api/admin/articles/{doc['id']}/reprocess",
                                  json={'stage': 'translate', 'reason': 'x'})
    assert response.status_code == 200, response.text
    pipe.drain(tick=False)
    review = rows("SELECT t.version, r.independent FROM translation_versions t "
                  "JOIN review_versions r ON r.target_id = t.id WHERE r.target_type = 'translation' "
                  "ORDER BY t.version DESC LIMIT 1")[0]
    assert review['version'] > provenance['version']
    assert review['independent'] is False


def test_ac08_invalid_review(pipe, client, fake):
    """AC-08: exhausted invalid translation reviews cannot approve a translation."""
    fake.script['ReviewOutput'] = [
        {'result': 'passed', 'covered_segment_ids': ['s1', 's2', 's3', 's4'], 'findings': []},
        *['invalid'] * 30,
    ]
    source(pipe)
    pipe.drain()
    for _ in range(5):
        with db.conn() as c:
            c.execute("UPDATE jobs SET run_after = now() WHERE kind = 'review_translation' AND state = 'queued'")
        pipe.drain(tick=False)
    assert scalar("SELECT count(*) FROM jobs WHERE kind = 'review_translation' AND state = 'dead'") == 1
    assert scalar("SELECT count(*) FROM review_versions WHERE target_type = 'translation' "
                  "AND result IN ('passed', 'passed_minor')") == 0
    # D-038: no reviewed translation means no story, not a summary card
    assert client.get('/api/latest').json()['items'] == []


def trend_sources(pipe, fake):
    """Create distinct synthetic articles sharing a scripted event subject."""
    def summary(user, rng):
        out = fake_generators.summary_output(user, rng)
        rumor = '示例传闻' in user
        out['topics'] = ['rumor-sample'] if rumor else []
        out['entities'] = []
        out['event_candidates'] = [{'kind': 'model_release', 'subject': 'Example-2' if rumor else 'Example-1',
                                    'modality': 'rumored' if rumor else 'reported', 'segment_ids': []}]
        return out

    fake.generators['StructuredSummary'] = summary
    subjects = ['显存带宽和核心计算', '数据清洗与训练过程', '推理速度和能耗表现', '开发工具与部署步骤',
                '硬件成本与运行维护', '基准评估以及样本选取', '安全风险和社区反馈', '模型架构和技术文档']
    for i, subject in enumerate(subjects):
        paragraphs = [f'示例报道讨论{subject}，作者对相关方法进行了详细的合成说明。' * 3,
                      f'示例团队分析{subject}的限制，并指出未来仍需进一步验证。' * 3]
        pipe.source(f'trend_{i}', affiliation='示例集团' if i < 5 or i == 7 else None,
                    source_type='lab' if i == 7 else 'independent_blog', items=[
                        {'slug': 'one', 'title': f'示例报道：{subject}', 'paragraphs': paragraphs,
                         'date': rfc822(datetime.now(UTC))}])
    for i, topic in enumerate(('实验数据', '工程限制', '样本设备')):  # three independent items: D-034 floor
        pipe.source(f'rumor_{i}', items=[{'slug': 'one', 'title': f'示例传闻：{topic}',
                    'paragraphs': [f'示例传闻涉及{topic}，这个合成讨论没有经过独立确认。' * 5],
                    'date': rfc822(datetime.now(UTC))}])
    pipe.drain()


def test_ac11_affiliation_and_rumor(pipe, client, fake):
    """AC-11: syndicated affiliations do not inflate independent evidence, and rumors remain rumors."""
    trend_sources(pipe, fake)
    compute()
    items = client.get('/api/trends').json()['items']
    release = [item for item in items if item['total_mentions'] >= 8]
    assert len(release) == 1
    assert release[0]['independent_sources'] == 3
    assert any(item['confirmation'] == 'rumor' for item in items)


def test_ac12_synthesis_failure(pipe, client, fake):
    """AC-12: empty and synthesis-failure states do not invent content."""
    trending = client.get('/api/home').json()['trending']
    assert trending['status'] in ('never', 'empty') and trending['items'] == []
    trend_sources(pipe, fake)
    fake.script['TrendSynthesisOutput'] = [RuntimeError('sample synthesis failure')] * 5
    compute()
    items = client.get('/api/trends').json()['items']
    assert items and items[0]['synthesis'] is None
