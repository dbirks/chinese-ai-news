"""ING-04 tests: URL canonicalization + fingerprints. Pure functions, no I/O."""
from __future__ import annotations

import re

import pytest

from cain.extract import fingerprint as fp
from cain.extract.urls import canonicalize, host_of


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        # scheme/host lowercased, default port dropped, fragment removed
        ("HTTP://Example.COM:80/Blog/Post.HTML#comments", "http://example.com/Blog/Post.HTML"),
        ("https://Example.com:443/a", "https://example.com/a"),
        ("https://example.com:8080/a?x=1", "https://example.com:8080/a?x=1"),  # non-default port kept
        ("//example.com/a", "//example.com/a"),  # nothing to resolve against
        # tracking params go, identity params stay (sorted)
        ("https://example.com/a?utm_source=weibo&utm_medium=x&id=42", "https://example.com/a?id=42"),
        ("https://example.com/a?spm=0.a.b.c&ref=app&id=7", "https://example.com/a?id=7"),
        ("https://example.com/a?utm_campaign=s&share_token=t&scene=1&from=weixin&source=timeline", "https://example.com/a"),
        ("https://example.com/a?wfr=spider&isappinstalled=0&mc_cid=1&mc_eid=2&fbclid=3&gclid=4", "https://example.com/a"),
        ("https://example.com/a?z=1&a=2&m=3", "https://example.com/a?a=2&m=3&z=1"),
        ("https://example.com/a?post=123&utm_source=x", "https://example.com/a?post=123"),
        ("https://example.com/a?id=", "https://example.com/a?id="),  # blank-but-meaningful kept
        # trailing slash stripped except at root
        ("https://example.com/blog/", "https://example.com/blog"),
        ("https://example.com/", "https://example.com/"),
        ("https://example.com", "https://example.com/"),
        # percent-encoding hex normalized to upper case, value otherwise untouched
        ("https://example.com/a%2fb%2Fc", "https://example.com/a%2Fb%2Fc"),
        ("https://example.com/%e4%b8%ad", "https://example.com/%E4%B8%AD"),
        ("https://example.com/a?u=x%2by%3dz", "https://example.com/a?u=x%2By%3Dz"),
    ],
)
def test_canonicalize(url, expected):
    assert canonicalize(url) == expected


@pytest.mark.parametrize(
    ("url", "base", "expected"),
    [
        ("post/1.html", "https://example.com/blog/index.html", "https://example.com/blog/post/1.html"),
        ("./post/1.html", "https://example.com/blog/index.html", "https://example.com/blog/post/1.html"),
        ("../about.html", "https://example.com/blog/index.html", "https://example.com/about.html"),
        ("/x?y=2", "https://example.com/blog/", "https://example.com/x?y=2"),
        ("#frag", "https://example.com/blog/", "https://example.com/blog"),
        ("?page=2", "https://example.com/blog/", "https://example.com/blog?page=2"),
        (
            "https://other.example/p?utm_source=x&a=1",
            "https://example.com/blog/index.html",
            "https://other.example/p?a=1",
        ),
        # same page reached with/without tracking must canonicalize identically (dedupe depends on it)
        (
            "post.html?utm_source=weixin",
            "https://example.com/blog/index.html",
            canonicalize("https://example.com/blog/post.html"),
        ),
    ],
)
def test_canonicalize_relative(url, base, expected):
    assert canonicalize(url, base=base) == expected


def test_canonicalize_is_idempotent():
    for url in (
        "HTTP://Example.COM:80/a/?utm_source=x&q=%2f1#frag",
        "https://example.com/blog/",
        "https://example.com/a?b=2&a=1",
    ):
        once = canonicalize(url)
        assert canonicalize(once) == once


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("https://Example.COM:8443/path", "example.com"),
        ("http://127.0.0.1:9100/x", "127.0.0.1"),
        ("HTTPS://example.com", "example.com"),
        ("not a url", ""),
    ],
)
def test_host_of(url, host):
    assert host_of(url) == host


# --------------------------------------------------------------------------- fingerprint


def test_sha256_text_is_stable_and_unicode_safe():
    a = fp.sha256_text("深度学习的训练成本")
    assert a == fp.sha256_text("深度学习的训练成本")
    assert re.fullmatch(r"[0-9a-f]{64}", a)
    assert a != fp.sha256_text("深度学习的训练费用")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  a\u200bb \u00a0 c ", "ab c"),  # zero-width removed, whitespace collapsed
        ("\ufeff标题\u200d  正文\n\t更多", "标题 正文 更多"),
        ("ＡＢＣ１２３", "ABC123"),  # NFKC folds full-width
        ("soft­hyphen", "softhyphen"),
        ("", ""),
    ],
)
def test_normalize_text(raw, expected):
    assert fp.normalize_text(raw) == expected


