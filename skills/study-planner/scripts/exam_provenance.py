#!/usr/bin/env python3
"""Shared exam material provenance and analysis substance checks."""
import json
from pathlib import Path
import re

JSON_METADATA_KEYS = frozenset({
    'materials', 'material_id', 'material_sha256',
    'schema_version', 'version', 'generated_at', 'updated_at',
    'method', 'limitations', 'year_groups',
})
JSON_ID_ONLY_KEYS = frozenset({'id', 'sha256', 'material_id', 'material_sha256'})
PLACEHOLDER_TOKENS = frozenset({'todo', 'placeholder', 'tbd', '待生成', '待补充', '待完善', '待分析', '{}', '[]'})


def _normalize_placeholder_candidate(text):
    cleaned = text.strip()
    cleaned = re.sub(r'^(?:[-*+>]|\d+[.)])\s*', '', cleaned).strip()
    cleaned = cleaned.strip('`*_~"\'[]()（）【】：:。.!！?？;；…')
    return cleaned.lower()


def is_placeholder_text(text):
    if not isinstance(text, str):
        return False
    raw = text.strip().lower()
    if raw in PLACEHOLDER_TOKENS:
        return True
    return _normalize_placeholder_candidate(text) in PLACEHOLDER_TOKENS


def valid_sha256(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def merge_declared(target, material_id, sha256, label='material provenance'):
    """Validate and merge one (material_id, sha256) pair, rejecting conflicting SHAs."""
    if not isinstance(material_id, str) or not material_id.strip():
        raise ValueError(label + ' id must be a nonempty string')
    if not valid_sha256(sha256):
        raise ValueError(label + ' sha256 must be a 64-character lowercase hex digest')
    mid = material_id.strip()
    if mid in target and target[mid] != sha256:
        raise ValueError('Conflicting sha256 digests declared for material ' + mid + ' (' + label + ')')
    target[mid] = sha256
    return target


def merge_declared_map(target, incoming, label='material provenance'):
    for mid, msha in incoming.items():
        merge_declared(target, mid, msha, label)
    return target


def collect_json_materials(data, label='exam JSON'):
    """Validate optional top-level materials and per-paper material_id/material_sha256."""
    if not isinstance(data, dict):
        raise ValueError(label + ' must be a JSON object')
    found = {}
    raw_materials = data.get('materials')
    if raw_materials is not None:
        if not isinstance(raw_materials, list):
            raise ValueError('materials must be a list of {id, sha256} objects (' + label + ')')
        for entry in raw_materials:
            if not isinstance(entry, dict) or set(entry) - {'id', 'sha256'}:
                raise ValueError('Each materials entry requires only id and sha256 (' + label + ')')
            merge_declared(found, entry.get('id'), entry.get('sha256'), 'materials entry in ' + label)

    papers = data.get('papers')
    if isinstance(papers, list):
        for paper in papers:
            if isinstance(paper, dict) and ('material_id' in paper or 'material_sha256' in paper):
                merge_declared(
                    found,
                    paper.get('material_id'),
                    paper.get('material_sha256'),
                    'paper material provenance in ' + label,
                )
    return found


def _json_value_has_substance(value):
    if isinstance(value, str):
        return bool(re.search(r'[A-Za-z0-9\u4e00-\u9fff]', value)) and not is_placeholder_text(value)
    if isinstance(value, list):
        return any(_json_value_has_substance(item) for item in value)
    if isinstance(value, dict):
        return any(
            key not in JSON_ID_ONLY_KEYS and _json_value_has_substance(val)
            for key, val in value.items()
        )
    if isinstance(value, (int, float, bool)):
        return True
    return False


def _paper_has_substance(paper):
    if not isinstance(paper, dict):
        return False
    if 'questions' in paper:
        return isinstance(paper['questions'], list) and _json_value_has_substance(paper['questions'])
    return _json_value_has_substance(paper)


def has_json_substance(doc):
    """Return True when an exam JSON file contains real analysis entries beyond declarations."""
    if not isinstance(doc, dict):
        return False
    for key, value in doc.items():
        if key in JSON_METADATA_KEYS:
            continue
        if key == 'papers':
            if isinstance(value, list) and any(_paper_has_substance(item) for item in value):
                return True
            continue
        if _json_value_has_substance(value):
            return True
    return False


def has_markdown_substance(text):
    """Return True when Markdown contains real non-placeholder analysis beyond comments and headings."""
    stripped = re.sub(r'<!--.*?-->', '', text, flags=re.DOTALL)
    body_lines = []
    for raw_line in stripped.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if re.fullmatch(r'[-*_=\s]{3,}', line):
            continue
        if re.match(r'^#{1,6}(?:\s|$)', line):
            continue
        body_lines.append(line)
    if not body_lines:
        return False
    if is_placeholder_text('\n'.join(body_lines)):
        return False
    return any(
        re.search(r'[A-Za-z0-9\u4e00-\u9fff]', line) and not is_placeholder_text(line)
        for line in body_lines
    )


def extract_markdown_materials(text, label='exam markdown'):
    """Extract and validate <!-- exam-materials: [...] --> JSON comments from Markdown."""
    found = {}
    for raw_payload in re.findall(r'<!--\s*exam-materials:(.*?)-->', text, re.DOTALL):
        payload = raw_payload.strip()
        try:
            items = json.loads(payload)
        except ValueError as exc:
            raise ValueError('Malformed <!-- exam-materials: [...] --> JSON comment in ' + label) from exc
        if not isinstance(items, list):
            raise ValueError('<!-- exam-materials: [...] --> must be a JSON list in ' + label)
        for entry in items:
            if not isinstance(entry, dict) or set(entry) - {'id', 'sha256'}:
                raise ValueError('Invalid {id, sha256} entry in <!-- exam-materials: [...] --> in ' + label)
            merge_declared(found, entry.get('id'), entry.get('sha256'), 'exam-materials comment in ' + label)
    return found


def inspect_exam_file(path):
    """Return (declared_map, has_substance, error) for an exam/*.md or exam/*.json file."""
    path = Path(path)
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeError):
        return {}, False, 'Unreadable exam analysis file: ' + str(path)
    if path.suffix == '.json':
        try:
            doc = json.loads(text)
        except ValueError:
            return {}, False, 'Malformed JSON in exam analysis file: ' + str(path)
        if not isinstance(doc, dict):
            return {}, False, 'Exam analysis JSON must be an object: ' + path.name
        try:
            declared = collect_json_materials(doc, path.name)
        except ValueError as exc:
            return {}, False, str(exc)
        return declared, has_json_substance(doc), None
    try:
        declared = extract_markdown_materials(text, path.name)
    except ValueError as exc:
        return {}, False, str(exc)
    return declared, has_markdown_substance(text), None
