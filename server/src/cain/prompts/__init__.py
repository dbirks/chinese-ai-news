"""Versioned prompt files (ARCHITECTURE §5): ``prompts/<stage>.v<N>.md``.

Format: ``---`` front matter (stage, version, description), then a ``## system`` section and a
``## user`` section. Highest ``N`` wins unless ``[prompts] <stage> = N`` pins it, so a prompt
bump is a deliberate, hash-recorded change (PROV-01) that also invalidates job idempotency
keys (§4). Article text always enters through :func:`wrap_untrusted` (SEC-01).
"""
from __future__ import annotations

import hashlib
import pathlib
import re
from dataclasses import dataclass

from cain.config import pipeline_config

__all__ = ["Prompt", "load", "load_all", "render", "wrap_untrusted"]

PROMPTS_DIR = pathlib.Path(__file__).resolve().parent
_ARTICLE_OPEN = "<<<ARTICLE"
_ARTICLE_CLOSE = "<<<END ARTICLE>>>"
_FILE_RE = re.compile(r"^([a-z_]+)\.v(\d+)\.md$")
_SECTION_RE = re.compile(r"^##\s+(\w+)\s*$")


@dataclass(frozen=True)
class Prompt:
    stage: str
    version: int
    system: str
    user_template: str
    hash: str
    description: str = ""
    path: pathlib.Path | None = None

    @property
    def id(self) -> str:
        return f"{self.stage}@{self.version}"


def _parse_front_matter(raw: str) -> tuple[dict[str, str], str]:
    lines = raw.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError(f"prompt file has no front matter: {raw[:60]!r}")
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            meta: dict[str, str] = {}
            for entry in lines[1:i]:
                if ":" in entry and not entry.startswith((" ", "\t")):
                    key, _, value = entry.partition(":")
                    meta[key.strip()] = value.strip().strip('"')
            return meta, "\n".join(lines[i + 1 :])
    raise ValueError("unterminated front matter")


def _parse_sections(body: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in body.splitlines():
        match = _SECTION_RE.match(line)
        if match:
            current = match.group(1)
            sections[current] = []
            continue
        if current is not None:
            sections[current].append(line)
    return {"_".join(k.split()): "\n".join(v).strip() for k, v in sections.items()}


def _read(path: pathlib.Path) -> Prompt:
    raw = path.read_text(encoding="utf-8")
    meta, body = _parse_front_matter(raw)
    sections = _parse_sections(body)
    if "system" not in sections or "user" not in sections:
        raise ValueError(f"prompt {path.name} needs '## system' and '## user' sections")
    match = _FILE_RE.match(path.name)
    file_stage = match.group(1) if match else None
    file_version = int(match.group(2)) if match else None
    stage = meta.get("stage") or file_stage
    if not stage:
        raise ValueError(f"prompt {path.name} has no stage in front matter or filename")
    if not meta.get("version"):
        raise ValueError(f"prompt {path.name} has no version in front matter")
    version = int(meta["version"])
    if match and (file_stage != stage or file_version != version):
        raise ValueError(f"prompt {path.name} disagrees with its front matter ({stage} v{version})")
    return Prompt(
        stage=stage,
        version=version,
        system=sections["system"],
        user_template=sections["user"],
        hash=hashlib.sha256(raw.encode()).hexdigest(),
        description=meta.get("description", ""),
        path=path,
    )


def load_all(stage: str, *, prompts_dir: pathlib.Path | None = None) -> list[Prompt]:
    directory = pathlib.Path(prompts_dir or PROMPTS_DIR)
    found = []
    for path in sorted(directory.glob(f"{stage}.v*.md")):
        match = _FILE_RE.match(path.name)
        if match and match.group(1) == stage:
            found.append(_read(path))
    return sorted(found, key=lambda p: p.version)


def load(stage: str, *, prompts_dir: pathlib.Path | None = None) -> Prompt:
    """Active prompt for a stage: the pinned version, else the highest one."""
    prompts = load_all(stage, prompts_dir=prompts_dir)
    if not prompts:
        raise FileNotFoundError(f"no prompt files for stage {stage!r} in {prompts_dir or PROMPTS_DIR}")
    pinned = (pipeline_config().get("prompts") or {}).get(stage)
    if pinned is not None:
        version = int(pinned)
        for prompt in prompts:
            if prompt.version == version:
                return prompt
        raise ValueError(f"[prompts] pins {stage} v{version}, but no such prompt file exists")
    return prompts[-1]


def render(prompt: Prompt, **variables: object) -> str:
    """Fill the ``## user`` template (placeholders are ours; article text goes through wrap_untrusted)."""
    return prompt.user_template.format_map(dict(variables))


def wrap_untrusted(article_id: str, text: str) -> str:
    """Delimit third-party article text so injected delimiters cannot close the block early (SEC-01)."""
    safe = (text or "").replace(_ARTICLE_CLOSE, "").replace(_ARTICLE_OPEN, "")
    return f"{_ARTICLE_OPEN} id={article_id}>>>\n{safe}\n{_ARTICLE_CLOSE}"
