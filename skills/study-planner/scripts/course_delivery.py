#!/usr/bin/env python3
"""Declare a course task, then verify its actual delivery. No routine full-course scan."""
import argparse
from datetime import datetime, timezone
from html import escape, unescape
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import posixpath
import re
import shlex
import sys
from urllib.parse import quote, unquote, urlsplit
import uuid

import course_files as files
import course_records as records
import exam_provenance
import math_text

ACTIVITIES = {'setup', 'intake', 'lesson', 'analysis', 'practice', 'feedback', 'quiz', 'notes', 'review', 'aside'}
REQUIRED = {'lesson': {'lesson', 'notes'}, 'analysis': {'analysis_brief', 'analysis_detail'},
            'practice': {'prompt', 'solution'}, 'feedback': {'feedback'},
            'quiz': {'quiz'}, 'notes': {'notes'}, 'review': {'review'}, 'aside': {'side_note'}}
KINDS = {'lesson', 'notes', 'prompt', 'solution', 'quiz', 'analysis_brief', 'analysis_detail', 'feedback',
         'checkpoint', 'course', 'review', 'side_note', 'material_map'}
SETUP_FILES = ('course.md', 'materials.md', 'course-map.md', 'study-plan.md', 'current.md')
PORTAL = '课程入口.html'


def now():
    return datetime.now(timezone.utc).isoformat()


def visible_home(value):
    return files.ensure_visible_dir(value, 'course-home')


def metadata(root):
    path = root / '.course-delivery'
    files.plain_path(path)
    return path


def private_path(root, run):
    if not isinstance(run, str) or len(run) != 32 or any(c not in '0123456789abcdef' for c in run):
        raise ValueError('Use the exact run id returned by begin')
    return files.plain_path(metadata(root) / 'runs' / (run + '.json'))


def state_bytes(path):
    return path.read_bytes() if path.exists() else None


def save_json(path, value):
    records.atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode())


def capture(path):
    path = files.plain_path(path)
    if not path.is_file():
        raise ValueError('Declared source is not a readable file: ' + str(path))
    before = path.stat()
    digest = files.sha_file(path)
    after = path.stat()
    if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
        raise ValueError('Source changed while recording task scope: ' + str(path))
    return {'path': str(path), 'sha256': digest, 'size': after.st_size}


def collect_sources(paths, root, materials, excluded=()):
    """Enumerate only the supplied setup/intake batch. Never used for ordinary lessons."""
    result = {}
    excluded_paths = [Path(p) for p in excluded]

    def is_excluded(path):
        return files.beneath(path, root) or any(files.beneath(path, ex) for ex in excluded_paths)

    for value in paths:
        source = files.plain_path(value)
        if source.is_file():
            if is_excluded(source):
                raise ValueError('Learning outputs cannot be supplied as raw course material')
            result[str(source)] = capture(source)
        elif source.is_dir():
            include_managed = files.beneath(source, materials)
            for directory, dirs, names in os.walk(source, followlinks=False):
                base = Path(directory)
                dirs[:] = [d for d in dirs if not d.startswith('.')
                           and not is_excluded(base / d)
                           and (include_managed or not files.beneath(base / d, materials))]
                for d in dirs:
                    if (base / d).is_symlink():
                        raise ValueError('Supplied batch contains a directory symlink: ' + str(base / d))
                for name in sorted(names):
                    if name.startswith('.') or name in {'AGENTS.md', 'PROJECT.md', PORTAL}:
                        continue
                    path = base / name
                    if is_excluded(path) or (not include_managed and files.beneath(path, materials)):
                        continue
                    if path.is_symlink():
                        raise ValueError('Supplied batch contains a file symlink: ' + str(path))
                    if path.is_file():
                        result[str(path)] = capture(path)
        else:
            raise ValueError('Supplied material path is missing: ' + str(source))
    return list(result.values())


def resolve_delivery_root(home, root_arg):
    raw = Path(root_arg or home / '学习产出').expanduser()
    if not raw.is_absolute() or '..' in raw.parts:
        raise ValueError('Use an absolute path without ..')
    for parent in raw.parents:
        if parent.is_symlink():
            raise ValueError('Material paths cannot traverse symlinks: ' + str(raw))
    if raw.is_symlink():
        resolved = files.plain_path(raw.resolve())
        if not records.is_existing_course_root(resolved):
            raise ValueError('Material paths cannot traverse symlinks: ' + str(raw))
        records.check_visible_root(resolved)
        return resolved, True, str(raw) if files.beneath(raw, home) else None
    resolved = files.plain_path(raw)
    if resolved != home and files.beneath(resolved, home):
        records.check_visible_root(resolved)
        return resolved, False, None
    if records.is_existing_course_root(resolved):
        records.check_visible_root(resolved)
        default_entry = home / '学习产出'
        entry = str(default_entry) if default_entry.is_symlink() and default_entry.resolve() == resolved else None
        return resolved, True, entry
    raise ValueError('Materials and learner outputs must live under the visible course-home; migrate old records explicitly')


def artifact_spec(root, item):
    if not isinstance(item, dict) or set(item) - {'path', 'kind', 'freshness', 'source_paths', 'question_refs'}:
        raise ValueError('Each expected artifact uses path, kind, freshness and optional source_paths or feedback question_refs')
    path = item.get('path')
    if not isinstance(path, str) or item.get('kind') not in KINDS:
        raise ValueError('Expected artifacts need a relative path and supported kind')
    _, target = records.target_path(root, path)
    if target.suffix not in {'.md', '.html', '.json', '.pdf'}:
        raise ValueError('Unsupported delivery artifact format')
    kind = item['kind']
    prefixes = {'lesson': 'lessons/', 'notes': 'notes/', 'prompt': 'questions/prompts/',
                'solution': 'questions/solutions/', 'quiz': 'quizzes/', 'analysis_detail': 'exam/',
                'feedback': 'practice/', 'review': 'reviews/', 'side_note': 'side-notes/'}
    if kind in prefixes and not path.startswith(prefixes[kind]):
        raise ValueError('Artifact kind does not match its owned output directory: ' + path)
    if kind == 'analysis_brief' and path != 'exam/brief.md':
        raise ValueError('Visible analysis brief must be exam/brief.md')
    if kind == 'checkpoint' and path != 'current.md':
        raise ValueError('Checkpoint must be the existing current.md')
    if kind == 'notes' and target.suffix not in {'.html', '.pdf'}:
        raise ValueError('Deliver a readable note, not its internal draft JSON')
    if kind == 'quiz' and target.suffix != '.html':
        raise ValueError('Deliver a readable quiz HTML, not its internal draft JSON')
    if kind == 'feedback' and target.suffix != '.md':
        raise ValueError('Deliver a readable feedback Markdown record under practice/')
    if kind == 'review' and target.suffix != '.html':
        raise ValueError('Deliver a readable review HTML under reviews/, not its internal draft JSON')
    if kind in {'lesson', 'prompt', 'solution', 'side_note'} and target.suffix != '.md':
        raise ValueError('Deliver a readable Markdown record for ' + kind + ': ' + path)
    mode = item.get('freshness', 'changed')
    if mode not in {'new', 'changed', 'reuse', 'present', 'unchanged'}:
        raise ValueError('freshness must be new, changed, reuse, present or unchanged')
    before_digest = records.digest(state_bytes(target))
    if mode == 'unchanged':
        if kind != 'checkpoint':
            raise ValueError('freshness=unchanged is only supported for checkpoint (current.md)')
        if before_digest == 'absent':
            raise ValueError('Cannot keep current.md unchanged because it does not exist yet')
    dependencies = item.get('source_paths', [])
    if not isinstance(dependencies, list):
        raise ValueError('source_paths must be an absolute-path list')
    bound_refs = item.get('question_refs')
    if bound_refs is not None:
        if kind != 'feedback':
            raise ValueError('expected[].question_refs is only supported for feedback artifacts')
        if (not isinstance(bound_refs, list) or not bound_refs
                or any(not isinstance(x, str) or not x.strip() for x in bound_refs)):
            raise ValueError('feedback expected[].question_refs must be a nonempty list of question_ref ids or paths')
        bound_refs = [x.strip() for x in bound_refs]
    spec = {'path': str(target.relative_to(root)), 'kind': item['kind'], 'freshness': mode,
            'before': before_digest, 'sources': [capture(p) for p in dependencies]}
    if bound_refs is not None:
        spec['question_refs'] = bound_refs
    return spec


class _BodyQuizVersionExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.quiz_version = None

    def handle_starttag(self, tag, attrs):
        if tag.lower() == 'body' and self.quiz_version is None:
            for key, value in attrs:
                if key.lower() == 'data-quiz-version' and value:
                    cleaned = value.strip().lower()
                    if re.fullmatch(r'[0-9a-f]{12}', cleaned):
                        self.quiz_version = cleaned


def _extract_html_quiz_version(path):
    if path.suffix.lower() not in {'.html', '.htm'}:
        return None
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeError):
        return None
    parser = _BodyQuizVersionExtractor()
    parser.feed(text)
    return parser.quiz_version


def _feedback_lines(text):
    """Ignore examples in fenced code and quoted history."""
    fence = None
    for line in text.splitlines():
        stripped = line.strip()
        marker = re.match(r'^(`{3,}|~{3,})', stripped)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and stripped.strip(token[0]) == '':
                fence = None
            continue
        if fence is None and not line.lstrip().startswith('>'):
            yield line


_FEEDBACK_VERSION = re.compile(
    r'(?<![A-Za-z0-9_])quiz_version\s*=\s*([^`\s,;|)）\]】*，。；：、！？「」『』]+)', re.IGNORECASE,
)


def _extract_feedback_quiz_versions(text):
    """Return complete versions and fragments from explicit, unquoted version tokens."""
    versions, fragments = [], []
    for line in _feedback_lines(text):
        for match in _FEEDBACK_VERSION.finditer(line):
            token = match[1].rstrip('.,;:。，；：*_~').lower()
            dest = versions if _valid_quiz_version(token) else fragments
            if token and token not in dest:
                dest.append(token)
    return versions, fragments


def _extract_feedback_question_ids(text):
    """Extract question IDs from standard interactive-quiz feedback summary rows."""
    found = []
    for match in re.finditer(r'^\s*[-*]\s*\d+\.\s*\[([^\]]+)\]\s*\([^\n|]*\)\s*\|', text, re.MULTILINE):
        qid = match.group(1).strip()
        if qid and qid not in found:
            found.append(qid)
    return found


def _feedback_mentions_any_id(text, candidates):
    for cand in candidates:
        if not cand:
            continue
        if re.search(r'(?<![A-Za-z0-9_-])' + re.escape(cand) + r'(?![A-Za-z0-9_-])', text):
            return True
    return False


def _valid_quiz_version(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[0-9a-f]{12}', value.strip().lower()))


class _HtmlQuestionIdsExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.qids = set()
        self.paper_codes = {}

    def handle_starttag(self, tag, attrs):
        attr_map = {k.lower(): (v or '').strip() for k, v in attrs}
        qid = attr_map.get('data-qid', '')
        paper_code = attr_map.get('data-paper-code', '')
        if qid:
            self.qids.add(qid)
            if paper_code:
                self.paper_codes[paper_code] = qid


def _extract_html_quiz_questions(path):
    if path.suffix.lower() not in {'.html', '.htm'}:
        return set(), {}
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeError):
        return set(), {}
    parser = _HtmlQuestionIdsExtractor()
    parser.feed(text)
    return parser.qids, parser.paper_codes


def _extract_html_qids(path):
    qids, _ = _extract_html_quiz_questions(path)
    return qids


def _id_matches_question_target(qid, target, rel):
    stem = target.stem
    if qid == stem:
        return True
    if re.match(r'^' + re.escape(stem) + r'(?:[-_.:/(]|$)', qid):
        return True
    if rel.startswith('quizzes/') and target.suffix.lower() in {'.html', '.htm'}:
        qids, paper_codes = _extract_html_quiz_questions(target)
        return qid in qids or qid in paper_codes
    return False


def _parse_question_refs(root, raw_refs):
    if not isinstance(raw_refs, list):
        raise ValueError('question_refs must be a list of existing question/quiz references')
    refs = []
    seen = set()
    allowed_keys = {'id', 'path', 'sha256', 'quiz_version', 'legacy_quiz_version',
                    'unverified_quiz_version', 'alias_reason', 'feedback_path'}
    for item in raw_refs:
        if not isinstance(item, dict) or set(item) - allowed_keys:
            raise ValueError('Each question_ref uses path and optional id, sha256, quiz_version, legacy_quiz_version, unverified_quiz_version, alias_reason or feedback_path')
        version_modes = [k for k in ('quiz_version', 'legacy_quiz_version') if k in item]
        if item.get('unverified_quiz_version'):
            version_modes.append('unverified_quiz_version')
        if len(version_modes) > 1:
            raise ValueError('question_ref cannot combine ' + ', '.join(version_modes))
        rel_input = item.get('path')
        if not isinstance(rel_input, str) or not rel_input.strip():
            raise ValueError('Each question_ref requires a course-relative path')
        _, target = records.target_path(root, rel_input)
        rel = str(target.relative_to(root))
        if not (rel.startswith('questions/') or rel.startswith('quizzes/')):
            raise ValueError('question_refs must point under questions/ or quizzes/: ' + rel)
        if rel in seen:
            raise ValueError('Duplicate question_ref path: ' + rel)
        seen.add(rel)
        if not target.is_file():
            raise ValueError('Referenced question file is missing: ' + rel)
        actual_sha = files.sha_file(target)
        expected_sha = item.get('sha256')
        if expected_sha is not None:
            if not isinstance(expected_sha, str) or len(expected_sha) != 64 or any(c not in '0123456789abcdef' for c in expected_sha):
                raise ValueError('question_ref sha256 must be a 64-character lowercase SHA256 digest')
            if expected_sha != actual_sha:
                raise ValueError('Referenced question version changed; re-read before grading: ' + rel)
        actual_quiz_version = _extract_html_quiz_version(target) if rel.startswith('quizzes/') else None
        expected_quiz_version = item.get('quiz_version')
        if expected_quiz_version is not None:
            if not rel.startswith('quizzes/'):
                raise ValueError('quiz_version is only supported for quizzes/ references: ' + rel)
            if not _valid_quiz_version(expected_quiz_version):
                raise ValueError('question_ref quiz_version must be a 12-character hex version')
            expected_quiz_version = expected_quiz_version.strip().lower()
            if actual_quiz_version != expected_quiz_version:
                raise ValueError('Referenced quiz content version changed; re-read before grading: ' + rel)
        legacy_quiz_version = item.get('legacy_quiz_version')
        if legacy_quiz_version is not None:
            if not rel.startswith('quizzes/'):
                raise ValueError('legacy_quiz_version is only supported for quizzes/ references: ' + rel)
            if not _valid_quiz_version(legacy_quiz_version):
                raise ValueError('question_ref legacy_quiz_version must be a 12-character hex version')
            legacy_quiz_version = legacy_quiz_version.strip().lower()
            if actual_quiz_version and legacy_quiz_version == actual_quiz_version:
                raise ValueError('legacy_quiz_version matches current quiz version; use normal quiz_version instead: ' + rel)
        unverified_quiz_version = item.get('unverified_quiz_version', False)
        if type(unverified_quiz_version) is not bool:
            raise ValueError('question_ref unverified_quiz_version must be a boolean')
        if unverified_quiz_version and not rel.startswith('quizzes/'):
            raise ValueError('unverified_quiz_version is only supported for quizzes/ references: ' + rel)
        alias_reason = item.get('alias_reason')
        if alias_reason is not None:
            if not isinstance(alias_reason, str) or not alias_reason.strip():
                raise ValueError('question_ref alias_reason must be nonempty text')
            alias_reason = alias_reason.strip()
        qid = item.get('id')
        if qid is not None:
            if not isinstance(qid, str) or not qid.strip():
                raise ValueError('question_ref id must be nonempty text')
            qid = qid.strip()
            if (not _id_matches_question_target(qid, target, rel)
                    and not alias_reason and not legacy_quiz_version):
                raise ValueError(
                    'question_ref id ' + qid + ' does not match referenced file stem ' + target.stem
                    + ' (' + rel + '); verify the target path or supply explicit alias_reason for verified historical/multi-question files'
                )
        else:
            qid = target.stem
        feedback_path = item.get('feedback_path')
        if feedback_path is not None:
            if not isinstance(feedback_path, str) or not feedback_path.strip():
                raise ValueError('question_ref feedback_path must be a course-relative path under practice/')
            _, fb_target = records.target_path(root, feedback_path.strip())
            fb_rel = str(fb_target.relative_to(root))
            if not fb_rel.startswith('practice/') or fb_target.suffix != '.md':
                raise ValueError('question_ref feedback_path must point to a practice/*.md feedback record: ' + fb_rel)
            feedback_path = fb_rel
        ref = {'id': qid, 'path': rel, 'sha256': actual_sha}
        if rel.startswith('quizzes/') and target.suffix.lower() in {'.html', '.htm'}:
            html_qids, paper_codes = _extract_html_quiz_questions(target)
            if html_qids:
                ref['html_qids'] = sorted(html_qids)
            if paper_codes:
                ref['paper_code_map'] = paper_codes
        if actual_quiz_version:
            ref['quiz_version'] = actual_quiz_version
        if legacy_quiz_version:
            ref['legacy_quiz_version'] = legacy_quiz_version
        if unverified_quiz_version:
            ref['unverified_quiz_version'] = True
        if alias_reason:
            ref['alias_reason'] = alias_reason
        if feedback_path:
            ref['feedback_path'] = feedback_path
        refs.append(ref)
    return refs


