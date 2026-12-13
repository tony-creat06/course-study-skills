"""Match feedback files and paper question codes to the original, versioned quiz."""
from html.parser import HTMLParser
from pathlib import Path
import re

import course_files as files
import course_records as records
import learning_evidence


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


_FEEDBACK_VERSION = re.compile(
    r'(?<![A-Za-z0-9_])quiz_version\s*=\s*([^`\s,;|)）\]】*，。；：、！？「」『』]+)', re.IGNORECASE,
)


def _extract_feedback_quiz_versions(text):
    """Return complete versions and fragments from explicit, unquoted version tokens."""
    versions, fragments = [], []
    for line in learning_evidence.answer_text(text).splitlines():
        for match in _FEEDBACK_VERSION.finditer(line):
            token = match[1].rstrip('.,;:。，；：*_~').lower()
            dest = versions if _valid_quiz_version(token) else fragments
            if token and token not in dest:
                dest.append(token)
    return versions, fragments


def _extract_feedback_question_ids(text):
    return list(dict.fromkeys(m[1].strip() for m in learning_evidence.EXPORT_ROW.finditer(text)))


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
        rel = target.relative_to(root).as_posix()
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
        if rel.startswith('quizzes/') and target.suffix == '.html' and records.require_active(root):
            if ('data-storage-key="' + records.storage_scope(root) + ':') not in target.read_text(encoding='utf-8'):
                raise ValueError('Quiz does not belong to the current study round')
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
            fb_rel = fb_target.relative_to(root).as_posix()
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
