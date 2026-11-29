"""Editorial entity registry management (ENT-01, ADM-05).

``cain.entities.resolve`` only ever *reads* the registry: a mention resolves when exactly one
**approved** profile of the same kind matches the surface exactly, and stays unresolved when the
name is shared (ENT-04: an honest empty card beats a merged biography). Nothing in the pipeline
inserts an ``entities`` row — profiles carry human-attached evidence, so they need an editorial
write path, which is this module.

Rules that encode the spec rather than CRUD convenience:

* **Names are not identifiers.** Two approved profiles may share a Chinese name (AC-15); creating a
  second one is allowed and reported back as ``same_name`` so the editor sees the ambiguity the
  resolver will hit. Nothing here merges or dedupes by name (ENT-01).
* **Evidence or it is not approved.** ``status='approved'`` is reachable only through
  :func:`approve`, which requires an https source for a role (or an explicit evidence URL) — the
  public card links to sources the pipeline never fetched otherwise (ANN-07's lesson).
* **Dated roles.** Every ``profile.roles`` entry needs an ``as_of`` date and an https
  ``source_url``: ENT-02 distinguishes the role at the time from the present role, and an undated
  affiliation is exactly the "asserted from an old interview" failure the spec forbids.
* **Every write is audited** with a reason, like the rest of the admin surface.

Profiles are stored as the JSON shape the projection already reads
(``{roles:[{role,org,as_of,source_url}], why_relevant, last_checked}`` — ARCHITECTURE §8).
"""
from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit

from cain import db, ids, log

logger = log.get("admin.entities")

__all__ = ["KINDS", "approve", "create", "get", "list_entities", "retire", "update"]

#: the kinds the registry accepts (`entities.kind`; the resolver matches four of them by name)
KINDS = ("person", "organization", "model", "project", "place")
#: statuses an editor may set directly — ``approved`` has its own action
EDITABLE_STATUSES = ("unreviewed", "ambiguous")
STATUS_APPROVED = "approved"
STATUS_RETIRED = "retired"

MAX_NAMES = 200
MAX_ALIASES = 50
MAX_ROLES = 20
MAX_TEXT = 2000
_NEWLINE = re.compile(r"[\r\n\t]")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _fail(message: str, status: int = 422) -> None:
    from cain.admin.service import AdminError

    raise AdminError(message, status=status)


def _is_https(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname)


def _name(value: Any, field: str, *, required: bool = False) -> str | None:
    if value is None:
        if required:
            _fail(f"{field} is required")
        return None
    if not isinstance(value, str):
        _fail(f"{field} must be a string")
    text = " ".join(value.split())
    if not text:
        if required:
            _fail(f"{field} is required")
        return None
    if len(text) > MAX_NAMES or _NEWLINE.search(text):
        _fail(f"{field} must be a single line of at most {MAX_NAMES} characters")
    return text


def _aliases(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, list | tuple):
        _fail("aliases must be a list of strings")
    out: list[str] = []
    for item in value:
        text = _name(item, "alias")
        if text and text not in out:
            out.append(text)
    if len(out) > MAX_ALIASES:
        _fail(f"at most {MAX_ALIASES} aliases are allowed")
    return out


def _as_of(value: Any) -> str:
    """An ``as_of`` for one role: a real date, stored as ISO text (never '2026-ish')."""
    if isinstance(value, datetime):
        return value.astimezone(UTC).date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str) and _DATE_RE.match(value.strip()):
        try:
            return date.fromisoformat(value.strip()).isoformat()
        except ValueError:
            pass
    _fail("every profile role needs as_of as an ISO date (YYYY-MM-DD)")
    raise AssertionError  # unreachable: _fail raises


def _roles(value: Any) -> list[dict[str, Any]]:
    if value in (None, []):
        return []
    if not isinstance(value, list):
        _fail("profile.roles must be a list of objects")
    if len(value) > MAX_ROLES:
        _fail(f"at most {MAX_ROLES} roles are allowed")
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(value, start=1):
        if not isinstance(item, dict):
            _fail(f"role {idx} must be an object")
        role = _name(item.get("role"), f"role {idx} role", required=True)
        org = _name(item.get("org"), f"role {idx} org")
        if not _is_https(item.get("source_url")):
            _fail(f"role {idx} needs an https source_url (evidence for the affiliation)")
        out.append({"role": role, "org": org, "as_of": _as_of(item.get("as_of")),
                    "source_url": str(item["source_url"]).strip()})
    return out