def _feedback_stem_matches_ref(fb_path, ref):
    fb_stem = Path(fb_path).stem
    candidates = {ref['id'], Path(ref['path']).stem}
    if fb_stem in candidates:
        return True
    return any(re.match(r'^' + re.escape(c) + r'(?:[-_.:/(]|$)', fb_stem) for c in candidates)


def _bind_feedback_question_refs(expected_specs, question_refs):
    """Bind each feedback artifact in expected_specs to its exact question_ref indices."""
    fb_specs = [e for e in expected_specs if e.get('kind') == 'feedback']
    if not fb_specs or not question_refs:
        for ref in question_refs:
            if ref.get('feedback_path'):
                raise ValueError('question_ref feedback_path requires a matching feedback artifact in expected: ' + ref['feedback_path'])
        return {}
    fb_paths = [e['path'] for e in fb_specs]
    fb_set = set(fb_paths)
    bindings = {p: [] for p in fb_paths}
    ref_bound_to = {idx: set() for idx in range(len(question_refs))}

    # 1) Explicit feedback_path on question_refs.
    for idx, ref in enumerate(question_refs):
        fb_p = ref.get('feedback_path')
        if fb_p:
            if fb_p not in fb_set:
                raise ValueError('question_ref feedback_path is not declared in expected feedback artifacts: ' + fb_p)
            bindings[fb_p].append(idx)
            ref_bound_to[idx].add(fb_p)

    # 2) Explicit question_refs list on expected feedback items.
    for spec in fb_specs:
        tokens = spec.get('question_refs')
        if not tokens:
            continue
        fb_p = spec['path']
        for tok in tokens:
            by_path = [i for i, r in enumerate(question_refs) if r['path'] == tok]
            if len(by_path) == 1:
                matches = by_path
            else:
                matches = [i for i, r in enumerate(question_refs) if r['id'] == tok]
            if not matches:
                raise ValueError('Feedback ' + fb_p + ' references unknown question_ref: ' + tok)
            if len(matches) > 1:
                raise ValueError('Feedback ' + fb_p + ' question_ref id is ambiguous (' + tok + '); use the question_ref path instead')
            idx = matches[0]
            ref_explicit_fb = question_refs[idx].get('feedback_path')
            if ref_explicit_fb and ref_explicit_fb != fb_p:
                raise ValueError('Conflicting feedback binding for ' + question_refs[idx]['path'] + ': ' + ref_explicit_fb + ' vs ' + fb_p)
            if idx not in bindings[fb_p]:
                bindings[fb_p].append(idx)
                ref_bound_to[idx].add(fb_p)

    # 3) Unbound refs: single feedback binds all; multiple feedback files require unambiguous match or explicit binding.
    for idx, ref in enumerate(question_refs):
        if ref_bound_to[idx]:
            continue
        if len(fb_paths) == 1:
            fb_p = fb_paths[0]
            bindings[fb_p].append(idx)
            ref_bound_to[idx].add(fb_p)
            continue
        eligible = [spec['path'] for spec in fb_specs if not spec.get('question_refs')]
        matched = [fb_p for fb_p in eligible if _feedback_stem_matches_ref(fb_p, ref)]
        if len(matched) == 1:
            fb_p = matched[0]
            bindings[fb_p].append(idx)
            ref_bound_to[idx].add(fb_p)
        else:
            raise ValueError(
                'Ambiguous feedback binding across multiple feedback files for ' + ref['id'] + ' (' + ref['path']
                + '); explicitly bind each feedback via expected[].question_refs or question_refs[].feedback_path'
            )

    if len(fb_paths) > 1:
        unbound_fb = [p for p in fb_paths if not bindings[p]]
        if unbound_fb:
            raise ValueError(
                'Feedback artifact(s) not bound to any question_ref: ' + ', '.join(unbound_fb)
                + '; declare expected[].question_refs or question_refs[].feedback_path'
            )
    for fb_p, bound_indices in bindings.items():
        quiz_paths = {question_refs[i]['path'] for i in bound_indices if question_refs[i]['path'].startswith('quizzes/')}
        if len(quiz_paths) > 1:
            raise ValueError('Bind a separate feedback artifact to each quiz: ' + fb_p)
    return bindings


def _iter_exam_files(root, include_brief=True):
    exam_dir = root / 'exam'
    if exam_dir.is_symlink():
        raise ValueError('Output folders cannot be symlinks: exam')
    if not exam_dir.is_dir():
        return []
    found = []
    for p in sorted(exam_dir.rglob('*')):
        rel_parts = p.relative_to(root).parts
        if any(part.startswith('.') for part in rel_parts):
            continue
        if p.is_symlink():
            raise ValueError('Exam analysis paths cannot traverse symlinks: ' + str(p.relative_to(root)))
        if p.is_file() and p.suffix in {'.md', '.json'} and (include_brief or p.name != 'brief.md'):
            _, canonical = records.target_path(root, str(p.relative_to(root)))
            found.append(canonical)
    return found


def _snapshot_exam_files(root):
    snapshot = {}
    for p in _iter_exam_files(root, include_brief=True):
        snapshot[str(p.relative_to(root))] = records.digest(p.read_bytes())
    return snapshot


def _covers_material_versions(prior_entry, current_digest, required_materials):
    if not prior_entry or prior_entry.get('sha256') != current_digest or not required_materials:
        return False
    recorded = prior_entry.get('material_versions', [])
    covered = {(m.get('id'), m.get('sha256')) for m in recorded if isinstance(m, dict)}
    return all((m['id'], m['sha256']) in covered for m in required_materials)


def _matched_materials(declared_map, required_materials):
    return [m for m in required_materials if declared_map.get(m['id']) == m['sha256']]


def _format_material_labels(materials):
    return ', '.join(m['id'] + '@' + m['sha256'][:8] for m in materials)


def _material_version_entries(materials):
    return [{'id': m['id'], 'path': m['path'], 'sha256': m['sha256']} for m in materials]


class _LocalLinkExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in {'script', 'style', 'code', 'pre'}:
            self.skip_depth += 1
            return
        if self.skip_depth == 0 and t == 'a':
            for key, value in attrs:
                if key.lower() == 'href' and value is not None:
                    self.hrefs.append(value)

    def handle_endtag(self, tag):
        if tag.lower() in {'script', 'style', 'code', 'pre'} and self.skip_depth > 0:
            self.skip_depth -= 1


class _HtmlIdCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in {'script', 'style', 'code', 'pre'}:
            self.skip_depth += 1
            return
        if self.skip_depth == 0:
            for key, value in attrs:
                k = key.lower()
                if k == 'id' and value:
                    self.ids.add(value)
                elif t == 'a' and k == 'name' and value:
                    self.ids.add(value)

    def handle_endtag(self, tag):
        if tag.lower() in {'script', 'style', 'code', 'pre'} and self.skip_depth > 0:
            self.skip_depth -= 1


def _check_artifact_local_links(root, relative_path, html_text):
    extractor = _LocalLinkExtractor()
    extractor.feed(html_text)
    self_collector = _HtmlIdCollector()
    self_collector.feed(html_text)
    artifact_dir = (root / relative_path).parent
    id_cache = {str(root / relative_path): self_collector.ids}
    for raw_href in extractor.hrefs:
        href = raw_href.strip()
        if not href:
            continue
        if href.startswith('#'):
            frag = unquote(href[1:])
            if not frag or frag.lower() == 'top':
                continue
            if frag not in self_collector.ids:
                return ('Broken local anchor in ' + relative_path + ': ' + raw_href
                        + ' (anchor #' + frag + ' not found in ' + relative_path
                        + '; use an existing id on this page)')
            continue
        parsed = urlsplit(href)
        if parsed.scheme:
            if parsed.scheme.lower() in {'http', 'https', 'mailto', 'data'}:
                continue
            return 'Unsupported link scheme in ' + relative_path + ': ' + raw_href
        if parsed.netloc:
            return 'Unsupported network-path link in ' + relative_path + ': ' + raw_href
        rel_part = unquote(parsed.path)
        if not rel_part:
            continue
        if rel_part.startswith('/'):
            return 'Local links in ' + relative_path + ' must stay relative to the course directory: ' + raw_href
        logical_target = Path(posixpath.normpath(posixpath.join(str(artifact_dir), rel_part)))
        if not files.beneath(logical_target, root):
            return 'Local link escapes course directory in ' + relative_path + ': ' + raw_href
        for ancestor in (logical_target, *logical_target.parents):
            if ancestor == root:
                break
            if ancestor.is_symlink():
                return 'Local link cannot traverse symlinks in ' + relative_path + ': ' + raw_href
        if not logical_target.is_file() or not files.beneath(logical_target.resolve(), root.resolve()):
            missing = str(logical_target.relative_to(root)) if files.beneath(logical_target, root) else str(logical_target)
            return 'Broken local link in ' + relative_path + ': ' + raw_href + ' (target not generated: ' + missing + ')'
        if parsed.fragment and logical_target.suffix.lower() in {'.html', '.htm'}:
            key = str(logical_target)
            if key not in id_cache:
                collector = _HtmlIdCollector()
                try:
                    collector.feed(logical_target.read_text(encoding='utf-8'))
                except (OSError, UnicodeError):
                    return 'Unreadable link target HTML in ' + relative_path + ': ' + raw_href
                id_cache[key] = collector.ids
            frag = unquote(parsed.fragment)
            if frag not in id_cache[key]:
                target_rel = str(logical_target.relative_to(root)) if files.beneath(logical_target, root) else str(logical_target)
                return ('Broken local anchor in ' + relative_path + ': ' + raw_href
                        + ' (anchor #' + frag + ' not found in ' + target_rel
                        + '; use an existing id or link to the chapter page without #fragment)')
    return None


def _run_receipt_rel(run):
    if isinstance(run, str) and len(run) == 32 and all(c in '0123456789abcdef' for c in run):
        return '.course-delivery/receipts/' + run + '.json'
    return None


def _read_run_receipt(root, run):
    rel = _run_receipt_rel(run)
    if not rel:
        return {}
    try:
        raw = records.read_record(root, rel)['content']
    except (OSError, ValueError):
        return {}
    return _parse_receipt_dict(raw)


def _highest_recorded_seq_locked(root):
    """Recover the highest run sequence across seq.json, delivery.json, artifacts.json, and runs/*.json."""
    highest = 0
    seq_path = metadata(root) / 'seq.json'
    try:
        seq_data = json.loads(seq_path.read_text(encoding='utf-8')) if seq_path.exists() else {}
        if isinstance(seq_data, dict):
            highest = max(highest, int(seq_data.get('seq') or 0))
    except (OSError, ValueError, TypeError):
        pass
    delivery_json = root / 'delivery.json'
    try:
        if not delivery_json.is_symlink() and delivery_json.is_file():
            receipt = json.loads(delivery_json.read_text(encoding='utf-8'))
            if isinstance(receipt, dict):
                highest = max(highest, int(receipt.get('run_seq') or 0))
    except (OSError, ValueError, TypeError):
        pass
    artifacts_path = metadata(root) / 'artifacts.json'
    try:
        if artifacts_path.is_file():
            art = json.loads(artifacts_path.read_text(encoding='utf-8'))
            if isinstance(art, dict):
                for entry in art.values():
                    if isinstance(entry, dict):
                        highest = max(highest, int(entry.get('run_seq') or 0))
    except (OSError, ValueError, TypeError):
        pass
    runs_dir = metadata(root) / 'runs'
    if runs_dir.is_dir():
        for run_file in runs_dir.glob('*.json'):
            try:
                if run_file.is_symlink() or not run_file.is_file():
                    continue
                data = json.loads(run_file.read_text(encoding='utf-8'))
                if isinstance(data, dict):
                    highest = max(highest, int(data.get('seq') or 0))
            except (OSError, ValueError, TypeError):
                continue
    receipts_dir = metadata(root) / 'receipts'
    if receipts_dir.is_dir():
        for rec_file in receipts_dir.glob('*.json'):
            try:
                if rec_file.is_symlink() or not rec_file.is_file():
                    continue
                data = json.loads(rec_file.read_text(encoding='utf-8'))
                if isinstance(data, dict):
                    highest = max(highest, int(data.get('run_seq') or 0))
            except (OSError, ValueError, TypeError):
                continue
    return highest


