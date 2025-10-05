import json
from dataclasses import dataclass
from typing import Optional, Tuple, List

# Public API: format_logentry(entry, lang="en") -> str
# - Works for any auditlog LogEntry
# - Special-cases CustomFieldValue for nicer value rendering
# - No DB hits; relies only on fields present on the LogEntry

# ----------------------
# Small helpers
# ----------------------

def _denone(x):
    return None if x in (None, "None", "") else x


def _parse_changes(changes_raw) -> dict:
    if isinstance(changes_raw, str):
        try:
            return json.loads(changes_raw)
        except Exception:
            return {}
    return changes_raw or {}


def _actor_display(entry) -> str:
    u = getattr(entry, "actor", None)
    if not u:
        return "System"
    return getattr(u, "get_full_name", lambda: "")() or getattr(u, "username", None) or str(u)


def _model_key(entry) -> str:
    ct = getattr(entry, "content_type", None)
    if not ct:
        return "object"
    return f"{getattr(ct, 'app_label', '')}.{getattr(ct, 'model', '')}".strip('.')


def _field_from_object_repr(object_repr: str) -> Tuple[str, Optional[str]]:
    # Example: "Repeat Option (activity_repeat) (ChoiceField) - monthly repeat"
    if not object_repr:
        return "Custom field", None
    label = object_repr.split(" (")[0]
    key = None
    try:
        # pick the token inside the first parentheses
        key = object_repr.split(" (")[1].split(")")[0]
    except Exception:
        pass
    return label, key


def _extract_old_new_for_cfv(changes: dict) -> Tuple[Optional[str], Optional[str]]:
    # Prioritize known value carriers for your CFV model
    for candidate in (
        "value",
        "choice_option",
        "number_value",
        "boolean_value",
        "datetime_value",
        "reference_object_id",
    ):
        if candidate in changes:
            old, new = changes[candidate]
            return _denone(old), _denone(new)
    # Fallback to None if not found
    return None, None


def _parent_entity_label(changes: dict, entry) -> str:
    # Prefer emitted metadata if present
    model_name = _denone((changes.get("model_name") or [None, None])[1])
    entity_id = _denone((changes.get("entity_id") or [None, None])[1])
    if model_name and entity_id:
        return f"{model_name} {entity_id}"
    # Fallbacks
    if getattr(entry, "object_repr", None):
        return entry.object_repr
    pk = getattr(entry, "object_pk", None)
    return f"{getattr(entry.content_type, 'model', 'object')} {pk}" if pk else getattr(entry.content_type, 'model', 'object')


# ----------------------
# Templates (localizable)
# ----------------------

_TEMPLATES = {
    "en": {
        # Generic
        "created": "{actor} created {entity}{details}",
        "updated": "{actor} updated {entity}{details}",
        "deleted": "{actor} deleted {entity}",
        # CFV
        "cfv.set": "{actor} set “{field}” to “{new}” in {entity}",
        "cfv.changed": "{actor} changed “{field}” from “{old}” to “{new}” in {entity}",
        "cfv.cleared": "{actor} cleared “{field}” (was “{old}”) in {entity}",
    },
    "tr": {
        "created": "{actor}, {entity} oluşturdu{details}",
        "updated": "{actor}, {entity} güncelledi{details}",
        "deleted": "{actor}, {entity} sildi",
        "cfv.set": "{actor}, {entity} içinde “{field}” alanını “{new}” olarak ayarladı",
        "cfv.changed": "{actor}, {entity} içinde “{field}” alanını “{old}” değerinden “{new}” değerine değiştirdi",
        "cfv.cleared": "{actor}, {entity} içinde “{field}” alanını temizledi (önceki: “{old}”)",
    },
    "az": {
        "created": "{actor}, {entity} yaratdı{details}",
        "updated": "{actor}, {entity} yenilədi{details}",
        "deleted": "{actor}, {entity} sildi",
        "cfv.set": "{actor}, {entity} üzərində “{field}” sahəsini “{new}” kimi təyin etdi",
        "cfv.changed": "{actor}, {entity} üzərində “{field}” sahəsini “{old}” dəyərindən “{new}” dəyərinə dəyişdi",
        "cfv.cleared": "{actor}, {entity} üzərində “{field}” sahəsini təmizlədi (əvvəlki: “{old}”)",
    },
    "ru": {
        "created": "{actor} создал {entity}{details}",
        "updated": "{actor} обновил {entity}{details}",
        "deleted": "{actor} удалил {entity}",
        "cfv.set": "{actor} установил поле “{field}” в значение “{new}” для {entity}",
        "cfv.changed": "{actor} изменил поле “{field}” с “{old}” на “{new}” для {entity}",
        "cfv.cleared": "{actor} очистил поле “{field}” (раньше: “{old}”) для {entity}",
    },
}