# Synthetic, article-shaped text (what the extract stage actually fingerprints). Every sentence
# here is invented test data; the module docstring in fingerprint.py records the bit distances.
ARTICLE_ZH = """本周开源社区发布了新的混合专家模型，参数规模达到六千亿，激活部分约三十亿。作者在技术报告里写到，
训练数据的清洗流程仍然是竞争的关键，去重与质量打分比单纯的语料规模更重要。
推理成本的下降主要来自量化与缓存策略的改进：多位独立开发者复现了推理部分，并报告了显存占用、首字延迟与每秒token数的具体数字。
也有人提醒，评测集污染问题尚未解决，公开榜单之间的可比性有限；本文全部内容为自动化测试所用的合成文本，不代表任何真实事件。"""

OTHER_ARTICLE_ZH = """一家中国公司宣布完成新一轮融资，估值约二十亿美元，资金将用于海外数据中心与人才培养。管理层在采访中表示
不会开放模型权重，只提供付费接口，并向企业客户提供微调与私有化部署服务。
分析师认为这会加剧行业分化，促使更多中小团队转向开源权重路线，同时上游芯片供应的不确定性仍在影响训练排期。
文中出现的公司与数字均为合成测试数据，与真实世界无关。"""


def test_simhash_same_text_is_identical_despite_layout():
    a, b = fp.simhash64(ARTICLE_ZH), fp.simhash64(ARTICLE_ZH.replace("，", "，\n") + "\n\n　")
    assert fp.hamming(a, b) == 0  # whitespace is not part of the shingle stream
    assert fp.near_duplicate(a, fp.simhash64(ARTICLE_ZH + " "))


def test_simhash_small_edit_is_near_duplicate():
    edited = ARTICLE_ZH.replace("六千亿", "七千亿")
    assert edited != ARTICLE_ZH
    assert fp.near_duplicate(fp.simhash64(ARTICLE_ZH), fp.simhash64(edited))
    assert fp.hamming(fp.simhash64(ARTICLE_ZH), fp.simhash64(edited)) <= 6


def test_simhash_different_articles_are_far_apart():
    assert not fp.near_duplicate(fp.simhash64(ARTICLE_ZH), fp.simhash64(OTHER_ARTICLE_ZH))
    assert fp.hamming(fp.simhash64(ARTICLE_ZH), fp.simhash64(OTHER_ARTICLE_ZH)) > 20


def test_simhash_syntactic_duplicate_is_near():
    """Same story republished with a different opening paragraph (syndication shape, ING-04)."""
    syndicated = ARTICLE_ZH.replace("本周开源社区发布了新的混合专家模型", "据社区消息，开源社区发布了新的混合专家模型")
    assert fp.near_duplicate(fp.simhash64(ARTICLE_ZH), fp.simhash64(syndicated))


def test_simhash_english_too():
    body = (
        "This synthetic engineering post describes how the team shrank serving costs for a medium "
        "language model: they quantised the weights to four bits, added a prefix cache for repeated "
        "prompts, and moved batch scheduling off the critical path. Measured end to end latency fell "
        "by roughly a third on the same hardware, while throughput doubled for offline evaluation "
        "runs. The appendix lists the exact benchmark commands so independent readers can reproduce "
        "the numbers. Everything here is invented for tests."
    )
    edited = body.replace("quantised", "pruned")
    unrelated = (
        "A separate note on procurement: several domestic chip vendors announced updated roadmaps, "
        "and analysts expect memory prices to stay volatile through next year, which will shape "
        "training budgets for smaller laboratories that cannot commit to long-term contracts."
    )
    assert fp.near_duplicate(fp.simhash64(body), fp.simhash64(edited))
    assert not fp.near_duplicate(fp.simhash64(body), fp.simhash64(unrelated))


def test_simhash_short_snippets_are_noisy_by_design():
    """Documented caveat: at snippet length one word can move > 6 bits, so exact sha256 dedupe first."""
    a = fp.simhash64("The quick brown fox jumps over the lazy dog near the river bank today")
    b = fp.simhash64("The quick brown fox leaps over the lazy dog near the river bank today")
    assert not fp.near_duplicate(a, b)  # advisory only at this length
    assert fp.near_duplicate(a, b, threshold=12)  # a looser threshold still catches it
    exact = fp.sha256_text("The quick brown fox jumps over the lazy dog near the river bank today")
    assert exact != fp.sha256_text("The quick brown fox leaps over the lazy dog near the river bank today")


def test_simhash_is_signed_bigint():
    values = [fp.simhash64(t) for t in (ARTICLE_ZH, OTHER_ARTICLE_ZH, "hello world", "x", "", "a" * 5000, "中文")]
    assert all(isinstance(v, int) for v in values)
    assert all(-(1 << 63) <= v < (1 << 63) for v in values)  # Postgres bigint


def test_simhash_empty_text():
    assert fp.simhash64("") == 0
    assert fp.simhash64("   ") == 0


def test_hamming_and_threshold():
    assert fp.hamming(0b1111, 0b0000) == 4
    assert fp.hamming(0, 0) == 0
    assert fp.near_duplicate(5, 5, threshold=0)
    assert not fp.near_duplicate(0, (1 << 64) - 1, threshold=6)
    # signed / unsigned spellings of the same bit pattern agree
    assert fp.hamming(-1, 0) == 64
    assert fp.hamming((1 << 64) - 1, 0) == 64