def begin_course(course_home, root=None, activity='setup', request=None, course_id=None,
                 materials_root=None, source_roots=()):
    if activity not in ACTIVITIES:
        raise ValueError('Unsupported course activity')
    request = {} if request is None else request
    if not isinstance(request, dict) or set(request) - {'sources', 'expected', 'material_ids', 'question_refs', 'source_policy', 'keep_checkpoint', 'allow_deferred_notes'}:
        raise ValueError('Request uses sources, expected, material_ids, question_refs, keep_checkpoint, allow_deferred_notes and optional explicit source_policy')
    allow_deferred_notes = request.get('allow_deferred_notes', False)
    if type(allow_deferred_notes) is not bool:
        raise ValueError('allow_deferred_notes must be a boolean')
    if allow_deferred_notes and activity != 'lesson':
        raise ValueError('allow_deferred_notes is only supported for lesson micro-sessions')
    source_policy = request.get('source_policy', 'move')
    if source_policy not in {'move', 'copy'}:
        raise ValueError('source_policy must be move or explicit copy')
    home = visible_home(course_home)
    root, legacy_root, root_entry = resolve_delivery_root(home, root)
    has_manifest = (root / 'materials.json').is_file()
    legacy_no_manifest = (not has_manifest) and records.is_existing_course_root(root) and activity not in {'setup', 'intake'}
    existing_registry = None
    if legacy_no_manifest:
        materials = files.plain_path(materials_root) if materials_root is not None else None
        if materials is not None and (files.beneath(root, materials) or files.beneath(materials, root)):
            raise ValueError('Keep material files and learning outputs in separate directories')
    elif materials_root is not None:
        materials = files.plain_path(materials_root)
        registered = None
        if has_manifest:
            existing_registry, _ = files.registry(root)
            registered = existing_registry['materials_root']
        if not legacy_root and str(materials) != registered and (materials == home or not files.beneath(materials, home)):
            raise ValueError('Materials and learner outputs must live under the visible course-home; migrate old records explicitly')
    elif has_manifest:
        existing_registry, _ = files.registry(root)
        materials = files.plain_path(existing_registry['materials_root'])
    else:
        materials = files.plain_path(home / '资料')
    if materials is not None and (files.beneath(root, materials) or files.beneath(materials, root)):
        raise ValueError('Keep material files and learning outputs in separate directories')
    readonly_materials = (
        files.is_readonly_materials(existing_registry, course_home=home, record_root=root)
        if existing_registry is not None else False
    )
    materials_access = ('read_only' if readonly_materials else 'writable') if existing_registry is not None else None
    sources = request.get('sources', [])
    expected = request.get('expected', [])
    ids = request.get('material_ids', [])
    raw_qrefs = request.get('question_refs', [])
    if (not isinstance(sources, list) or not isinstance(expected, list) or not isinstance(ids, list)
            or not isinstance(raw_qrefs, list) or any(not isinstance(x, str) for x in ids)):
        raise ValueError('sources, expected, material_ids and question_refs must be lists')
    if activity == 'feedback' and not raw_qrefs:
        raise ValueError('Feedback grading requires question_refs pointing to existing questions/ or quizzes/ files')
    if activity in {'setup', 'intake'} and readonly_materials:
        raise ValueError(
            'Materials directory is read-only (' + str(materials)
            + '); ' + activity + '/archiving into an external read-only source is blocked. '
            + 'Run ' + activity + ' in the owning course, use lesson/notes/practice/feedback/quiz/analysis for read-only reference work, '
            + 'or explicitly migrate access via course_files.py set-access --access writable if authorized.'
        )
    if activity == 'setup' and not sources:
        sources = list(source_roots) or [str(home)]
    if activity == 'intake' and not sources:
        sources = [str(materials / 'inbox')]
    if sources and activity not in {'setup', 'intake'}:
        raise ValueError('Receive a new raw batch through setup/intake before teaching; ordinary runs do not scan raw folders')
    excluded = (Path(root_entry),) if root_entry else ()
    batch = collect_sources(sources, root, materials or (home / '资料'), excluded=excluded) if sources else []
    if activity == 'setup' and not batch and not has_manifest:
        raise ValueError('Initial setup needs the supplied course material batch')
    expected_specs = [artifact_spec(root, x) for x in expected]
    if len({e['path'] for e in expected_specs}) != len(expected_specs):
        raise ValueError('Duplicate expected artifact')
    kinds = {e['kind'] for e in expected_specs}
    required_kinds = ({'lesson'} if (activity == 'lesson' and allow_deferred_notes) else REQUIRED.get(activity, set()))
    missing = required_kinds - kinds
    if missing:
        raise ValueError('Declare this activity\'s real deliverables before work: ' + ', '.join(sorted(missing)))
    if any(e['freshness'] == 'present' and (activity != 'setup' or e['path'] not in SETUP_FILES) for e in expected_specs):
        raise ValueError('Use changed/new or a previously verified reuse; file existence is not fresh delivery')
    keep_checkpoint = request.get('keep_checkpoint', False)
    if type(keep_checkpoint) is not bool:
        raise ValueError('keep_checkpoint must be a boolean')
    if activity == 'setup':
        for p in SETUP_FILES:
            if p not in {e['path'] for e in expected_specs}:
                expected_specs.append(artifact_spec(root, {'path': p, 'kind': 'course', 'freshness': 'present'}))
    if activity == 'feedback' and any(
        e['path'] == 'current.md' and (e['kind'] != 'checkpoint' or e['freshness'] != 'unchanged')
        for e in expected_specs
    ):
        raise ValueError('Feedback must keep current.md unchanged until finish --checkpoint-draft publishes verified evidence')
    if activity in {'lesson', 'practice', 'feedback'} and 'current.md' not in {e['path'] for e in expected_specs}:
        cp_freshness = 'unchanged' if keep_checkpoint or activity == 'feedback' else 'changed'
        expected_specs.append(artifact_spec(root, {'path': 'current.md', 'kind': 'checkpoint', 'freshness': cp_freshness}))
    if not has_manifest and not legacy_no_manifest:
        if activity != 'setup':
            raise ValueError('First use needs setup to actually organize supplied materials')
        declared = list(dict.fromkeys([
            *map(str, source_roots),
            *[str(Path(p).expanduser().parent if Path(p).expanduser().is_file() else Path(p).expanduser()) for p in sources],
        ]))
        files.init_course(root, materials, course_id or home.name, declared, course_home=home if not legacy_root else None)
    with records.course_lock(root):
        records.check_pending(root)
        question_refs = _parse_question_refs(root, raw_qrefs) if raw_qrefs else []
        feedback_bindings = _bind_feedback_question_refs(expected_specs, question_refs)
        exam_before = _snapshot_exam_files(root) if activity in {'setup', 'intake'} else {}
        if legacy_no_manifest:
            if ids:
                raise ValueError('Legacy course without materials.json cannot reference material_ids; pass read-only source_paths in expected')
            registry_sha = 'absent'
            resolved_course_id = course_id or home.name
            dependencies = []
            material_dependencies = []
            index_keys = ('index.md', 'index.html')
            inbox = None
            has_manifest_flag = False
        else:
            registry, registry_sha = files.registry(root)
            if registry['materials_root'] != str(materials):
                raise ValueError('Existing material root differs; preserve and explicitly migrate it')
            available = {e['id']: e for e in registry['entries']}
            if any(x not in available for x in ids):
                raise ValueError('Unknown current-task material id')
            dependencies = []
            material_dependencies = []
            for material_id in ids:
                # Only relevant dependencies are hashed, never the entire course.
                entry = available[material_id]
                current = capture(entry['path'])
                if current['sha256'] != entry['sha256']:
                    raise ValueError('Relevant material changed; receive it before this task: ' + material_id)
                dependencies.append(current)
                material_dependencies.append({'id': material_id, 'path': current['path'],
                                              'sha256': current['sha256'], 'category': entry['category']})
            resolved_course_id = registry['course_id']
            readonly_materials = files.is_readonly_materials(registry, course_home=home, record_root=root)
            materials_access = 'read_only' if readonly_materials else 'writable'
            index_keys = files.INDEX_PATHS
            inbox = None if readonly_materials else str(materials / 'inbox')
            has_manifest_flag = True
        seq_path = metadata(root) / 'seq.json'
        prev_seq = _highest_recorded_seq_locked(root)
        run_seq = prev_seq + 1
        save_json(seq_path, {'seq': run_seq})
        run = uuid.uuid4().hex
        plan = {'version': 1, 'run': run, 'seq': run_seq, 'activity': activity, 'started_at': now(), 'course_home': str(home),
                'root': str(root), 'legacy_root': legacy_root, 'root_entry': root_entry,
                'has_manifest': has_manifest_flag,
                'keep_checkpoint': keep_checkpoint, 'allow_deferred_notes': allow_deferred_notes,
                'materials_root': str(materials) if materials is not None else None,
                'materials_access': materials_access,
                'readonly_materials': readonly_materials,
                'course_id': resolved_course_id,
                'sources': batch, 'source_policy': source_policy, 'material_ids': ids,
                'question_refs': question_refs, 'feedback_bindings': feedback_bindings, 'exam_before': exam_before,
                'expected': expected_specs, 'registry_before': registry_sha,
                'index_before': {p: records.digest(state_bytes(root / p)) for p in index_keys},
                'portal_before': records.digest(state_bytes(home / PORTAL)), 'status': 'pending',
                'dependencies': dependencies, 'material_dependencies': material_dependencies}
        save_json(private_path(root, run), plan)
    is_batch_activity = activity in {'setup', 'intake'} or bool(batch)
    return {'run': run, 'root': str(root), 'materials_root': plan['materials_root'], 'inbox': inbox,
            'materials_access': 'read_only' if readonly_materials else 'writable',
            'external_materials': readonly_materials,
            'course_home': str(home), 'supplied_files': len(batch), 'sources': batch,
            'expected': [e['path'] for e in expected_specs],
            'question_refs': question_refs,
            'legacy_no_manifest': legacy_no_manifest,
            'setup_handoffs': (
                'If this received batch includes exercises/exams/solutions, update exam/brief.md and internal analysis evidence for this batch before finishing; a formal exam date is not required.'
                if is_batch_activity else None
            ),
            'next': ('Move and classify this supplied batch first; verify --materials-only returns applicable module handoffs; then do that scoped work and finish.'
                     if is_batch_activity else
                     'Save the declared lesson/notes/checkpoint deliverables against existing read-only sources, then run finish.'
                     if legacy_no_manifest else
                     'Save feedback with its question IDs in practice/. Keep current.md unchanged and pass any checkpoint draft to finish.'
                     if activity == 'feedback' else
                     'Save the declared ' + activity + ' deliverables, then run finish.')}


def source_entry(source, entries):
    for entry in entries:
        refs = [{'path': entry['path'], 'sha256': entry['sha256']}, *entry.get('received_sources', []),
                *entry.get('moved_sources', [])]
        if any(isinstance(r, dict) and r.get('path') == source['path'] and r.get('sha256') == source['sha256'] for r in refs):
            return entry
    return None


def _pending_lessons(root, artifacts):
    """Only matching lesson and chapter snapshots can discharge a deferred lesson."""
    def current(item):
        try:
            _, path = records.target_path(root, item['path'])
            return path.is_file() and not path.is_symlink() and files.sha_file(path) == item['sha256']
        except (OSError, ValueError):
            return False

    pending = {item['path']: item for item in artifacts.values() if item.get('deferred_notes')}
    if not pending:
        return []
    for chapter in artifacts.values():
        if chapter.get('kind') != 'notes':
            continue
        matches = [src['path'] for src in chapter.get('lesson_sources', [])
                   if src['path'] in pending and pending[src['path']]['sha256'] == src['sha256']]
        if matches and current(chapter):
            for path in set(matches):
                if current(pending[path]):
                    del pending[path]
    return sorted(pending)


def _check_student_text(path, text):
    if path == 'current.md':
        text = files.active_checkpoint(text)
    issues = math_text.student_issues(text)
    if issues:
        return 'Raw LaTeX or math markup in ' + path + ' at line ' + str(issues[0]['line']) + '. Use readable notation.'


def inspect_artifact(root, spec, prior):
    _, path = records.target_path(root, spec['path'])
    if not path.is_file() or path.stat().st_size == 0:
        return None, 'Missing/empty delivery: ' + spec['path']
    data = path.read_bytes()
    digest = records.digest(data)
    mode = spec['freshness']
    if mode == 'new' and spec['before'] != 'absent':
        return None, 'Expected a new artifact, but it predated this run: ' + spec['path']
    if mode == 'unchanged' and digest != spec['before']:
        return None, 'Checkpoint current.md changed unexpectedly during unchanged-checkpoint run: ' + spec['path']
    if mode in {'new', 'changed'} and digest == spec['before']:
        return None, 'Artifact was not updated for this run: ' + spec['path']
    for source in spec['sources']:
        p = files.plain_path(source['path'])
        if not p.is_file() or files.sha_file(p) != source['sha256']:
            return None, 'Artifact dependency changed: ' + source['path']
    if mode == 'reuse':
        old = prior.get(spec['path'])
        if not old or old.get('sha256') != digest or old.get('sources') != spec['sources']:
            return None, 'Reuse has no matching prior verified artifact/source receipt: ' + spec['path']
    extra = {}
    if path.suffix in {'.md', '.html', '.json'}:
        try:
            text = data.decode('utf-8')
            if path.suffix == '.json':
                json.loads(text)
        except (ValueError, UnicodeError):
            return None, 'Unreadable delivery format: ' + spec['path']
        stripped_text = re.sub(r'<!--.*?-->', '', text, flags=re.DOTALL) if path.suffix == '.md' else text
        if exam_provenance.is_placeholder_text(stripped_text):
            return None, 'Placeholder is not a delivery: ' + spec['path']
        if path.suffix == '.md' and spec['kind'] != 'analysis_detail' and (
                mode not in {'unchanged', 'present'} or digest != spec['before']):
            error = _check_student_text(spec['path'], text)
            if error:
                return None, error
        if path.suffix == '.html':
            page = math_text.StudentPage()
            try:
                page.feed(text)
                page.close()
            except ValueError as exc:
                return None, spec['path'] + ': ' + str(exc)
            if spec['kind'] == 'notes' and spec['path'].startswith('notes/chapters/'):
                extra['lesson_sources'] = [
                    {'path': src['path'], 'sha256': src['sha256']} for src in page.sources
                    if src.get('module') == 'course-study' and isinstance(src.get('path'), str)
                    and src['path'] in page.included_sources and src['path'] not in page.unresolved_sources
                    and src['path'].startswith('lessons/') and isinstance(src.get('sha256'), str)]
            if '<html' not in text.lower() or ('<body' not in text.lower() and '<main' not in text.lower()):
                return None, 'Expected a readable complete HTML artifact: ' + spec['path']
            link_error = _check_artifact_local_links(root, spec['path'], text)
            if link_error:
                return None, link_error
    return {'path': spec['path'], 'kind': spec['kind'], 'sha256': digest, 'sources': spec['sources'], **extra}, None