_IGNORE_FIELDS = {
    "id",
    "pk",
    "actor",
    "actor_id",
    "workspace",
    "workspace_id",
    "created_at",
    "updated_at",
    "object_id",
    "object_pk",
    "model_name",
    "ticket",
    "field_definition",
    "choice_option",
    "reference_content_type",
    "reference_object_id",
    # Often auxiliary in your payloads
    "entity_id",
}


def _select_field_changes(changes: dict) -> List[tuple]:
    pairs: List[tuple] = []
    for k, v in changes.items():
        if k in _IGNORE_FIELDS:
            continue
        if not isinstance(v, (list, tuple)) or len(v) != 2:
            continue
        old, new = _denone(v[0]), _denone(v[1])
        # Skip if both None/empty and not meaningful
        if old is None and new is None:
            continue
        pairs.append((k, old, new))
    return pairs


def _summarize_pairs(pairs: List[tuple], max_fields: int = 3) -> str:
    """Render pairs into compact text: field old→new; field old→new. Limit length."""
    if not pairs:
        return ""
    shown = pairs[:max_fields]
    parts = []
    for name, old, new in shown:
        if old is None:
            parts.append(f"{name}={new}")
        elif new is None:
            parts.append(f"{name} cleared (was {old})")
        else:
            parts.append(f"{name} {old} → {new}")
    extra = len(pairs) - len(shown)
    if extra > 0:
        parts.append(f"+{extra} more")
    return ": " + "; ".join(parts)


# ----------------------
# CFV-specific (uses existing structure; no DB)
# ----------------------

def format_cfv_logentry(entry, lang: str = "en") -> str:
    changes = _parse_changes(getattr(entry, "changes", {}))
    actor = _actor_display(entry)
    field_label, field_key = _field_from_object_repr(getattr(entry, "object_repr", ""))
    old, new = _extract_old_new_for_cfv(changes)
    entity_label = _parent_entity_label(changes, entry)

    code = "cfv.changed"
    if getattr(entry, "action", None) == 0:
        code = "cfv.set" if new is not None and old in (None, "") else "cfv.changed"
    elif getattr(entry, "action", None) == 2:
        code = "cfv.cleared"

    tmpl = _TEMPLATES.get(lang, _TEMPLATES["en"]).get(code, _TEMPLATES["en"]["cfv.changed"])
    return tmpl.format(
        actor=actor,
        field=field_label or (field_key or "Custom field"),
        old="" if old is None else old,
        new="" if new is None else new,
        entity=entity_label,
    )


# ----------------------
# Generic formatter for any model
# ----------------------

def format_generic_logentry(entry, lang: str = "en", max_fields: int = 3) -> str:
    changes = _parse_changes(getattr(entry, "changes", {}))
    actor = _actor_display(entry)
    entity = _parent_entity_label(changes, entry)

    action = getattr(entry, "action", None)
    pairs = _select_field_changes(changes)
    details = _summarize_pairs(pairs, max_fields=max_fields)

    key = "updated"
    if action == 0:
        key = "created"
    elif action == 2:
        key = "deleted"
        details = ""  # no need to list fields for delete

    tmpl = _TEMPLATES.get(lang, _TEMPLATES["en"]).get(key, _TEMPLATES["en"]["updated"])
    return tmpl.format(actor=actor, entity=entity, details=details)


# ----------------------
# Dispatcher
# ----------------------

def format_logentry(entry, lang: str = "en", max_fields: int = 3) -> str:
    model_key = _model_key(entry).lower()
    # Heuristic: treat anything that ends with customfieldvalue as CFV
    if model_key.endswith(".customfieldvalue") or model_key.endswith("customfieldvalue"):
        return format_cfv_logentry(entry, lang=lang)
    return format_generic_logentry(entry, lang=lang, max_fields=max_fields)