def _profile(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        _fail("profile must be an object")
    unknown = set(value) - {"roles", "why_relevant", "last_checked", "source_url"}
    if unknown:
        _fail(f"unknown profile field(s): {', '.join(sorted(unknown))}")
    out: dict[str, Any] = {"roles": _roles(value.get("roles"))}
    if "why_relevant" in value:
        out["why_relevant"] = _name(value["why_relevant"], "profile.why_relevant")
    if value.get("source_url") is not None:
        if not _is_https(value["source_url"]):
            _fail("profile.source_url must be an https URL")
        out["source_url"] = str(value["source_url"]).strip()
    if value.get("last_checked") is not None:
        out["last_checked"] = _as_of(value["last_checked"])
    return out


def _disambiguation(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        _fail(f"disambiguation must be a string of at most {MAX_TEXT} characters")
    text = _NEWLINE.sub(" ", value)
    text = " ".join(text.split())
    return text or None


_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")


def _entity_id(value: Any) -> str:
    """An optional caller-supplied id (stable registry seeds); generated when absent."""
    if value is None or not str(value).strip():
        return ids.new_id("ent")
    text = str(value).strip()
    if not _ID_RE.match(text):
        _fail("id must be 1-64 characters of letters, digits, '.', '_', ':' or '-'")
    return text


def _validated(data: dict[str, Any], *, creating: bool) -> dict[str, Any]:
    """Normalised columns from an editor payload; raises AdminError on anything malformed."""
    if not isinstance(data, dict):
        _fail("the entity must be an object")
    unknown = set(data) - {"id", "kind", "name_zh", "name_en", "aliases", "disambiguation",
                           "profile", "status"}
    if unknown:
        _fail(f"unknown entity field(s): {', '.join(sorted(unknown))}")

    out: dict[str, Any] = {}
    if "kind" in data or creating:
        kind = data.get("kind")
        if kind not in KINDS:
            _fail(f"kind must be one of {list(KINDS)}")
        out["kind"] = kind
    name_zh = _name(data.get("name_zh"), "name_zh") if "name_zh" in data or creating else None
    name_en = _name(data.get("name_en"), "name_en") if "name_en" in data or creating else None
    if creating and not (name_zh or name_en):
        _fail("an entity needs name_zh or name_en (a profile with no name is not a profile)")
    if name_zh is not None:
        out["name_zh"] = name_zh
    if name_en is not None:
        out["name_en"] = name_en
    if "aliases" in data:
        out["aliases"] = _aliases(data["aliases"])
    if "disambiguation" in data:
        out["disambiguation"] = _disambiguation(data["disambiguation"])
    if "profile" in data:
        out["profile"] = _profile(data["profile"])
    if "status" in data:
        status = data["status"]
        if status == STATUS_APPROVED:
            _fail("status 'approved' requires the approve action — approval needs evidence", 400)
        if status not in EDITABLE_STATUSES:
            _fail(f"status must be one of {list(EDITABLE_STATUSES)} (retire uses the retire action)")
        out["status"] = status
    return out


def _same_name(c: Any, *, kind: str, names: list[str], exclude_id: str | None = None) -> list[str]:
    """Other rows of the same kind sharing a name — the ambiguity the resolver will report (ENT-01)."""
    surfaces = [n for n in names if n]
    if not surfaces:
        return []
    rows = c.execute(
        """
        SELECT id, status FROM entities
        WHERE kind = %s
          AND (name_zh = ANY(%s) OR name_en = ANY(%s) OR aliases && %s::text[])
          AND id <> %s
        """,
        (kind, surfaces, surfaces, surfaces, exclude_id or ""),
    ).fetchall()
    return [r["id"] for r in rows if r["status"] == STATUS_APPROVED]


def _json(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for key in ("created_at", "updated_at"):
        if isinstance(out.get(key), datetime):
            out[key] = out[key].astimezone(UTC).isoformat()
    return out


def _fetch(c: Any, entity_id: str) -> dict[str, Any]:
    row = c.execute("SELECT * FROM entities WHERE id = %s", (entity_id,)).fetchone()
    if row is None:
        _fail(f"entity {entity_id} not found", 404)
    return row


def get(entity_id: str) -> dict[str, Any]:
    with db.conn() as c:
        return _json(_fetch(c, entity_id))


def list_entities(*, q: str | None = None, kind: str | None = None, status: str | None = None,
                  limit: int = 25) -> dict[str, Any]:
    """Search names and aliases (ADM-05): what the editor needs to spot a name collision."""
    limit = max(1, min(int(limit), 100))
    where: list[str] = []
    params: list[Any] = []
    if q:
        needle = f"%{' '.join(str(q).split())}%"
        where.append("(name_zh ILIKE %s OR name_en ILIKE %s OR EXISTS "
                     "(SELECT 1 FROM unnest(aliases) AS a WHERE a ILIKE %s))")
        params += [needle, needle, needle]
    if kind:
        where.append("kind = %s")
        params.append(kind)
    if status:
        where.append("status = %s")
        params.append(status)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    with db.conn() as c:
        rows = c.execute(
            f"SELECT * FROM entities {clause} ORDER BY kind, name_en NULLS LAST, name_zh, id "
            f"LIMIT {limit}", params,
        ).fetchall()
        for row in rows:
            row["same_name"] = _same_name(c, kind=row["kind"],
                                          names=[row["name_zh"], row["name_en"], *(row["aliases"] or [])],
                                          exclude_id=row["id"])
    return {"count": len(rows), "entities": [_json(r) for r in rows]}


def create(data: dict[str, Any], *, actor: str, reason: str) -> dict[str, Any]:
    """Insert an unreviewed (or ambiguous) profile. Approval is a separate, evidence-checked action."""
    from cain.admin.service import _audit, _require_reason

    reason = _require_reason(reason)
    fields = _validated(data, creating=True)
    entity_id = _entity_id(data.get("id"))
    profile = fields.get("profile") or {"roles": []}

    with db.conn() as c:
        if c.execute("SELECT 1 FROM entities WHERE id = %s", (entity_id,)).fetchone():
            _fail(f"entity {entity_id} already exists (use update)", 409)
        c.execute(
            """
            INSERT INTO entities (id, kind, name_en, name_zh, aliases, disambiguation, profile, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (entity_id, fields["kind"], fields.get("name_en"), fields.get("name_zh"),
             fields.get("aliases", []), fields.get("disambiguation"), db.Jsonb(profile),
             fields.get("status", "unreviewed")),
        )
        same = _same_name(c, kind=fields["kind"],
                          names=[fields.get("name_zh"), fields.get("name_en"), *fields.get("aliases", [])],
                          exclude_id=entity_id)
        _audit(c, actor=actor, action="entity_create", target_type="entity", target_id=entity_id,
               reason=reason, after={"kind": fields["kind"], "name_zh": fields.get("name_zh"),
                                     "name_en": fields.get("name_en"), "same_name": same})
    logger.info("entity created", extra={"entity_id": entity_id, "actor": actor, "same_name": len(same)})
    return {"entity_id": entity_id, "created": True, "same_name": same, "entity": get(entity_id)}


def update(entity_id: str, data: dict[str, Any], *, actor: str, reason: str) -> dict[str, Any]:
    """Patch the names, aliases, disambiguation or profile of an entity (never its approval).

    A supplied ``profile`` merges over the stored one, but its ``roles`` *replace* the stored roles:
    a role an editor removes is gone, not kept "just in case" (ENT-02/ENT-06).
    """
    from cain.admin.service import _audit, _require_reason

    reason = _require_reason(reason)
    fields = _validated({k: v for k, v in data.items() if k != "id"}, creating=False)
    if not fields:
        _fail("nothing to update", 400)

    with db.conn() as c:
        before = _fetch(c, entity_id)
        merged_profile = {**(before["profile"] or {}), **fields["profile"]} if "profile" in fields else None
        sets = ["updated_at = now()"]
        params: list[Any] = []
        for col in ("kind", "name_zh", "name_en", "aliases", "disambiguation", "status"):
            if col in fields:
                sets.append(f"{col} = %s")
                params.append(fields[col])
        if merged_profile is not None:
            sets.append("profile = %s")
            params.append(db.Jsonb(merged_profile))
        c.execute(f"UPDATE entities SET {', '.join(sets)} WHERE id = %s", [*params, entity_id])
        _audit(c, actor=actor, action="entity_edit", target_type="entity", target_id=entity_id,
               reason=reason,
               before={k: before.get(k) for k in ("name_zh", "name_en", "status")},
               after={**{k: v for k, v in fields.items() if k != "profile"},
                      "profile": "changed" if merged_profile is not None else None})
        after = _fetch(c, entity_id)
        same = _same_name(c, kind=after["kind"],
                          names=[after["name_zh"], after["name_en"], *(after["aliases"] or [])],
                          exclude_id=entity_id)
    logger.info("entity updated", extra={"entity_id": entity_id, "actor": actor})
    return {"entity_id": entity_id, "changed": True, "same_name": same, "entity": _json(after)}


def _has_evidence(profile: dict[str, Any]) -> bool:
    if _is_https(profile.get("source_url")):
        return True
    return any(_is_https(role.get("source_url")) for role in profile.get("roles") or []
               if isinstance(role, dict))


def approve(entity_id: str, *, actor: str, reason: str) -> dict[str, Any]:
    """Mark a profile approved — the only way to reach that status, and only with evidence (ENT-01)."""
    from cain.admin.service import _audit, _require_reason

    reason = _require_reason(reason)
    with db.conn() as c:
        before = _fetch(c, entity_id)
        if before["status"] == STATUS_RETIRED:
            _fail("a retired entity cannot be approved; restore it with a new profile", 409)
        if not (before["name_zh"] or before["name_en"]):
            _fail("an approved profile needs a name", 409)
        if not _has_evidence(before["profile"] or {}):
            _fail("approval needs evidence: at least one role (or the profile) with an https "
                  "source_url", 409)
        same = _same_name(c, kind=before["kind"],
                          names=[before["name_zh"], before["name_en"], *(before["aliases"] or [])],
                          exclude_id=entity_id)
        c.execute("UPDATE entities SET status = 'approved', updated_at = now() WHERE id = %s",
                  (entity_id,))
        _audit(c, actor=actor, action="entity_approve", target_type="entity", target_id=entity_id,
               reason=reason, before={"status": before["status"]},
               after={"status": STATUS_APPROVED, "same_name": same})
    logger.info("entity approved", extra={"entity_id": entity_id, "actor": actor})
    return {"entity_id": entity_id, "status": STATUS_APPROVED, "same_name": same,
            "entity": get(entity_id)}


def retire(entity_id: str, *, reason: str, actor: str) -> dict[str, Any]:
    """Retire a profile: it stops resolving (the resolver only matches approved rows)."""
    from cain.admin.service import _audit, _require_reason

    reason = _require_reason(reason)
    with db.conn() as c:
        before = _fetch(c, entity_id)
        c.execute("UPDATE entities SET status = 'retired', updated_at = now() WHERE id = %s",
                  (entity_id,))
        _audit(c, actor=actor, action="entity_retire", target_type="entity", target_id=entity_id,
               reason=reason, before={"status": before["status"]}, after={"status": STATUS_RETIRED})
    logger.info("entity retired", extra={"entity_id": entity_id, "actor": actor})
    return {"entity_id": entity_id, "status": STATUS_RETIRED, "entity": get(entity_id)}


def sync_from_file(path: str, *, actor: str, reason: str | None = None) -> dict[str, Any]:
    """Create/update entities from a YAML file (``entities: [...]``, a bare list, or one mapping)."""
    import pathlib

    import yaml

    def entries() -> list[dict[str, Any]]:
        file_path = pathlib.Path(path)
        if not file_path.is_file():
            _fail(f"file not found: {path}", 400)
        doc = yaml.safe_load(file_path.read_text(encoding="utf-8")) or {}
        if isinstance(doc, list):
            return doc
        if isinstance(doc, dict):
            rows = doc.get("entities", doc.get("items", doc))
            if isinstance(rows, dict):
                return [rows]
            if isinstance(rows, list):
                return rows
        _fail("the file must hold an entity, a list of entities, or {entities: [...]}", 400)
        raise AssertionError

    reason = (reason or "entity registry file sync").strip()
    created: list[str] = []
    updated: list[str] = []
    skipped: list[dict[str, Any]] = []
    for entry in entries():
        if not isinstance(entry, dict):
            _fail("every entity entry must be an object", 400)
        eid = str(entry.get("id") or "").strip()
        try:
            if eid and _exists(eid):
                updated.append(update(eid, entry, actor=actor, reason=reason)["entity_id"])
            else:
                created.append(create(entry, actor=actor, reason=reason)["entity_id"])
        except Exception as exc:  # noqa: BLE001 - one bad row must not abort the file
            skipped.append({"id": eid or entry.get("name_zh") or entry.get("name_en"),
                            "error": f"{type(exc).__name__}: {exc}"})
    return {"created": created, "updated": updated, "skipped": skipped}


def _exists(entity_id: str) -> bool:
    with db.conn() as c:
        return c.execute("SELECT 1 FROM entities WHERE id = %s", (entity_id,)).fetchone() is not None