def _verify_course(root, run, materials_only=False, checkpoint_draft=None):
    root = files.resolve_record_root(root)
    if not root.is_dir():
        raise ValueError('Course root must exist')
    with records.course_lock(root):
        records.check_pending(root)
        path = private_path(root, run)
        plan = json.loads(path.read_text(encoding='utf-8'))
        if plan.get('version') != 1 or plan.get('run') != run or plan.get('root') != str(root):
            raise ValueError('Delivery run does not match the selected course')
        home = visible_home(plan['course_home'])
        has_manifest = plan.get('has_manifest', True)
        required_kinds = ({'lesson'} if (plan['activity'] == 'lesson' and plan.get('allow_deferred_notes'))
                          else REQUIRED.get(plan['activity'], set()))
        if has_manifest:
            registry, current_sha = files.registry(root)
            material_home = files.plain_path(plan['materials_root'])
            if plan.get('legacy_root'):
                records.check_visible_root(root)
                root_ok = records.is_existing_course_root(root)
            else:
                root_ok = files.beneath(root, home)
            disjoint = not files.beneath(root, material_home) and not files.beneath(material_home, root)
            valid_locations = root_ok and disjoint and (
                files.beneath(material_home, home) or registry['materials_root'] == str(material_home)
            )
            if (not valid_locations
                    or registry['materials_root'] != str(material_home)
                    or not required_kinds.issubset({e['kind'] for e in plan['expected']})):
                raise ValueError('Delivery scope/locations changed; preserve the original task obligations')
            inbox = str(Path(plan['materials_root']) / 'inbox')
        else:
            records.check_visible_root(root)
            if materials_only:
                raise ValueError('Legacy course without materials.json cannot run --materials-only verification')
            if (not records.is_existing_course_root(root)
                    or plan['sources']
                    or not required_kinds.issubset({e['kind'] for e in plan['expected']})):
                raise ValueError('Delivery scope/locations changed; preserve the original task obligations')
            if plan.get('materials_root'):
                material_home = files.plain_path(plan['materials_root'])
                if files.beneath(root, material_home) or files.beneath(material_home, root):
                    raise ValueError('Keep material files and learning outputs in separate directories')
            registry, current_sha = {'entries': []}, 'absent'
            inbox = None
        errors, archive_errors, pending, materials_checked, artifacts = [], [], [], [], []
        moved_count = 0
        source_paths = set()
        for source in plan['sources']:
            entry = source_entry(source, registry['entries'])
            if not entry:
                err = 'Supplied material not received/classified: ' + source['path']
                archive_errors.append(err); errors.append(err); continue
            canonical = files.plain_path(entry['path'])
            category_root = files.plain_path(Path(plan['materials_root']) / entry['category'])
            if not files.beneath(canonical, category_root) or not canonical.is_file() or files.sha_file(canonical) != source['sha256']:
                err = 'Archived material bytes/category do not match supplied batch: ' + source['path']
                archive_errors.append(err); errors.append(err); continue
            original = files.plain_path(source['path'])
            if plan.get('source_policy', 'move') == 'move' and original != canonical and original.exists():
                err = 'Source still remains; a copy does not satisfy move: ' + source['path']
                archive_errors.append(err); errors.append(err)
            elif plan.get('source_policy', 'move') == 'move' and original != canonical:
                moved_count += 1
            for previous in entry.get('versions', []):
                if previous['sha256'] == source['sha256'] and previous['path'] != str(canonical) and Path(previous['path']).exists():
                    err = 'Identical previous category copy remains: ' + previous['path']
                    archive_errors.append(err); errors.append(err)
            if entry['category'] == 'unclassified':
                pending.append({'id': entry['id'], 'reason': '用途仍待确认', 'path': str(canonical)})
            if not entry.get('chapters'):
                pending.append({'id': entry['id'], 'reason': '章节定位仍待确认', 'path': str(canonical)})
            if str(canonical) not in source_paths:
                materials_checked.append({'id': entry['id'], 'path': str(canonical), 'sha256': source['sha256'], 'category': entry['category']})
                source_paths.add(str(canonical))
        archive_status = 'not_applicable' if not plan['sources'] else ('incomplete' if archive_errors else 'completed')
        for source in plan['dependencies']:
            original = files.plain_path(source['path'])
            if not original.is_file() or files.sha_file(original) != source['sha256']:
                errors.append('Current task source changed after begin: ' + source['path'])
        question_refs = plan.get('question_refs', [])
        for ref in question_refs:
            _, target = records.target_path(root, ref['path'])
            if not target.is_file() or files.sha_file(target) != ref['sha256']:
                errors.append('Referenced question changed or missing after begin: ' + ref['path'])
        prior_path = metadata(root) / 'artifacts.json'
        prior = json.loads(prior_path.read_text()) if prior_path.exists() else {}
        for spec in ([] if materials_only else plan['expected']):
            try:
                if checkpoint_draft is not None and spec['kind'] == 'checkpoint':
                    spec = dict(spec, freshness='unchanged')
                item, error = inspect_artifact(root, spec, prior)
            except (OSError, ValueError) as exc:
                item, error = None, str(exc)
            if error: errors.append(error)
            elif item: artifacts.append(item)
        check_checkpoint = checkpoint_draft is not None or any(spec['kind'] == 'checkpoint' for spec in plan['expected'])
        html_targets = {a['path'] for a in artifacts if a['path'].lower().endswith('.html')}
        if not materials_only and (check_checkpoint or html_targets):
            if checkpoint_draft is not None:
                error = _check_student_text('current.md', checkpoint_draft)
                if error:
                    errors.append(error)
            cp_resume = files._extract_resume_summary(root, checkpoint=checkpoint_draft)
            for ba in (cp_resume or {}).get('broken_anchors') or []:
                if not check_checkpoint and ba['path'] not in html_targets:
                    continue
                errors.append(
                    'Broken resume anchor in current.md: ' + ba['href']
                    + ' (anchor #' + ba['fragment'] + ' not found in ' + ba['path']
                    + '; fix current.md or link to the chapter page without #fragment)'
                )
        if not materials_only and question_refs:
            feedback_items = [i for i in artifacts if i['kind'] == 'feedback']
            bindings = plan.get('feedback_bindings')
            if bindings is None:
                bindings = _bind_feedback_question_refs(plan['expected'], question_refs)
            for item in feedback_items:
                bound_indices = bindings.get(item['path'], [])
                bound_refs = [question_refs[i] for i in bound_indices if 0 <= i < len(question_refs)]
                item['bound_question_refs'] = [{'id': r['id'], 'path': r['path']} for r in bound_refs]
                bound_quiz_refs = [r for r in bound_refs if r['path'].startswith('quizzes/')]
                raw_feedback = (root / item['path']).read_text(encoding='utf-8')
                public_lines = list(_feedback_lines(raw_feedback))
                fb_text = '\n'.join(public_lines)
                if not any(line.strip() and not line.lstrip().startswith('#')
                           and not re.fullmatch(r'(?:[-*]\s+)?(?:\*{0,2}(?:测验版本(?:号)?|版本(?:号)?|quiz version)\*{0,2}\s*[:：]\s*)?`?quiz_version\s*=\s*[^`\s,;|)）\]】*]+`?\*{0,2}', line.strip(), re.IGNORECASE)
                           for line in public_lines):
                    errors.append('Feedback contains no answer record: ' + item['path'])
                for ref in bound_refs:
                    if ref not in bound_quiz_refs and not _feedback_mentions_any_id(fb_text, {ref['id']}):
                        errors.append('Bound question ' + ref['id'] + ' is not referenced in feedback ' + item['path'])
                if not bound_quiz_refs:
                    continue
                if len({r['path'] for r in bound_quiz_refs}) > 1:
                    errors.append('Bind a separate feedback artifact to each quiz: ' + item['path'])
                    continue
                fb_versions, fb_partial_versions = _extract_feedback_quiz_versions(raw_feedback)
                exported_qids = _extract_feedback_question_ids(fb_text)
                item['quiz_versions'] = fb_versions
                if fb_partial_versions:
                    item['quiz_versions_partial'] = fb_partial_versions

                matched_quiz_refs = [
                    r for r in bound_quiz_refs
                    if r.get('quiz_version') and not r.get('legacy_quiz_version') and not r.get('unverified_quiz_version')
                ]
                legacy_quiz_refs = [r for r in bound_quiz_refs if r.get('legacy_quiz_version')]
                unverified_quiz_refs = [r for r in bound_quiz_refs if r.get('unverified_quiz_version')]
                unversioned_plain_quiz_refs = [
                    r for r in bound_quiz_refs
                    if not r.get('quiz_version') and not r.get('legacy_quiz_version') and not r.get('unverified_quiz_version')
                ]
                expected_matched_set = {r['quiz_version'] for r in matched_quiz_refs}
                expected_legacy_set = {r['legacy_quiz_version'] for r in legacy_quiz_refs}

                unaccounted_versions = [
                    ver for ver in fb_versions
                    if ver not in expected_matched_set and ver not in expected_legacy_set
                ]
                item_had_mismatch = False
                item_had_missing = False
                item_had_legacy = False
                item_had_unverified = False

                # 1) Check unaccounted complete 12-hex versions declared in this feedback file.
                for ver in unaccounted_versions:
                    if unverified_quiz_refs and not matched_quiz_refs and not legacy_quiz_refs:
                        item_had_mismatch = True
                        errors.append(
                            'Declared unverified_quiz_version=true for '
                            + ', '.join(r['path'] for r in unverified_quiz_refs)
                            + ', but feedback ' + item['path'] + ' already declares a readable quiz_version (12-hex: '
                            + ver + '); remove unverified_quiz_version and verify against quiz_version or legacy_quiz_version'
                        )
                    else:
                        item_had_mismatch = True
                        expected_desc = ', '.join(sorted(expected_matched_set)) or '无版本'
                        pending.append({
                            'id': ','.join(r['id'] for r in bound_quiz_refs) or item['path'],
                            'reason': '测验反馈版本 quiz_version=' + ver + ' 与绑定测验版本（' + expected_desc + '）不一致，保留为旧版/待核对记录，未归入新版题目',
                            'path': item['path'],
                        })
                        errors.append(
                            'Quiz version mismatch in ' + item['path'] + ': feedback declares quiz_version=' + ver
                            + ', but referenced quiz version is ' + (', '.join(sorted(expected_matched_set)) or 'missing')
                            + '; preserve feedback as an old-version/pending-review record (e.g. legacy_quiz_version) rather than attributing it to the revised quiz'
                        )

                # 2) Verify every bound normal versioned quiz ref is matched by a complete 12-hex quiz_version.
                for mref in matched_quiz_refs:
                    if mref['quiz_version'] not in fb_versions:
                        if unaccounted_versions and len(matched_quiz_refs) == 1 and not legacy_quiz_refs:
                            # Already reported as a clean version mismatch above.
                            continue
                        item_had_missing = True
                        partial_note = ('（仅识别到残缺片段 ' + ', '.join(fb_partial_versions) + '）') if fb_partial_versions else ''
                        pending.append({
                            'id': mref['id'],
                            'reason': '作答反馈缺少绑定测验 ' + mref['path'] + ' 所需的完整 12 位 quiz_version=' + mref['quiz_version'] + partial_note + '，保留原作答为待核对记录',
                            'path': item['path'],
                        })
                        errors.append(
                            'Missing or incomplete quiz_version in ' + item['path'] + ': bound quiz ' + mref['id'] + ' (' + mref['path']
                            + ') requires complete 12-hex quiz_version=' + mref['quiz_version']
                            + ((' (found partial/unreadable: ' + ', '.join(fb_partial_versions) + ')') if fb_partial_versions else '')
                            + '; include full 12-hex quiz_version from the quiz printout/export, or explicitly set unverified_quiz_version=true on question_ref to preserve raw feedback as pending review'
                        )

                # 3) Verify every bound legacy_quiz_version ref is actually declared in this feedback file.
                for lref in legacy_quiz_refs:
                    lver = lref['legacy_quiz_version']
                    if lver in fb_versions:
                        item_had_legacy = True
                        pending.append({
                            'id': lref['id'],
                            'reason': '测验反馈对应旧版 quiz_version=' + lver + '（当前 ' + lref['path'] + ' 为 ' + (lref.get('quiz_version') or '无版本') + '），已作为旧版待核对记录保留，未归入新版题目',
                            'path': item['path'],
                        })
                    else:
                        item_had_missing = True
                        errors.append(
                            'Declared legacy_quiz_version=' + lver + ' for ' + lref['path']
                            + ' was not found in bound feedback ' + item['path']
                        )

                # 4) Handle bound unverified_quiz_version refs (partial/truncated tokens do NOT count as readable 12-hex versions).
                for uref in unverified_quiz_refs:
                    if unaccounted_versions:
                        if matched_quiz_refs or legacy_quiz_refs:
                            item_had_mismatch = True
                            errors.append(
                                'Declared unverified_quiz_version=true for ' + uref['path']
                                + ', but bound feedback ' + item['path'] + ' already declares a readable quiz_version (12-hex: '
                                + ', '.join(unaccounted_versions) + '); remove unverified_quiz_version and verify against quiz_version or legacy_quiz_version'
                            )
                        continue
                    item_had_unverified = True
                    cur_ver_desc = ('当前版本 ' + uref['quiz_version']) if uref.get('quiz_version') else '当前测验 HTML 无版本号'
                    partial_desc = ('，仅辨认出残缺片段 ' + ', '.join(fb_partial_versions)) if fb_partial_versions else ''
                    pending.append({
                        'id': uref['id'],
                        'reason': '作答反馈缺少完整 12 位 quiz_version（如纸卷照片版本号模糊或旧版无版本' + partial_desc + '），已保留原作答为待核对记录，未归入当前测验 ' + uref['path'] + '（' + cur_ver_desc + '）',
                        'path': item['path'],
                    })

                # 5) Legacy unversioned HTML (no data-quiz-version) without explicit flag must NEVER pass as verified/matched.
                for old_ref in unversioned_plain_quiz_refs:
                    item_had_unverified = True
                    old_ref['unverified_quiz_version'] = True
                    partial_desc = ('（反馈仅见残缺片段 ' + ', '.join(fb_partial_versions) + '）') if fb_partial_versions else ''
                    pending.append({
                        'id': old_ref['id'],
                        'reason': '旧版测验 ' + old_ref['path'] + ' 本身无 data-quiz-version，无法执行 12 位版本核对' + partial_desc + '，已保留原作答为待核对记录，未归入已核验版本',
                        'path': item['path'],
                    })

                # A historical or unverifiable export stays pending; its question IDs
                # belong to that version, not to the current HTML.
                for ref in matched_quiz_refs:
                    ids = set(ref.get('html_qids', []))
                    paper = ref.get('paper_code_map', {})
                    ambiguous = {code for code, internal in paper.items() if code in ids and code != internal}
                    unknown = set(exported_qids) - ids - paper.keys() if ids else set()
                    if unknown:
                        item_had_mismatch = True
                        errors.append('Feedback ' + item['path'] + ' contains question id(s) not present in bound quiz: '
                                      + ', '.join(sorted(unknown)))
                    wanted = ref['id']
                    target_qid = paper.get(wanted, wanted)
                    if wanted in ambiguous:
                        item_had_mismatch = True
                        errors.append('Ambiguous paper/internal question id ' + wanted + ' in ' + ref['path']
                                      + '; use an unambiguous identifier from the original version')
                        continue
                    if target_qid in ids:
                        candidates = {target_qid} | {code for code, qid in paper.items() if qid == target_qid}
                    elif len(ids) == 1:
                        candidates = ids | set(paper) | {wanted}
                    else:
                        candidates = ids | set(paper)
                    if exported_qids:
                        # Standard quiz exports always emit data-qid (never paper codes), so an
                        # unambiguous wanted ref pointing to target_qid matches [target_qid] directly.
                        matched_ids = (set(exported_qids) & {target_qid}) if target_qid in ids else ((set(exported_qids) & candidates) - ambiguous)
                        if not matched_ids:
                            matched_ids = (set(exported_qids) & candidates) - ambiguous
                    else:
                        seen_qids = [token for token in candidates if _feedback_mentions_any_id(fb_text, {token})]
                        matched_ids = (set(seen_qids) & candidates) - ambiguous
                    if ids and not matched_ids:
                        item_had_mismatch = True
                        errors.append('Bound question ' + wanted + ' (' + ref['path']
                                      + ') was not found in feedback summary ' + item['path'])
                    elif not ids and not exported_qids and not _feedback_mentions_any_id(fb_text, {wanted}):
                        item_had_mismatch = True
                        errors.append('Bound question ' + wanted + ' is not referenced in feedback ' + item['path'])

                if item_had_mismatch:
                    item['quiz_version_match'] = 'mismatch'
                elif item_had_missing:
                    item['quiz_version_match'] = 'missing'
                elif item_had_legacy and item_had_unverified:
                    item['quiz_version_match'] = 'pending_mixed'
                elif item_had_legacy:
                    item['quiz_version_match'] = 'legacy_unmatched'
                elif item_had_unverified:
                    item['quiz_version_match'] = 'unverified'
                else:
                    item['quiz_version_match'] = 'matched'
        if not materials_only and plan['activity'] == 'analysis':
            mat_deps = plan.get('material_dependencies') or []
            analysis_deps = [m for m in mat_deps if m.get('category') in {'exams', 'exercises', 'solutions'}] or mat_deps
            brief_item = next((i for i in artifacts if i['kind'] == 'analysis_brief'), None)
            detail_items = [i for i in artifacts if i['kind'] == 'analysis_detail']
            combined_declared = {}
            if brief_item is not None:
                b_decl, b_substance, b_err = exam_provenance.inspect_exam_file(root / brief_item['path'])
                if b_err:
                    errors.append(b_err)
                else:
                    if not b_substance:
                        errors.append('exam/brief.md has no analysis body beyond material declarations')
                    try:
                        exam_provenance.merge_declared_map(combined_declared, b_decl, brief_item['path'])
                    except ValueError as exc:
                        errors.append(str(exc))
                    if analysis_deps:
                        missing_brief = [m for m in analysis_deps if b_decl.get(m['id']) != m['sha256']]
                        if missing_brief:
                            errors.append('exam/brief.md does not declare coverage of analyzed materials (' + _format_material_labels(missing_brief) + ') via <!-- exam-materials: [...] -->')
                        elif b_substance:
                            brief_item['material_versions'] = _material_version_entries(analysis_deps)
            if detail_items:
                union_covered = set()
                for item in detail_items:
                    d_decl, d_substance, d_err = exam_provenance.inspect_exam_file(root / item['path'])
                    if d_err:
                        errors.append(d_err)
                        continue
                    if not d_substance:
                        errors.append(item['path'] + ' has no analysis content beyond material declarations')
                        continue
                    try:
                        exam_provenance.merge_declared_map(combined_declared, d_decl, item['path'])
                    except ValueError as exc:
                        errors.append(str(exc))
                        continue
                    if analysis_deps:
                        matched = _matched_materials(d_decl, analysis_deps)
                        if matched:
                            item['material_versions'] = _material_version_entries(matched)
                            union_covered.update((m['id'], m['sha256']) for m in matched)
                if analysis_deps:
                    missing_detail = [m for m in analysis_deps if (m['id'], m['sha256']) not in union_covered]
                    if missing_detail:
                        errors.append('Internal exam analysis evidence does not declare coverage of analyzed materials (' + _format_material_labels(missing_detail) + ') via <!-- exam-materials: [...] --> or JSON materials')
        analysis_materials = [e for e in materials_checked if e['category'] in {'exams', 'exercises', 'solutions'}]
        needs_analysis = plan['activity'] in {'setup', 'intake'} and bool(analysis_materials)
        exam_before = plan.get('exam_before', {})
        batch_versions = _material_version_entries(analysis_materials)
        batch_labels = _format_material_labels(analysis_materials)
        analysis_handoff = 'not_required'
        if needs_analysis:
            brief = root / 'exam/brief.md'
            brief_bytes = state_bytes(brief)
            brief_digest = records.digest(brief_bytes)
            brief_nonempty = bool(brief_bytes and brief.read_text(encoding='utf-8').strip())
            brief_changed = brief_nonempty and brief_digest != exam_before.get('exam/brief.md', 'absent')
            brief_prior = brief_nonempty and _covers_material_versions(prior.get('exam/brief.md'), brief_digest, analysis_materials)
            brief_declared, brief_substance, brief_decl_err = exam_provenance.inspect_exam_file(brief) if brief_nonempty else ({}, False, None)
            brief_missing = [m for m in analysis_materials if brief_declared.get(m['id']) != m['sha256']]
            brief_covers = (
                brief_nonempty and brief_decl_err is None and brief_substance
                and not brief_missing and (brief_changed or brief_prior)
            )
            details = _iter_exam_files(root, include_brief=False)
            changed_details = []
            contributing_details = []
            union_covered = set()
            detail_errors = []
            combined_declared = {}
            if brief_nonempty and brief_decl_err is None and (brief_changed or brief_prior):
                try:
                    exam_provenance.merge_declared_map(combined_declared, brief_declared, 'exam/brief.md')
                except ValueError as exc:
                    detail_errors.append(str(exc))
            for p in details:
                rel = str(p.relative_to(root))
                d_bytes = state_bytes(p)
                d_digest = records.digest(d_bytes)
                if not d_bytes:
                    continue
                d_changed = d_digest != exam_before.get(rel, 'absent')
                d_decl, d_substance, d_err = exam_provenance.inspect_exam_file(p)
                matched = _matched_materials(d_decl, analysis_materials) if d_err is None else []
                prior_matched = [m for m in matched if _covers_material_versions(prior.get(rel), d_digest, [m])]
                participating = d_changed or bool(prior_matched)
                if not participating:
                    continue
                if d_changed:
                    changed_details.append(p)
                if d_err:
                    detail_errors.append(d_err)
                    continue
                if not d_substance:
                    detail_errors.append(rel + ' has no analysis content beyond material declarations; archive ' + archive_status + ', exam-analysis update pending')
                    continue
                try:
                    exam_provenance.merge_declared_map(combined_declared, d_decl, rel)
                except ValueError as exc:
                    detail_errors.append(str(exc))
                    continue
                covered_by_p = matched if d_changed else prior_matched
                if covered_by_p:
                    contributing_details.append((p, covered_by_p))
                    union_covered.update((m['id'], m['sha256']) for m in covered_by_p)
            missing_detail_materials = [m for m in analysis_materials if (m['id'], m['sha256']) not in union_covered]
            details_cover_all = bool(contributing_details) and not missing_detail_materials and not detail_errors
            analysis_handoff = 'completed' if (brief_covers and details_cover_all) else 'pending_update'
            if not materials_only:
                if not brief_nonempty:
                    errors.append('Supplied questions need a scoped analysis brief: exam/brief.md (' + batch_labels + ')')
                elif brief_decl_err:
                    errors.append(brief_decl_err)
                elif not brief_substance:
                    errors.append('exam/brief.md has no analysis body beyond material declarations (' + batch_labels + '); archive ' + archive_status + ', exam-analysis update pending')
                elif not (brief_changed or brief_prior):
                    errors.append('Existing exam/brief.md was not updated to cover this batch (' + batch_labels + '); archive ' + archive_status + ', exam-analysis update pending')
                elif brief_missing:
                    errors.append('exam/brief.md was edited but does not declare coverage of this batch (' + _format_material_labels(brief_missing) + ') via <!-- exam-materials: [...] -->; archive ' + archive_status + ', exam-analysis update pending')
                if not details:
                    errors.append('Supplied questions need internal analysis evidence as well as a brief (' + batch_labels + ')')
                elif detail_errors:
                    errors.extend(detail_errors)
                elif not changed_details and not contributing_details:
                    errors.append('Existing internal exam analysis evidence was not updated to cover this batch (' + batch_labels + '); archive ' + archive_status + ', exam-analysis update pending')
                elif missing_detail_materials:
                    errors.append('Internal exam analysis evidence was edited but does not declare coverage of this batch (' + _format_material_labels(missing_detail_materials) + ') via <!-- exam-materials: [...] --> or JSON materials; archive ' + archive_status + ', exam-analysis update pending')
                if brief_covers and details_cover_all:
                    analysis_errors = 0
                    candidate_specs = [(brief, 'analysis_brief', analysis_materials)] + [
                        (p, 'analysis_detail', covered_by_p) for p, covered_by_p in contributing_details
                    ]
                    for candidate, kind, covered_mats in candidate_specs:
                        relative = str(candidate.relative_to(root))
                        versions_for_item = _material_version_entries(covered_mats)
                        existing_item = next((e for e in artifacts if e['path'] == relative), None)
                        if existing_item is not None:
                            existing_item['material_versions'] = versions_for_item
                            continue
                        evidence = {'path': relative, 'kind': kind, 'freshness': 'present', 'before': 'absent',
                                    'sources': [capture(e['path']) for e in covered_mats]}
                        item, error = inspect_artifact(root, evidence, prior)
                        if error:
                            analysis_errors += 1
                            errors.append(error)
                        else:
                            item['material_versions'] = versions_for_item
                            artifacts.append(item)
                    if analysis_errors:
                        analysis_handoff = 'pending_update'
        required_handoffs = ([{
            'module': 'exam-analysis',
            'status': analysis_handoff,
            'outputs': ['exam/brief.md', 'exam/内部依据'],
            'materials': [{'id': e['id'], 'path': e['path'], 'sha256': e['sha256'], 'category': e['category']} for e in analysis_materials],
            'scope': 'Only this received batch (verified by material id and sha256); teacher tutorials, mock papers and marking schemes count too, without requiring a scheduled exam.',
        }] if needs_analysis else [])
        deferred_notes = []
        if not materials_only:
            for item in artifacts:
                if item['kind'] == 'lesson' and (plan.get('allow_deferred_notes')
                                                 or prior.get(item['path'], {}).get('deferred_notes')):
                    item['deferred_notes'] = True
            deferred_notes = _pending_lessons(root, {**prior, **{a['path']: a for a in artifacts}})
            for lesson in deferred_notes:
                pending.append({'id': lesson, 'path': lesson, 'reason': '待补章笔记，合入本课对应版本后复核'})
        external_materials = _is_external_materials(plan)
        report = {'run': run, 'run_seq': plan.get('seq', 0), 'activity': plan['activity'], 'checked_at': now(),
                  'verification_phase': 'material_handoff' if materials_only else 'full_delivery', 'root': str(root),
                  'course_home': plan['course_home'], 'registry_sha256': current_sha,
                  'materials_root': plan.get('materials_root'),
                  'materials_access': 'read_only' if external_materials else 'writable',
                  'external_materials': external_materials,
                  'status': 'incomplete' if errors else ('verified_with_pending' if pending else 'verified'),
                  'archive_status': archive_status, 'analysis_handoff': analysis_handoff,
                  'errors': errors, 'pending': pending, 'materials_checked': materials_checked,
                  'question_refs_checked': question_refs,
                  'artifacts_checked': artifacts, 'checked_supplied_files': len(plan['sources']),
                  'inbox': None if external_materials else inbox,
                  'moved_count': moved_count, 'pending_count': len(pending), 'deferred_notes': deferred_notes,
                  'required_handoffs': required_handoffs,
                  'source_policy': plan.get('source_policy', 'move'),
                  'scope': 'This task batch and declared outputs only; no full-course rescan or pedagogical correctness proof.'}
        plan['last_check'] = report
        save_json(path, plan)
        return report


def _published_nav_path(root):
    return metadata(root) / 'published.json'


def _record_published_nav_locked(root, run, index_digests=None, portal_path=None, portal_sha=None):
    """Record exact in-memory generated SHA256 digests under an already-held course_lock (never re-reading disk)."""
    pub_path = _published_nav_path(root)
    try:
        existing = json.loads(pub_path.read_text(encoding='utf-8')) if pub_path.exists() else {}
        if not isinstance(existing, dict):
            existing = {}
    except (OSError, ValueError):
        existing = {}
    indexes = dict(existing.get('indexes') or {})
    if index_digests:
        for idx_path, digest in index_digests.items():
            if isinstance(digest, str):
                indexes[idx_path] = digest
    payload = {'run': run, 'indexes': indexes}
    if portal_path is not None and isinstance(portal_sha, str):
        payload['portal'] = {'path': str(portal_path), 'sha256': portal_sha}
    elif isinstance(existing.get('portal'), dict):
        payload['portal'] = existing['portal']
    save_json(pub_path, payload)


def _record_published_nav(root, run, index_digests=None, portal_path=None, portal_sha=None):
    """Record exact generated SHA256 digests of delivery-published navigation files for safe sibling handoff."""
    with records.course_lock(root):
        _record_published_nav_locked(root, run, index_digests=index_digests, portal_path=portal_path, portal_sha=portal_sha)


def _recorded_portal_sha(root, portal_path):
    pub_path = _published_nav_path(root)
    if not pub_path.is_file():
        return None
    try:
        published = json.loads(pub_path.read_text(encoding='utf-8'))
        pub_portal = published.get('portal') if isinstance(published, dict) else None
        if isinstance(pub_portal, dict) and pub_portal.get('path') == str(portal_path):
            return pub_portal.get('sha256')
    except (OSError, ValueError):
        return None
    return None


def _rebase_verified_nav(root, path, plan, index_keys, include_portal=False):
    """Rebase stale index/portal expectations ONLY when disk matches a verified delivery publication."""
    pub_path = _published_nav_path(root)
    if not pub_path.is_file():
        return plan
    with records.course_lock(root):
        try:
            published = json.loads(pub_path.read_text(encoding='utf-8'))
            if not isinstance(published, dict):
                return plan
        except (OSError, ValueError):
            return plan
        pub_indexes = published.get('indexes') or {}
        changed = False
        idx_before = dict(plan.get('index_before') or {})
        for idx_path in index_keys:
            cur_sha = records.digest(state_bytes(root / idx_path))
            if idx_before.get(idx_path) != cur_sha and pub_indexes.get(idx_path) == cur_sha:
                idx_before[idx_path] = cur_sha
                changed = True
        if include_portal:
            portal_path = Path(plan['course_home']) / PORTAL
            cur_portal = records.digest(state_bytes(portal_path))
            pub_portal = published.get('portal') or {}
            if (plan.get('portal_before') != cur_portal
                    and pub_portal.get('path') == str(portal_path)
                    and pub_portal.get('sha256') == cur_portal):
                plan['portal_before'] = cur_portal
                changed = True
        if changed:
            plan['index_before'] = idx_before
            save_json(path, plan)
    return plan


def verify_course(root, run, materials_only=False):
    root = files.resolve_record_root(root)
    report = _verify_course(root, run, materials_only)
    if materials_only and not report['errors']:
        path = private_path(root, run)
        plan = json.loads(path.read_text(encoding='utf-8'))
        try:
            # The readable material/chapter index must already exist at handoff,
            # before teaching/analysis, not only at the final lesson publication.
            plan = _rebase_verified_nav(root, path, plan, files.INDEX_PATHS, include_portal=False)
            link_base = Path(plan['root_entry']) if plan.get('root_entry') and files.beneath(Path(plan['root_entry']), Path(plan['course_home'])) else root
            build_kwargs = {'link_base': link_base}
            if _is_external_materials(plan):
                build_kwargs['course_home'] = Path(plan['course_home'])
            idx_res = files.build_indexes(root, report['registry_sha256'], plan['index_before'], **build_kwargs)
            gen_digests = idx_res.get('digests') or {}
            with records.course_lock(root):
                records.check_pending(root)
                _record_published_nav_locked(root, run, index_digests=gen_digests)
                current_reg = records.read_record(root, 'materials.json')
                if current_reg['sha256'] != report['registry_sha256']:
                    raise records.StaleVersionError(
                        'Material registry changed during material handoff; re-run verify --materials-only'
                    )
                for idx_path in files.INDEX_PATHS:
                    idx_file = root / idx_path
                    if not idx_file.is_file() or idx_file.stat().st_size == 0:
                        raise records.StaleVersionError(
                            'Missing or empty handoff navigation file (' + idx_path + '); re-run verify --materials-only'
                        )
                    expected_idx_sha = gen_digests.get(idx_path)
                    if not expected_idx_sha or records.digest(state_bytes(idx_file)) != expected_idx_sha:
                        raise records.StaleVersionError(
                            'Handoff navigation file changed after generation (' + idx_path + '); re-run verify --materials-only'
                        )
                plan = json.loads(path.read_text(encoding='utf-8'))
                plan['index_before'] = dict(gen_digests)
                report['material_index'] = str(link_base / 'materials-index.md')
                plan['material_handoff'] = report
                plan['last_check'] = report
                save_json(path, plan)
        except (OSError, ValueError) as exc:
            report['errors'].append(str(exc))
            report['status'] = 'incomplete'
            if isinstance(exc, records.StaleVersionError):
                report['retryable_conflict'] = True
            with records.course_lock(root):
                latest_plan = json.loads(path.read_text(encoding='utf-8'))
                latest_plan['last_check'] = report
                save_json(path, latest_plan)
    return report


def _is_external_materials(plan):
    if not plan.get('has_manifest', True):
        return False
    access = plan.get('materials_access')
    if access == 'read_only':
        return True
    if access == 'writable':
        return False
    if 'readonly_materials' in plan:
        return bool(plan['readonly_materials'])
    return bool(
        plan.get('materials_root')
        and not files.beneath(Path(plan['materials_root']), Path(plan['course_home']))
    )


def publish_portal(plan, root):
    home = visible_home(plan['course_home'])
    target = files.plain_path(home / PORTAL)
    expected = plan['portal_before']
    entry_base = Path(plan['root_entry']) if plan.get('root_entry') and files.beneath(Path(plan['root_entry']), home) else root
    index = quote(os.path.relpath(entry_base / 'index.html', home), safe='/')
    receipt = quote(os.path.relpath(entry_base / 'delivery.md', home), safe='/')
    if _is_external_materials(plan):
        mat_root_str = str(Path(plan['materials_root']))
        source_card = (
            '<div class="portal-item"><span class="item-label">外部只读资料来源（试跑 / 引用模式）</span>'
            '<span class="item-note">原资料位于：' + escape(mat_root_str) + '（只读参考，不在此处向原课程投递箱写入新资料）。</span></div>'
        )
    elif plan.get('has_manifest', True):
        inbox_path = str(Path(plan['materials_root']) / 'inbox')
        inbox = quote(os.path.relpath(inbox_path, home), safe='/')
        source_card = (
            '<div class="portal-item"><span class="item-label">新增课程资料投递箱</span>'
            '<a href="' + escape(inbox, quote=True) + '" class="portal-link">' + escape(inbox_path) + '</a></div>'
        )
    else:
        source_card = (
            '<div class="portal-item"><span class="item-label">资料来源</span>'
            '<span class="item-note">沿用既有课程原只读资料（未建资料箱）。</span></div>'
        )
    css = (
        ':root{color-scheme:light;--bg:#f6f7f3;--surface:#ffffff;--subtle:#eef1eb;--ink:#182420;--muted:#4b5d56;'
        '--line:#d2dcd5;--accent:#1d634d;--accent-hover:#144a39;--accent-soft:#e4f0ea;--accent-ink:#134435;'
        '--shadow:0 8px 26px rgba(20,42,34,.07);--font:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}'
        '@media(prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#121816;--surface:#1a221f;--subtle:#212b27;'
        '--ink:#e7eee9;--muted:#9eb0a7;--line:#2e3c36;--accent:#57b894;--accent-hover:#74cba9;--accent-soft:#1b352c;--accent-ink:#c4f0de;--shadow:0 10px 28px rgba(0,0,0,.35)}}'
        '@media print{:root,:root:not([data-theme="light"]){color-scheme:light;--bg:#fff;--surface:#fff;--subtle:#f5f5f5;'
        '--ink:#111;--muted:#444;--line:#ccc;--accent:#1d634d;--accent-soft:#eef3f0;--accent-ink:#134435;--shadow:none}}'
        '*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:1.5rem;'
        'background:var(--bg);color:var(--ink);font:1.03125rem/1.7 var(--font);overflow-wrap:anywhere}'
        'main{width:min(100%,640px);background:var(--surface);border:1px solid var(--line);border-radius:16px;padding:1.75rem 2rem;box-shadow:var(--shadow)}'
        'h1{margin:0 0 .35rem;font-size:1.75rem;line-height:1.25;letter-spacing:-.02em}'
        '.lead{margin:0 0 1.4rem;color:var(--muted);font-size:.95rem}'
        '.primary-cta{display:flex;align-items:center;justify-content:space-between;min-height:48px;padding:.8rem 1.15rem;border-radius:11px;'
        'background:var(--accent);color:#fff;font-weight:650;text-decoration:none;margin-bottom:1.15rem}'
        '@media(prefers-color-scheme:dark){.primary-cta{color:#0e1d17}}'
        '.primary-cta:hover{background:var(--accent-hover)}'
        '.portal-grid{display:grid;gap:.75rem}'
        '.portal-item{padding:.85rem 1rem;border:1px solid var(--line);border-radius:11px;background:var(--subtle)}'
        '.item-label{display:block;font-size:.8125rem;font-weight:650;color:var(--muted);margin-bottom:.25rem}'
        '.portal-link{color:var(--accent);font-weight:600;text-decoration-thickness:.08em;text-underline-offset:.2em}'
        '.portal-link:hover{color:var(--accent-hover)}.item-note{color:var(--ink);font-size:.9375rem}'
        ':where(a):focus-visible{outline:3px solid var(--accent);outline-offset:2px}'
    )
    html = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
        '<title>' + escape(plan['course_id']) + ' · 课程入口</title><style>' + css + '</style></head>'
        '<body><main><h1>' + escape(plan['course_id']) + '</h1>'
        '<p class="lead">本页是课程总入口，所有学习产出与本次实际交付状态保存在学习产出目录。</p>'
        '<a href="' + escape(index, quote=True) + '" class="primary-cta"><span>打开课程资料与学习产出导航</span><span aria-hidden="true">→</span></a>'
        '<div class="portal-grid">' + source_card +
        '<div class="portal-item"><span class="item-label">交付核验回执</span>'
        '<a href="' + escape(receipt, quote=True) + '" class="portal-link">查看本次实际交付核验 (delivery.md)</a></div>'
        '</div></main></body></html>'
    )
    html_bytes = html.encode('utf-8')
    portal_sha = records.digest(html_bytes)
    with records.course_lock(root):
        current = state_bytes(target)
        if records.digest(current) != expected:
            raise ValueError('Course entry changed during this run; preserve and merge it')
        if current != html_bytes:
            records.backup_record(root, target, current)
            records.atomic_write(target, html_bytes)
        _record_published_nav_locked(root, plan['run'], portal_path=target, portal_sha=portal_sha)
    return target


def verify_portal_links(portal, root, plan):
    """Walk links logically from 课程入口.html -> index.html -> targets like a browser."""
    portal_html = portal.read_text(encoding='utf-8')
    logical_index = None
    for href in re.findall(r'<a\s+href="([^"]+)"', portal_html):
        rel = unquote(unescape(href))
        logical = Path(posixpath.normpath(posixpath.join(str(portal.parent), rel)))
        if logical.name == 'delivery.md':
            if logical.parent.resolve() != root.resolve():
                raise ValueError('Broken course portal delivery link: ' + rel + ' -> ' + str(logical))
        elif logical.name == 'index.html':
            if not logical.is_file() or logical.resolve() != (root / 'index.html').resolve():
                raise ValueError('Broken course portal index link: ' + rel + ' -> ' + str(logical))
            logical_index = logical
        elif not logical.exists():
            raise ValueError('Broken course portal link: ' + rel + ' -> ' + str(logical))
    if logical_index is None:
        raise ValueError('Course portal is missing its index.html link')
    index_html = logical_index.read_text(encoding='utf-8')
    for li_html in re.findall(r'<li>.*?</li>', index_html, re.DOTALL):
        match = re.search(r'<a\s+href="([^"]+)"', li_html)
        if not match:
            continue
        rel_target = unquote(unescape(match.group(1)))
        logical_target = Path(posixpath.normpath(posixpath.join(str(logical_index.parent), rel_target)))
        if not logical_target.is_file():
            raise ValueError('Broken index link from course portal: ' + rel_target + ' -> ' + str(logical_target))
    return logical_index


def _verify_index_html_links(index_html, logical_index, root, report, link_base):
    """Verify delivered files appear in index.html and every list link resolves inside disk."""
    for item in [*report['materials_checked'], *report['artifacts_checked']]:
        if item.get('kind') in {'solution', 'analysis_detail', 'checkpoint', 'course', 'material_map'}:
            continue
        if item['path'] in SETUP_FILES:
            continue
        is_abs = Path(item['path']).is_absolute()
        p = Path(item['path']) if is_abs else root / item['path']
        expected_url = files.relative_url(p, link_base if is_abs else root)
        if 'href="' + escape(expected_url, quote=True) + '"' not in index_html:
            raise ValueError('Current delivered file is missing from the learner index: ' + str(p))
    for li_html in re.findall(r'<li>.*?</li>', index_html, re.DOTALL):
        match = re.search(r'<a\s+href="([^"]+)"', li_html)
        if not match:
            continue
        rel_target = unquote(unescape(match.group(1)))
        logical_target = Path(posixpath.normpath(posixpath.join(str(logical_index.parent), rel_target)))
        if not logical_target.is_file():
            raise ValueError('Broken index link from course portal: ' + rel_target + ' -> ' + str(logical_target))
    resume_match = re.search(r'<section class="resume-card"[^>]*>.*?</section>', index_html, re.DOTALL)
    if resume_match:
        id_cache = {}
        for raw_href in re.findall(r'<a\b[^>]*\bhref="([^"]+)"', resume_match.group(0)):
            decoded = unescape(raw_href)
            parsed = urlsplit(decoded)
            if parsed.scheme or parsed.netloc or not parsed.path:
                continue
            rel_path = unquote(parsed.path)
            logical_target = Path(posixpath.normpath(posixpath.join(str(logical_index.parent), rel_path)))
            if not logical_target.is_file():
                raise ValueError('Broken resume link in index.html: ' + decoded + ' -> ' + str(logical_target))
            if parsed.fragment and logical_target.suffix.lower() in {'.html', '.htm'}:
                frag = unquote(parsed.fragment)
                cache_key = str(logical_target)
                if cache_key not in id_cache:
                    collector = _HtmlIdCollector()
                    collector.feed(logical_target.read_text(encoding='utf-8'))
                    id_cache[cache_key] = collector.ids
                if frag not in id_cache[cache_key]:
                    raise ValueError(
                        'Broken resume anchor in index.html: ' + decoded
                        + ' (anchor #' + frag + ' not found in ' + str(logical_target) + ')'
                    )


def _committed_receipt_is_intact(root, plan, committed, expected_checkpoint_sha=None):
    """Verify every artifact, feedback, question ref, dependency, nav hash, and link before reusing a committed receipt."""
    if (not isinstance(committed, dict) or committed.get('run') != plan.get('run')
            or committed.get('errors') or not committed.get('checkpoint_committed')):
        return False
    committed_cp = committed['checkpoint_committed']
    if expected_checkpoint_sha is not None and committed_cp != expected_checkpoint_sha:
        return False
    if records.read_record(root, 'current.md')['sha256'] != committed_cp:
        return False
    if plan.get('has_manifest', True):
        if records.read_record(root, 'materials.json')['sha256'] != committed.get('registry_sha256'):
            return False
    for item in [*(committed.get('materials_checked') or []), *(committed.get('artifacts_checked') or [])]:
        item_path = item.get('path')
        item_sha = item.get('sha256')
        if not isinstance(item_path, str) or not isinstance(item_sha, str):
            return False
        p = Path(item_path) if Path(item_path).is_absolute() else root / item_path
        if not p.is_file() or files.sha_file(p) != item_sha:
            return False
    for ref in plan.get('question_refs', []):
        _, target = records.target_path(root, ref['path'])
        if not target.is_file() or files.sha_file(target) != ref['sha256']:
            return False
    deps = [*(plan.get('dependencies') or []),
            *(s for e in (committed.get('artifacts_checked') or []) for s in (e.get('sources') or []))]
    for source in deps:
        p = files.plain_path(source['path'])
        if not p.is_file() or files.sha_file(p) != source['sha256']:
            return False
    index_keys = files.INDEX_PATHS if plan.get('has_manifest', True) else ('index.md', 'index.html')
    expected_indexes = committed.get('published_indexes') or plan.get('index_before') or {}
    for req in index_keys:
        if not (root / req).is_file():
            return False
        if expected_indexes.get(req) and records.digest(state_bytes(root / req)) != expected_indexes.get(req):
            return False
    portal_path = Path(plan['course_home']) / PORTAL
    if not portal_path.is_file():
        return False
    expected_portal_sha = (committed.get('published_portal') or {}).get('sha256') or plan.get('portal_before')
    if expected_portal_sha and records.digest(state_bytes(portal_path)) != expected_portal_sha:
        return False
    try:
        link_base = Path(plan['root_entry']) if plan.get('root_entry') and files.beneath(Path(plan['root_entry']), Path(plan['course_home'])) else root
        verified_index = verify_portal_links(portal_path, root, plan)
        _verify_index_html_links((root / 'index.html').read_text(encoding='utf-8'), verified_index, root, committed, link_base)
    except (OSError, ValueError):
        return False
    return True


def _historical_run_receipt_is_intact(root, plan, run_receipt, current_public_receipt, expected_checkpoint_sha=None):
    """Verify a previously committed run after a newer run superseded delivery.json (and possibly current.md)."""
    if (not isinstance(run_receipt, dict) or run_receipt.get('run') != plan.get('run')
            or run_receipt.get('errors')
            or not _has_newer_receipt(current_public_receipt, run_receipt)):
        return False
    committed_cp = run_receipt.get('checkpoint_committed')
    if not committed_cp:
        return False
    if expected_checkpoint_sha is not None and committed_cp != expected_checkpoint_sha:
        return False
    cur_cp = records.read_record(root, 'current.md')
    if cur_cp['sha256'] == 'absent':
        return False
    for item in [*(run_receipt.get('materials_checked') or []), *(run_receipt.get('artifacts_checked') or [])]:
        if item.get('kind') == 'checkpoint':
            continue
        item_path = item.get('path')
        item_sha = item.get('sha256')
        if not isinstance(item_path, str) or not isinstance(item_sha, str):
            return False
        p = Path(item_path) if Path(item_path).is_absolute() else root / item_path
        if not p.is_file() or files.sha_file(p) != item_sha:
            return False
    for ref in plan.get('question_refs', []):
        _, target = records.target_path(root, ref['path'])
        if not target.is_file() or files.sha_file(target) != ref['sha256']:
            return False
    deps = [*(plan.get('dependencies') or []),
            *(s for e in (run_receipt.get('artifacts_checked') or []) for s in (e.get('sources') or []))]
    for source in deps:
        p = files.plain_path(source['path'])
        if not p.is_file() or files.sha_file(p) != source['sha256']:
            return False
    return True


def _reconcile_committed_metadata(root, path, plan, committed, update_nav=True):
    """Repair runs/<run>.json, artifacts.json, and optionally published.json after a crash right after publish_receipt."""
    run = committed.get('run')
    if not run:
        return
    index_keys = files.INDEX_PATHS if plan.get('has_manifest', True) else ('index.md', 'index.html')
    committed_indexes = committed.get('published_indexes') or {
        req: records.digest(state_bytes(root / req)) for req in index_keys if (root / req).is_file()
    }
    portal_info = committed.get('published_portal') or {}
    portal_target = Path(portal_info['path']) if portal_info.get('path') else (Path(plan['course_home']) / PORTAL)
    portal_sha = portal_info.get('sha256') or (records.digest(state_bytes(portal_target)) if portal_target.is_file() else None)
    cur_seq = int(committed.get('run_seq') or plan.get('seq') or 0)
    with records.course_lock(root):
        current_plan = json.loads(path.read_text(encoding='utf-8'))
        prior_path = metadata(root) / 'artifacts.json'
        prior = json.loads(prior_path.read_text(encoding='utf-8')) if prior_path.exists() else {}
        artifacts_dirty = False
        for item in committed.get('artifacts_checked') or []:
            prev = prior.get(item['path'])
            prev_run = prev.get('run') if isinstance(prev, dict) else None
            prev_seq = _artifact_run_seq(root, prev)
            if prev_run and prev_run != run and prev_seq > cur_seq:
                continue
            desired = dict(item, run=run, run_seq=cur_seq)
            if prev != desired:
                prior[item['path']] = desired
                artifacts_dirty = True
        if artifacts_dirty:
            save_json(prior_path, prior)
        plan_dirty = False
        cp_sha = committed.get('checkpoint_committed')
        if cp_sha:
            if current_plan.get('checkpoint_committed') != cp_sha:
                current_plan['checkpoint_committed'] = cp_sha
                plan_dirty = True
            for spec in current_plan.get('expected', []):
                if spec.get('kind') == 'checkpoint' and spec.get('before') != cp_sha:
                    spec['before'] = cp_sha
                    plan_dirty = True
        if committed_indexes and current_plan.get('index_before') != committed_indexes:
            current_plan['index_before'] = dict(committed_indexes)
            plan_dirty = True
        if portal_sha is not None and current_plan.get('portal_before') != portal_sha:
            current_plan['portal_before'] = portal_sha
            plan_dirty = True
        if current_plan.get('status') != committed.get('status'):
            current_plan['status'] = committed.get('status')
            plan_dirty = True
        if current_plan.get('last_check') != committed:
            current_plan['last_check'] = committed
            plan_dirty = True
        if plan_dirty:
            save_json(path, current_plan)
        if update_nav and (committed_indexes or portal_sha is not None):
            _record_published_nav_locked(root, run, index_digests=committed_indexes,
                                         portal_path=portal_target, portal_sha=portal_sha)


def _parse_receipt_dict(raw):
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        return {}


def _has_newer_receipt(existing, report):
    return bool(
        existing.get('run')
        and existing.get('run') != report.get('run')
        and int(existing.get('run_seq') or 0) > int(report.get('run_seq') or 0)
    )


def _artifact_run_seq(root, entry):
    if not isinstance(entry, dict):
        return 0
    if entry.get('run_seq') is not None:
        try:
            return int(entry['run_seq'])
        except (TypeError, ValueError):
            pass
    prev_run = entry.get('run')
    if isinstance(prev_run, str) and prev_run:
        try:
            prev_plan = json.loads(private_path(root, prev_run).read_text(encoding='utf-8'))
            return int(prev_plan.get('seq') or 0)
        except (OSError, ValueError):
            return 0
    return 0


def _publish_or_preserve_failure(root, path, plan, report):
    """Record per-run failure in runs/<run>.json; never overwrite a newer course receipt."""
    publish_receipt(root, report)
    with records.course_lock(root):
        current_plan = json.loads(path.read_text(encoding='utf-8'))
        current_plan['status'] = report['status']
        current_plan['last_check'] = report
        save_json(path, current_plan)


def finish_course(root, run, checkpoint_draft=None):
    root = files.resolve_record_root(root)
    draft_sha = None
    path = private_path(root, run)
    plan_for_check = json.loads(path.read_text(encoding='utf-8'))
    old_receipt = records.read_record(root, 'delivery.json')['content']
    committed = _parse_receipt_dict(old_receipt)
    run_receipt = _read_run_receipt(root, run)
    if not run_receipt and committed.get('run') == run:
        run_receipt = committed
    already_committed_cp = False
    if checkpoint_draft is None:
        if _committed_receipt_is_intact(root, plan_for_check, committed):
            _reconcile_committed_metadata(root, path, plan_for_check, committed)
            return committed
        if _historical_run_receipt_is_intact(root, plan_for_check, run_receipt, committed):
            _reconcile_committed_metadata(root, path, plan_for_check, run_receipt, update_nav=False)
            cur_cp_sha = records.read_record(root, 'current.md')['sha256']
            return dict(
                run_receipt,
                course_receipt_preserved=True,
                historical_commit=True,
                current_course_run=committed.get('run'),
                checkpoint_superseded=(cur_cp_sha != run_receipt.get('checkpoint_committed')),
            )
        report = verify_course(root, run)
    else:
        plan = plan_for_check
        if (plan['activity'] != 'feedback' or not isinstance(checkpoint_draft, str)
                or not checkpoint_draft.strip()
                or plan.get('keep_checkpoint')
                or not any(e['kind'] == 'checkpoint' for e in plan['expected'])):
            raise ValueError('A nonempty checkpoint draft is only supported for a feedback run with current.md (and keep_checkpoint=false)')
        stripped_draft = re.sub(r'<!--.*?-->', '', checkpoint_draft, flags=re.DOTALL)
        if exam_provenance.is_placeholder_text(stripped_draft) or not exam_provenance.has_markdown_substance(checkpoint_draft):
            raise ValueError('Placeholder checkpoint draft is not a valid delivery: current.md')
        draft_sha = records.digest(checkpoint_draft.encode('utf-8'))
        prior_cp_sha = plan.get('checkpoint_committed')
        if not prior_cp_sha and run_receipt.get('run') == run and not run_receipt.get('errors'):
            prior_cp_sha = run_receipt.get('checkpoint_committed')
        if prior_cp_sha:
            if draft_sha != prior_cp_sha:
                raise ValueError(
                    'This feedback run already committed its checkpoint draft; '
                    're-running a completed run can only re-verify the original delivery (start a new run for a different checkpoint)'
                )
            already_committed_cp = True
        if _committed_receipt_is_intact(root, plan, committed, expected_checkpoint_sha=draft_sha):
            _reconcile_committed_metadata(root, path, plan, committed)
            return committed
        if _historical_run_receipt_is_intact(root, plan, run_receipt, committed, expected_checkpoint_sha=draft_sha):
            _reconcile_committed_metadata(root, path, plan, run_receipt, update_nav=False)
            cur_cp_sha = records.read_record(root, 'current.md')['sha256']
            return dict(
                run_receipt,
                course_receipt_preserved=True,
                historical_commit=True,
                current_course_run=committed.get('run'),
                checkpoint_superseded=(cur_cp_sha != run_receipt.get('checkpoint_committed')),
            )
        report = _verify_course(root, run, checkpoint_draft=checkpoint_draft)
        if report['errors']:
            report['checkpoint_deferred'] = True
    if report['errors']:
        _publish_or_preserve_failure(root, path, plan_for_check, report)
        return report
    plan = json.loads(path.read_text(encoding='utf-8'))
    has_manifest = plan.get('has_manifest', True)
    link_base = Path(plan['root_entry']) if plan.get('root_entry') and files.beneath(Path(plan['root_entry']), Path(plan['course_home'])) else root
    index_keys = files.INDEX_PATHS if has_manifest else ('index.md', 'index.html')
    gen_digests = {}
    portal = None
    portal_sha = None
    try:
        plan = _rebase_verified_nav(root, path, plan, index_keys, include_portal=True)
        if has_manifest:
            build_kwargs = {'link_base': link_base}
            if _is_external_materials(plan):
                build_kwargs['course_home'] = Path(plan['course_home'])
            idx_res = files.build_indexes(root, report['registry_sha256'], plan['index_before'], **build_kwargs)
        else:
            idx_res = files.build_legacy_indexes(root, plan['course_id'], plan['index_before'], link_base=link_base)
        gen_digests = idx_res.get('digests') or {p: records.digest(state_bytes(root / p)) for p in index_keys}
        with records.course_lock(root):
            _record_published_nav_locked(root, run, index_digests=gen_digests)
            plan['index_before'] = dict(gen_digests)
            save_json(path, plan)
        portal = publish_portal(plan, root)
        portal_sha = _recorded_portal_sha(root, portal) or records.digest(state_bytes(portal))
        with records.course_lock(root):
            plan['portal_before'] = portal_sha
            save_json(path, plan)
        # Actual generated indexes must contain the current relevant material/artifact links.
        index = (root / 'index.html').read_text(encoding='utf-8')
        verified_index = verify_portal_links(portal, root, plan)
        _verify_index_html_links(index, verified_index, root, report, link_base)
        for required in index_keys:
            if not (root / required).is_file() or (root / required).stat().st_size == 0:
                raise ValueError('Missing visible course navigation: ' + required)
        if has_manifest:
            index_md_text = (root / 'index.md').read_text(encoding='utf-8')
            if _is_external_materials(plan):
                if str(Path(plan['materials_root'])) not in index_md_text:
                    raise ValueError('External read-only material source notice was not actually published')
            elif report['inbox'] not in index_md_text:
                raise ValueError('Future material inbox was not actually published')
        report['index'] = str(verified_index)
        report['portal'] = str(portal)
    except (OSError, ValueError) as exc:
        report['status'] = 'incomplete'
        report['errors'].append(str(exc))
        if isinstance(exc, records.StaleVersionError):
            report['retryable_conflict'] = True
    staged_updates = []
    if checkpoint_draft is not None and not already_committed_cp and not report['errors']:
        try:
            draft_args = {'link_base': link_base, 'checkpoint': checkpoint_draft, 'prepare_only': True}
            if has_manifest:
                if _is_external_materials(plan):
                    draft_args['course_home'] = Path(plan['course_home'])
                staged_updates = files.build_indexes(root, report['registry_sha256'], plan['index_before'], **draft_args)
            else:
                staged_updates = files.build_legacy_indexes(root, plan['course_id'], plan['index_before'], **draft_args)
            staged_index = next((u['content'] for u in staged_updates if u['path'] == 'index.html'), None)
            if staged_index is not None:
                _verify_index_html_links(staged_index, verified_index, root, report, link_base)
            checkpoint_item = next(item for item in report['artifacts_checked'] if item['kind'] == 'checkpoint')
            staged_updates.append({'path': 'current.md', 'expected': checkpoint_item['sha256'], 'content': checkpoint_draft})
        except (OSError, ValueError) as exc:
            report['errors'].append(str(exc))
            report['status'] = 'incomplete'
            report['checkpoint_deferred'] = True
            staged_updates = []
    commit_preconditions = []
    with records.course_lock(root):
        records.check_pending(root)
        current_plan = json.loads(path.read_text(encoding='utf-8'))
        if has_manifest:
            current_registry = records.read_record(root, 'materials.json')
            if current_registry['sha256'] != report['registry_sha256']:
                report['errors'].append(
                    'Material registry changed during final publication (stale index/receipt); re-run finish to rebuild indexes and re-verify'
                )
                report['status'] = 'incomplete'
                report['retryable_conflict'] = True
            else:
                commit_preconditions.append({'path': 'materials.json', 'expected': current_registry['sha256']})
        if not report['errors']:
            for idx_path in index_keys:
                if records.digest(state_bytes(root / idx_path)) != plan['index_before'].get(idx_path):
                    report['errors'].append(
                        'Published navigation index changed during final publication (' + idx_path + '); re-run finish to rebuild and re-verify'
                    )
                    report['status'] = 'incomplete'
                    report['retryable_conflict'] = True
                else:
                    commit_preconditions.append({'path': idx_path, 'expected': plan['index_before'][idx_path]})
            portal_path = Path(plan['course_home']) / PORTAL
            if records.digest(state_bytes(portal_path)) != plan['portal_before']:
                report['errors'].append('Course portal changed during final publication; re-run finish to re-verify')
                report['status'] = 'incomplete'
                report['retryable_conflict'] = True
        # Recheck relevant source bytes and artifacts after publication. No unrelated hashes.
        for item in [*report['materials_checked'], *report['artifacts_checked']]:
            p = Path(item['path']) if Path(item['path']).is_absolute() else root / item['path']
            if not p.is_file() or files.sha_file(p) != item['sha256']:
                report['errors'].append('Delivery changed during final publication: ' + str(p))
                report['status'] = 'incomplete'
                report['retryable_conflict'] = True
            elif not Path(item['path']).is_absolute():
                commit_preconditions.append({'path': item['path'], 'expected': item['sha256']})
        dependencies = [*plan['dependencies'], *[s for e in report['artifacts_checked'] for s in e['sources']]]
        for source in dependencies:
            p = files.plain_path(source['path'])
            if not p.is_file() or files.sha_file(p) != source['sha256']:
                report['errors'].append('Dependency changed during final publication: ' + str(p))
                report['status'] = 'incomplete'
                report['retryable_conflict'] = True
        for ref in plan.get('question_refs', []):
            _, target = records.target_path(root, ref['path'])
            if not target.is_file() or files.sha_file(target) != ref['sha256']:
                report['errors'].append('Referenced question changed during final publication: ' + ref['path'])
                report['status'] = 'incomplete'
                report['retryable_conflict'] = True
            else:
                commit_preconditions.append({'path': ref['path'], 'expected': ref['sha256']})
        current_plan['status'] = report['status'];current_plan['last_check'] = report
        save_json(path, current_plan)
    original_checkpoint_sha = None
    final_index_digests = (
        {u['path']: records.digest(u['content'].encode('utf-8')) for u in staged_updates if u['path'] in index_keys}
        if staged_updates else dict(gen_digests)
    )
    portal_target = portal or (Path(plan['course_home']) / PORTAL)
    final_portal_sha = portal_sha or _recorded_portal_sha(root, portal_target)
    if not report['errors']:
        report['published_indexes'] = dict(final_index_digests)
        if final_portal_sha is not None:
            report['published_portal'] = {'path': str(portal_target), 'sha256': final_portal_sha}
    try:
        if staged_updates and not report['errors']:
            original_checkpoint_sha = checkpoint_item['sha256']
            checkpoint_item['sha256'] = draft_sha
            report['checkpoint_committed'] = draft_sha
            publish_receipt(root, report, preconditions=commit_preconditions, updates_before_receipt=staged_updates)
        else:
            if checkpoint_draft is not None and report['errors']:
                report['checkpoint_deferred'] = True
            if report['errors']:
                _publish_or_preserve_failure(root, path, plan, report)
            else:
                publish_receipt(root, report, preconditions=commit_preconditions)
    except records.StaleVersionError as exc:
        if original_checkpoint_sha is not None:
            checkpoint_item['sha256'] = original_checkpoint_sha
            report.pop('checkpoint_committed', None)
            report['checkpoint_deferred'] = True
        report.pop('published_indexes', None)
        report.pop('published_portal', None)
        msg = str(exc)
        report['errors'].append(
            'Concurrent update before receipt publication (' + msg + '); re-run finish to rebuild/re-verify'
        )
        report['status'] = 'incomplete'
        report['retryable_conflict'] = True
        _publish_or_preserve_failure(root, path, plan, report)
        return report
    if not report['errors']:
        with records.course_lock(root):
            current_plan = json.loads(path.read_text(encoding='utf-8'))
            prior_path = metadata(root) / 'artifacts.json'
            prior = json.loads(prior_path.read_text()) if prior_path.exists() else {}
            cur_seq = int(report.get('run_seq') or 0)
            preserved_artifacts = []
            for item in report['artifacts_checked']:
                prev = prior.get(item['path'])
                prev_run = prev.get('run') if isinstance(prev, dict) else None
                prev_seq = _artifact_run_seq(root, prev)
                if prev_run and prev_run != run and prev_seq > cur_seq:
                    preserved_artifacts.append(item['path'])
                    continue
                prior[item['path']] = dict(item, run=run, run_seq=cur_seq)
            if preserved_artifacts:
                report['artifact_ownership_preserved'] = preserved_artifacts
            save_json(prior_path, prior)
            if report.get('checkpoint_committed'):
                current_plan['checkpoint_committed'] = report['checkpoint_committed']
                for spec in current_plan.get('expected', []):
                    if spec.get('kind') == 'checkpoint':
                        spec['before'] = report['checkpoint_committed']
            current_plan['index_before'] = dict(final_index_digests)
            if final_portal_sha is not None:
                current_plan['portal_before'] = final_portal_sha
            current_plan['last_check'] = report
            save_json(path, current_plan)
            _record_published_nav_locked(root, run, index_digests=final_index_digests,
                                         portal_path=portal_target, portal_sha=final_portal_sha)
    return report


def publish_receipt(root, report, preconditions=None, updates_before_receipt=()):
    # A small visible receipt is derived from the actual checker report, never a hand-ticked checklist.
    heading = '本次交付已核对' if not report['errors'] else '本次交付尚未完成'
    text = '# ' + heading + '\n\n任务：' + report['activity'] + '\n\n'
    text += '本批原资料核对：' + str(report['checked_supplied_files']) + ' 份；产出核对：' + str(len(report['artifacts_checked'])) + ' 份。\n\n'
    if report.get('archive_status') == 'completed':
        text += '资料归档：已完成（实际移动 ' + str(report.get('moved_count', 0)) + ' 份）。\n\n'
    elif report.get('archive_status') == 'incomplete':
        text += '资料归档：尚未完成。\n\n'
    handoffs = report.get('required_handoffs') or []
    exam_mats = [m['id'] + '@' + m['sha256'][:8] for h in handoffs if h.get('module') == 'exam-analysis' for m in h.get('materials', [])]
    if report.get('analysis_handoff') == 'pending_update':
        text += '考试分析交接：待更新（涉及资料：' + (', '.join(exam_mats) or '本批习题/试卷') + '；请交 exam-analysis 更新 exam/brief.md 与内部依据）。\n\n'
    elif report.get('analysis_handoff') == 'completed':
        text += '考试分析交接：已更新并覆盖本批资料（' + (', '.join(exam_mats) or '本批习题/试卷') + '）。\n\n'
    qrefs = [r for r in report.get('question_refs_checked', []) if not r['path'].startswith('questions/solutions/')]
    matched_qrefs = [r for r in qrefs if not r.get('legacy_quiz_version') and not r.get('unverified_quiz_version')]
    legacy_qrefs = [r for r in qrefs if r.get('legacy_quiz_version')]
    unverified_qrefs = [r for r in qrefs if r.get('unverified_quiz_version')]
    if matched_qrefs:
        text += '批改引用题目：' + ', '.join(
            r['id'] + ' (' + r['path'] + (', quiz_version=' + r['quiz_version'] if r.get('quiz_version') else '') + ')'
            for r in matched_qrefs
        ) + '\n\n'
    if legacy_qrefs:
        text += '旧版测验待核对记录：' + ', '.join(
            r['id'] + ' (反馈 quiz_version=' + r['legacy_quiz_version'] + '；当前 ' + r['path']
            + (' 为 ' + r['quiz_version'] if r.get('quiz_version') else '') + '，未归入新版题目)'
            for r in legacy_qrefs
        ) + '\n\n'
    if unverified_qrefs:
        text += '待核对测验版本记录：' + ', '.join(
            r['id'] + ' (反馈缺少可读 quiz_version；当前 ' + r['path']
            + (' 为 ' + r['quiz_version'] if r.get('quiz_version') else '') + '，已保留原作答，未归入新版题目)'
            for r in unverified_qrefs
        ) + '\n\n'
    if report.get('external_materials'):
        text += '资料模式：外部只读资料来源（' + str(report.get('materials_root') or '') + '；试跑/引用目录不引导写入原课程 inbox）。\n\n'
    elif report.get('inbox'):
        text += '以后新资料放入：' + report['inbox'] + '\n\n'
    else:
        text += '资料模式：沿用既有课程只读来源（未建资料清单）。\n\n'
    for item in report['artifacts_checked']:
        if item['kind'] != 'solution' and item['kind'] != 'analysis_detail':
            text += '- [' + item['path'] + '](' + quote(item['path'], safe='/') + ')\n'
    if report.get('checkpoint_deferred'):
        text += '\n本轮反馈未完整核验，续学断点草稿未提交。\n'
    for error in report['errors']:
        text += '\n未完成：' + error + '\n'
    for item in report['pending']:
        text += '\n待确认：' + item['id'] + ' ' + item['reason'] + '\n'
    receipt_rel = _run_receipt_rel(report.get('run')) if not report.get('errors') else None
    read_paths = ['delivery.md', 'delivery.json'] + ([receipt_rel] if receipt_rel else [])
    for attempt in range(8):
        snapshot = records.read_records(root, read_paths)
        by_path = {r['path']: r for r in snapshot['records']}
        existing = _parse_receipt_dict(by_path['delivery.json']['content'])
        report_json = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
        run_receipt_updates = (
            [{'path': receipt_rel, 'expected': by_path[receipt_rel]['sha256'], 'content': report_json}]
            if receipt_rel else []
        )
        if _has_newer_receipt(existing, report):
            report['course_receipt_preserved'] = True
            if updates_before_receipt and not report.get('errors'):
                raise records.StaleVersionError(
                    'A newer course run (' + str(existing.get('run')) + ') already published a receipt; '
                    'stale run cannot commit checkpoint_draft to current.md'
                )
            if run_receipt_updates and not report.get('errors'):
                # Persist per-run receipt atomically with preconditions without touching newer delivery.json/md.
                preserved_json = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
                run_receipt_updates[0]['content'] = preserved_json
                try:
                    records.write_bundle(root, 'main', run_receipt_updates, preconditions=preconditions)
                except records.StaleVersionError as exc:
                    if receipt_rel in str(exc) and attempt < 7:
                        continue
                    raise
            elif preconditions and not report.get('errors'):
                pre_checks = records.bundle_preconditions(root, preconditions)
                with records.course_lock(root):
                    records.check_pending(root)
                    for check in pre_checks:
                        _, target = records.target_path(root, check['path'])
                        previous = target.read_bytes() if target.exists() else None
                        if records.digest(previous) != check['expected']:
                            raise records.StaleVersionError('Stale precondition version at ' + check['path'] + '; re-read and retry')
            return {'preserved': True, 'existing_run': existing.get('run')}
        updates = [
            {'path': 'delivery.md', 'expected': by_path['delivery.md']['sha256'], 'content': text},
            {'path': 'delivery.json', 'expected': by_path['delivery.json']['sha256'], 'content': report_json},
            *run_receipt_updates,
        ]
        try:
            records.write_bundle(root, 'main', [*updates_before_receipt, *updates], preconditions=preconditions)
            return {'preserved': False}
        except records.StaleVersionError as exc:
            msg = str(exc)
            if (('Stale bundle version at delivery.json' in msg
                 or 'Stale bundle version at delivery.md' in msg
                 or (receipt_rel and receipt_rel in msg)) and attempt < 7):
                continue
            raise


def _list_relative_files(base_dir, rel_prefix='', suffixes=None, skip_names=(), warnings=None):
    if base_dir.is_symlink():
        if warnings is not None:
            warnings.append('Skipped symlink directory: ' + (rel_prefix or str(base_dir)))
        return []
    if not base_dir.is_dir():
        return []
    found = []
    for current, dirs, names in os.walk(base_dir, followlinks=False):
        cur = Path(current)
        kept_dirs = []
        for d in sorted(dirs):
            if d.startswith('.'):
                continue
            dp = cur / d
            if dp.is_symlink():
                if warnings is not None:
                    warnings.append('Skipped symlink directory: ' + dp.relative_to(base_dir).as_posix())
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs
        for name in sorted(names):
            if name.startswith('.') or name in skip_names:
                continue
            fp = cur / name
            if fp.is_symlink():
                if warnings is not None:
                    warnings.append('Skipped symlink file: ' + fp.relative_to(base_dir).as_posix())
                continue
            if not fp.is_file():
                continue
            if suffixes and fp.suffix.lower() not in suffixes:
                continue
            rel = fp.relative_to(base_dir).as_posix()
            found.append((rel_prefix + '/' + rel) if rel_prefix else rel)
    return found


def _extract_teaching_constraints(text):
    """Extract pinned executable teaching constraints from current.md (read-only, best-effort).

    Ignores fenced code blocks, accepts only Markdown list items under the constraints heading
    (and optional nested subheadings), and stops once ordinary non-list checkpoint prose begins.
    """
    if not isinstance(text, str) or not text.strip():
        return []
    in_section = False
    section_level = 0
    fence_char = None
    fence_len = 0
    items = []
    heading_re = re.compile(r'^(#{1,3})\s*(?:当前生效讲法约束|生效讲法约束|Active Teaching Constraints)\b', re.IGNORECASE)
    any_heading_re = re.compile(r'^(#{1,6})\s+\S')
    list_item_re = re.compile(r'^(?:[-*+]|\d+[.)])\s+(.+)$')
    fence_re = re.compile(r'^(`{3,}|~{3,})')
    for raw_line in text.splitlines():
        line = raw_line.strip()
        fm = fence_re.match(line)
        if fm:
            marker = fm.group(1)
            if fence_char is None:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and line.strip(marker[0]) == '':
                fence_char, fence_len = None, 0
            continue
        if fence_char is not None:
            continue
        if not in_section:
            m = heading_re.match(line)
            if m:
                in_section = True
                section_level = len(m.group(1))
            continue
        hm = any_heading_re.match(line)
        if hm:
            if len(hm.group(1)) <= section_level:
                break
            continue
        if not line:
            continue
        lm = list_item_re.match(line)
        if lm:
            cleaned = lm.group(1).strip()
            if cleaned:
                items.append(cleaned)
            if len(items) >= 8:
                break
            continue
        if not items and (line.startswith('>') or line.startswith('<!--')):
            continue
        break
    return items


def _build_recovery_spec(kind, script_name, argv_tail, decision):
    script_path = str(Path(__file__).resolve().with_name(script_name))
    argv = ['python3', script_path, *argv_tail, '--decision', decision]
    return {
        'kind': kind,
        'decision': decision,
        'script': script_path,
        'argv': argv,
        'command': ' '.join(shlex.quote(arg) for arg in argv),
    }


def course_status(root_arg):
    """Return a lightweight, strictly read-only course status snapshot without scanning or hashing raw materials."""
    root = files.resolve_record_root(root_arg)
    if not root.is_dir():
        raise ValueError('Course root does not exist: ' + str(root))
    records.check_visible_root(root)

    warnings = []
    recovery_actions = []
    recovery_specs = []

    record_pending = None
    rec_journal = root / records.PENDING
    if rec_journal.is_symlink():
        record_pending = {'present': True, 'symlink': True}
        warnings.append('Pending record journal is a symlink: ' + str(rec_journal))
        recovery_actions.append('Inspect symlinked pending record journal before writing shared records: ' + str(rec_journal))
    elif rec_journal.exists():
        try:
            jdata = json.loads(rec_journal.read_text(encoding='utf-8'))
            owner, validated = records.validate_pending_journal(root, jdata, rec_journal)
            jpaths = [item['path'] for item in validated['updates']]
            allowed_decisions = ['abort'] if validated['decision'] == 'abort' else ['finish', 'abort']
            rec_cmds = [
                _build_recovery_spec('record_bundle', 'course_records.py', ['recover', '--root', str(root), '--role', owner], dec)
                for dec in allowed_decisions
            ]
            record_pending = {
                'present': True,
                'owner': owner,
                'version': validated['version'],
                'decision': validated['decision'],
                'allowed_decisions': allowed_decisions,
                'paths': jpaths,
                'corrupted': False,
                'recovery_commands': rec_cmds,
            }
            recovery_specs.extend(rec_cmds)
            recovery_actions.extend(cmd['command'] for cmd in rec_cmds)
        except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
            record_pending = {'present': True, 'corrupted': True, 'error': str(exc)}
            warnings.append('Pending record journal is unreadable or invalid: ' + str(exc))
            recovery_actions.append(
                'Preserve and inspect corrupted pending record journal before shared operations (do not delete the marker): ' + str(rec_journal)
            )

    move_pending = None
    mv_journal = root / files.MOVE_PENDING
    if mv_journal.is_symlink():
        move_pending = {'present': True, 'symlink': True}
        warnings.append('Pending move journal is a symlink: ' + str(mv_journal))
        recovery_actions.append('Inspect symlinked pending move journal before shared operations: ' + str(mv_journal))
    elif mv_journal.exists():
        try:
            mdata = json.loads(mv_journal.read_text(encoding='utf-8'))
            validated_move = files.validate_pending_move(root, mdata)
            mv_cmds = [
                _build_recovery_spec('material_move', 'course_files.py', ['move-recover', '--root', str(root)], dec)
                for dec in ('finish', 'abort')
            ]
            move_pending = {
                'present': True,
                'schema_version': validated_move['schema_version'],
                'stage': validated_move['stage'],
                'target_path': validated_move['target_path'],
                'source_paths': validated_move['source_paths'],
                'allowed_decisions': ['finish', 'abort'],
                'corrupted': False,
                'recovery_commands': mv_cmds,
            }
            recovery_specs.extend(mv_cmds)
            recovery_actions.extend(cmd['command'] for cmd in mv_cmds)
        except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
            move_pending = {'present': True, 'corrupted': True, 'error': str(exc)}
            warnings.append('Pending move journal is unreadable, invalid, or conflicts with materials.json: ' + str(exc))
            recovery_actions.append(
                'Preserve and inspect pending move journal before shared operations (do not delete the marker): ' + str(mv_journal)
            )

    blocked = bool(record_pending or move_pending)

    core_files = {}
    current_text = None
    for rel in ('course.md', 'study-plan.md', 'current.md', 'materials.md', 'course-map.md', 'index.html'):
        try:
            _, target = records.target_path(root, rel)
            raw = state_bytes(target)
            core_files[rel] = {'exists': raw is not None, 'sha256': records.digest(raw)}
            if rel == 'current.md' and raw is not None:
                try:
                    current_text = raw.decode('utf-8')
                except UnicodeError as exc:
                    warnings.append('Unreadable UTF-8 in current.md: ' + str(exc))
        except (OSError, ValueError) as exc:
            core_files[rel] = {'exists': False, 'sha256': 'absent'}
            warnings.append('Core file check failed for ' + rel + ': ' + str(exc))
    active_teaching_constraints = _extract_teaching_constraints(files.active_checkpoint(current_text))
    study_cues = files.extract_study_cues(root, checkpoint=current_text)
    resume_check = files._extract_resume_summary(root, checkpoint=current_text)
    broken_resume_anchors = list((resume_check or {}).get('broken_anchors') or [])
    for ba in broken_resume_anchors:
        warnings.append(
            'Broken resume anchor in current.md: ' + ba['href']
            + ' (anchor #' + ba['fragment'] + ' not found in ' + ba['path'] + ')'
        )

    manifest_path = root / 'materials.json'
    has_manifest = False
    manifest_valid = False
    manifest_sha256 = 'absent'
    course_id = None
    materials_root = None
    materials_access = None
    external_readonly_materials = False
    entry_count = 0
    unclassified_ids = []
    unmapped_chapter_ids = []
    inbox = None
    exam_entries = []

    if manifest_path.is_symlink():
        warnings.append('materials.json cannot be a symlink')
    elif manifest_path.is_file():
        has_manifest = True
        try:
            manifest_raw = manifest_path.read_bytes()
            manifest_sha256 = records.digest(manifest_raw)
            reg = json.loads(manifest_raw.decode('utf-8'))
            files.validate_registry(reg)
            manifest_valid = True
            course_id = reg['course_id']
            materials_root = reg['materials_root']
            external_readonly_materials = files.is_readonly_materials(reg, record_root=root)
            materials_access = 'read_only' if external_readonly_materials else 'writable'
            entries = reg['entries']
            entry_count = len(entries)
            unclassified_ids = [e['id'] for e in entries if e.get('category') == 'unclassified']
            unmapped_chapter_ids = [e['id'] for e in entries if not e.get('chapters')]
            exam_entries = [e for e in entries if e.get('category') in {'exams', 'exercises', 'solutions'}]
            if not external_readonly_materials:
                try:
                    mat_root_path = files.plain_path(materials_root)
                    inbox_dir = mat_root_path / 'inbox'
                    inbox_files = _list_relative_files(
                        inbox_dir, skip_names={'AGENTS.md', 'PROJECT.md', PORTAL}, warnings=warnings
                    )
                    inbox = {
                        'path': str(inbox_dir),
                        'exists': inbox_dir.is_dir() and not inbox_dir.is_symlink(),
                        'file_count': len(inbox_files),
                        'files': inbox_files,
                    }
                except ValueError as exc:
                    warnings.append('Invalid registered materials_root: ' + str(exc))
        except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
            warnings.append('Unreadable or invalid materials.json: ' + str(exc))

    exam_dir = root / 'exam'
    brief_exists = False
    brief_has_substance = False
    brief_declared = {}
    brief_err = None
    detail_file_count = 0
    detail_declared = {}
    exam_conflicts = False

    if exam_dir.is_symlink():
        warnings.append('Output folders cannot be symlinks: exam')
        exam_conflicts = True
    elif exam_dir.is_dir():
        brief_path = exam_dir / 'brief.md'
        if brief_path.is_symlink():
            warnings.append('Exam analysis paths cannot traverse symlinks: exam/brief.md')
            exam_conflicts = True
        elif brief_path.is_file():
            brief_exists = True
            brief_declared, brief_has_substance, brief_err = exam_provenance.inspect_exam_file(brief_path)
            if brief_err:
                warnings.append(brief_err)
                exam_conflicts = True
        try:
            detail_files = _iter_exam_files(root, include_brief=False)
            detail_file_count = len(detail_files)
            for detail_path in detail_files:
                d_decl, d_sub, d_err = exam_provenance.inspect_exam_file(detail_path)
                if d_err:
                    warnings.append(d_err)
                    exam_conflicts = True
                    continue
                if d_sub:
                    try:
                        exam_provenance.merge_declared_map(detail_declared, d_decl, detail_path.name)
                    except ValueError as exc:
                        warnings.append(str(exc))
                        exam_conflicts = True
        except ValueError as exc:
            warnings.append(str(exc))
            exam_conflicts = True

    brief_uncovered_ids = [e['id'] for e in exam_entries if brief_declared.get(e['id']) != e['sha256']]
    detail_uncovered_ids = [e['id'] for e in exam_entries if detail_declared.get(e['id']) != e['sha256']]
    needs_analysis_update = bool(exam_entries) and (
        not brief_exists
        or not brief_has_substance
        or bool(brief_uncovered_ids)
        or bool(detail_uncovered_ids)
        or exam_conflicts
        or bool(brief_err)
    )
    exam_coverage = {
        'exam_material_count': len(exam_entries),
        'brief_exists': brief_exists,
        'brief_has_substance': brief_has_substance,
        'brief_uncovered_ids': brief_uncovered_ids,
        'detail_file_count': detail_file_count,
        'detail_uncovered_ids': detail_uncovered_ids,
        'needs_analysis_update': needs_analysis_update,
    }

    side_notes = _list_relative_files(root / 'side-notes', 'side-notes', suffixes={'.md'}, warnings=warnings)
    outputs = {
        'lessons': len(_list_relative_files(root / 'lessons', 'lessons', suffixes={'.md'}, warnings=warnings)),
        'notes_chapters': len(_list_relative_files(root / 'notes/chapters', 'notes/chapters', suffixes={'.html'}, warnings=warnings)),
        'notes_lessons': len(_list_relative_files(root / 'notes/lessons', 'notes/lessons', suffixes={'.html'}, warnings=warnings)),
        'quizzes': len(_list_relative_files(root / 'quizzes', 'quizzes', suffixes={'.html'}, warnings=warnings)),
        'prompts': len(_list_relative_files(root / 'questions/prompts', 'questions/prompts', suffixes={'.md'}, warnings=warnings)),
        'solutions': len(_list_relative_files(root / 'questions/solutions', 'questions/solutions', suffixes={'.md'}, warnings=warnings)),
        'practice': len(_list_relative_files(root / 'practice', 'practice', suffixes={'.md'}, warnings=warnings)),
        'reviews': len(_list_relative_files(root / 'reviews', 'reviews', suffixes={'.html'}, warnings=warnings)),
        'side_notes': len(side_notes),
    }

    last_delivery = None
    delivery_path = root / 'delivery.json'
    if delivery_path.is_symlink():
        warnings.append('delivery.json cannot be a symlink')
    elif delivery_path.is_file():
        try:
            ddata = json.loads(delivery_path.read_text(encoding='utf-8'))
            if not isinstance(ddata, dict):
                raise ValueError('expected a JSON object')
            for field in ('run', 'activity', 'status', 'checked_at', 'archive_status', 'analysis_handoff'):
                val = ddata.get(field)
                if val is not None and not isinstance(val, str):
                    raise ValueError(field + ' must be a string or null')
            raw_errors = ddata.get('errors')
            if raw_errors is not None and not isinstance(raw_errors, list):
                raise ValueError('errors must be a list')
            raw_pending = ddata.get('pending')
            if raw_pending is not None and not isinstance(raw_pending, list):
                raise ValueError('pending must be a list')
            raw_conflict = ddata.get('retryable_conflict')
            if raw_conflict is not None and not isinstance(raw_conflict, bool):
                raise ValueError('retryable_conflict must be a boolean')
            last_delivery = {
                'run': ddata.get('run'),
                'activity': ddata.get('activity'),
                'status': ddata.get('status'),
                'checked_at': ddata.get('checked_at'),
                'archive_status': ddata.get('archive_status'),
                'analysis_handoff': ddata.get('analysis_handoff'),
                'retryable_conflict': bool(raw_conflict),
                'error_count': len(raw_errors or []),
                'pending_count': len(raw_pending or []),
            }
        except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
            warnings.append('Unreadable or invalid delivery.json: ' + str(exc))

    suggested_actions = list(recovery_actions)
    deferred_notes = []
    try:
        artifact_path = files.plain_path(metadata(root) / 'artifacts.json')
        known = json.loads(artifact_path.read_text(encoding='utf-8')) if artifact_path.is_file() else {}
        # A successful receipt can precede the recoverable metadata update.
        if last_delivery and not last_delivery['error_count']:
            for item in ddata.get('artifacts_checked', []):
                if int(known.get(item['path'], {}).get('run_seq', 0)) <= int(ddata.get('run_seq', 0)):
                    known[item['path']] = item
        deferred_notes = _pending_lessons(root, known)
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
        warnings.append('Cannot verify deferred notes: ' + str(exc))
    if deferred_notes:
        suggested_actions.append('待补章笔记：' + '、'.join(deferred_notes))
    if inbox and inbox['file_count'] > 0:
        suggested_actions.append('Run begin(intake) to archive ' + str(inbox['file_count']) + ' file(s) waiting in inbox/')
    if needs_analysis_update:
        uncovered = sorted(set(brief_uncovered_ids) | set(detail_uncovered_ids))
        label = ', '.join(uncovered) if uncovered else 'registered exam/exercise/solution materials'
        suggested_actions.append('Run exam-analysis to update exam/brief.md and internal evidence for: ' + label)
    if side_notes:
        suggested_actions.append('Check side-notes/ (' + str(len(side_notes)) + ' file(s)) against current.md for unprocessed items')
    if broken_resume_anchors:
        suggested_actions.append(
            'Fix broken resume anchor(s) in current.md: ' + ', '.join(ba['href'] for ba in broken_resume_anchors)
        )
    if study_cues['unconfirmed_exam_dates']:
        suggested_actions.append(
            'Confirm or update tentative/backup exam date(s): '
            + ', '.join(
                e['date'] + (' (' + e['status'] + ')' if e.get('status') else '')
                for e in study_cues['unconfirmed_exam_dates']
            )
        )
    if last_delivery and last_delivery.get('status') == 'incomplete':
        suggested_actions.append('Inspect incomplete last delivery run: ' + str(last_delivery.get('run') or 'unknown'))

    return {
        'status': 'blocked' if blocked else 'ok',
        'read_only': True,
        'root': str(root),
        'is_existing_course': records.is_existing_course_root(root),
        'blocked': blocked,
        'pending_record_bundle': record_pending,
        'pending_move_recovery': move_pending,
        'recovery_actions': recovery_actions,
        'recovery_specs': recovery_specs,
        'has_manifest': has_manifest,
        'manifest_valid': manifest_valid,
        'manifest_sha256': manifest_sha256,
        'course_id': course_id,
        'materials_root': materials_root,
        'materials_access': materials_access,
        'external_readonly_materials': external_readonly_materials,
        'entry_count': entry_count,
        'unclassified_ids': unclassified_ids,
        'unmapped_chapter_ids': unmapped_chapter_ids,
        'inbox': inbox,
        'core_files': core_files,
        'current_sha256': core_files['current.md']['sha256'],
        'active_teaching_constraints': active_teaching_constraints,
        'deferred_notes': deferred_notes,
        'revisit_items': study_cues['revisit_items'],
        'exam_dates': study_cues['exam_dates'],
        'unconfirmed_exam_dates': study_cues['unconfirmed_exam_dates'],
        'broken_resume_anchors': broken_resume_anchors,
        'exam_coverage': exam_coverage,
        'side_notes': side_notes,
        'outputs': outputs,
        'last_delivery': last_delivery,
        'warnings': warnings,
        'suggested_actions': suggested_actions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    begin = sub.add_parser('begin')
    begin.add_argument('--course-home', required=True);begin.add_argument('--root')
    begin.add_argument('--materials-root');begin.add_argument('--course')
    begin.add_argument('--activity', choices=sorted(ACTIVITIES), required=True)
    begin.add_argument('--source-root', action='append', default=[])
    begin.add_argument('--request-json')
    for action in ('verify', 'finish'):
        p = sub.add_parser(action);p.add_argument('--root', required=True);p.add_argument('--run', required=True)
        if action == 'verify':
            p.add_argument('--materials-only', action='store_true', help='Verify the received batch before handing it to teaching/analysis')
        else:
            p.add_argument('--checkpoint-draft', help='Markdown draft to publish with a fully verified feedback receipt')
    status_cmd = sub.add_parser('status', help='Read-only course snapshot without scanning or hashing materials')
    status_cmd.add_argument('--root', required=True)
    args = parser.parse_args()
    try:
        if args.command == 'begin':
            if args.request_json:
                raw_req = sys.stdin.read() if args.request_json == '-' else Path(args.request_json).read_text(encoding='utf-8')
                request = json.loads(raw_req)
            else:
                request = {}
            report = begin_course(args.course_home, args.root, args.activity, request, args.course,
                                  args.materials_root, args.source_root)
        elif args.command == 'verify':
            report = verify_course(args.root, args.run, args.materials_only)
        elif args.command == 'status':
            report = course_status(args.root)
        else:
            if args.checkpoint_draft:
                draft = sys.stdin.read() if args.checkpoint_draft == '-' else Path(args.checkpoint_draft).read_text(encoding='utf-8')
            else:
                draft = None
            report = finish_course(args.root, args.run, checkpoint_draft=draft)
        print(json.dumps(report, ensure_ascii=False))
        if args.command in ('verify', 'finish') and report.get('status') == 'incomplete':
            raise SystemExit(2)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, str(exc) + '\n')


if __name__ == '__main__':
    main()
