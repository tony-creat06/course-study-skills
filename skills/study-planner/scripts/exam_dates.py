"""Resolve confirmed, changed and tentative exam dates from course records."""
from datetime import date
import re

from course_navigation import _clean_resume_line


_FORMAL_EXAM_FIELD_RE = re.compile(
    r'^(?:[-*+]|\d+[.)])?\s*(?:\*\*)?'
    r'(?:'
    r'(?:第\s*(?:[1-9]|[一二三四五六七八九])\s*[次场卷]?\s*)?'
    r'(?:(?:期中|期末|补考|大考|课程|正式)(?:考试|考核|大考|卷)?|(?:考试|考核|测验|试卷))'
    r'(?:\s*(?:第\s*)?(?:#?[1-9]|[一二三四五六七八九]|[ABab](?![A-Za-z]))\s*[次场卷]?)?'
    r'(?:时间|日期)?'
    r'|(?:midterm|final|resit|retake|course)\s*(?:exam|paper|test)?(?:\s*#?(?:[1-9]|[ABab]\b))?(?:\s*(?:date|time|schedule))?'
    r'|(?:exam|quiz)(?:\s*#?(?:[1-9]|[ABab]\b))?(?:\s*(?:date|time|schedule))?'
    r')'
    r'(?:\*\*)?\s*[：:]\s*(.+)$',
    re.IGNORECASE,
)

_TENTATIVE_ONLY_RE = re.compile(
    r'(?:待定|暂定|待确认|待通知|未定|可能|预计|拟定|拟改|拟调整|大约|左右|'
    r'tentative(?:ly)?|\btbd\b|unconfirmed|estimated|approx|possible|maybe)',
    re.IGNORECASE,
)

_UNCERTAIN_OR_CANCELLED_DATE_RE = re.compile(
    r'(?:待定|暂定|待确认|待通知|未定|可能|预计|拟定|拟改|拟调整|大约|左右|已取消|取消|作废|已改期|改期|推迟|延期|'
    r'tentative(?:ly)?|\btbd\b|unconfirmed|estimated|approx|possible|maybe|cancel(?:l)?ed|postponed|rescheduled)',
    re.IGNORECASE,
)

_CANCELLED_OR_RESCHEDULED_RE = re.compile(
    r'(?:已取消|取消|作废|已改期|改期|推迟|延期|时间待定|日期待定|暂未确定|'
    r'cancel(?:l)?ed|postponed|rescheduled|date\s+tbd|\btbd\b)',
    re.IGNORECASE,
)

_DATE_TOKEN_PAT = r'(?:20\d{2}-\d{2}-\d{2}|20\d{2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*[日号]|\d{1,2}\s*月\s*\d{1,2}\s*[日号])'

_NEGATED_DATE_PHRASE_RE = re.compile(
    r'(?:(?:不会再|不会|不再|并未|并没有|并未被|未曾|尚未|未被|未|没有|没|不|无|并非|绝不|确定不|确认不)\s*'
    r'(?:被)?(?:改期至|改期到|改期为|改至|改到|改为|调整至|调整到|调整为|推迟至|推迟到|延期至|延期到|顺延至|顺延到|变更至|变更为|提前至|提前到|定在|定于|在|于|为|是)\s*'
    + _DATE_TOKEN_PAT
    + r'|(?:不是|并非|非|不再是|不在|不于)\s*' + _DATE_TOKEN_PAT
    + r'|(?:will\s+not|won\'t|is\s+not|isn\'t|are\s+not|aren\'t|not|never|no\s+longer)\s+'
    r'(?:be\s+)?(?:(?:rescheduled|moved|changed|postponed|shifted|held|scheduled)\s+(?:to|on|for)\s+|on\s+|at\s+)?'
    + _DATE_TOKEN_PAT + r')',
    re.IGNORECASE,
)

_NEGATED_STATUS_PHRASE_RE = re.compile(
    r'(?:(?:不会再|不会|不再|并未|并没有|并未被|未曾|尚未|未被|未|没有|没|不|无|并非|绝不|确定不|确认不)\s*'
    r'(?:被)?(?:已取消|取消|作废|已改期|改期|推迟|延期|顺延|调整|变动|变更)'
    r'|(?:will\s+not|won\'t|is\s+not|isn\'t|are\s+not|aren\'t|not|never|no\s+longer)\s+'
    r'(?:be\s+)?(?:cancel(?:l)?ed|postponed|rescheduled|delayed|moved|changed))',
    re.IGNORECASE,
)

_ALTERNATIVE_DATES_RE = re.compile(r'(?:或|或者|还是|二选一|\bor\b|\bvs\.?\b)', re.IGNORECASE)
_BACKUP_DATE_PHRASE_RE = re.compile(
    r'(?:(?:备选|备用|后备|候选|替补|兜底)(?:日期|时间)?\s*(?:为|是|[：:])?\s*' + _DATE_TOKEN_PAT
    + r'|' + _DATE_TOKEN_PAT + r'\s*[（(]\s*(?:备选|备用|候选|backup|alternate|fallback)\s*[）)]'
    + r'|(?:backup|alternate|fallback)(?:\s+date)?\s*[:：]?\s*' + _DATE_TOKEN_PAT + r')',
    re.IGNORECASE,
)
_UNRESOLVED_NEGATION_NEAR_DATE_RE = re.compile(
    r'(?:(?:不是|并非|不会|不再|并未|没有|未|绝不|确定不|确认不|\bnot\b|\bnever\b|\bno\b)[^，,。;；\n]{0,12}'
    + _DATE_TOKEN_PAT + r')',
    re.IGNORECASE,
)

_RESCHEDULE_TARGET_RE = re.compile(
    r'(?:(?:已确认|确认|正式|现已|现|已经|已)?\s*'
    r'(?:改期至|改期到|改期为|改至|改到|改为|调整至|调整到|调整为|推迟至|推迟到|延期至|延期到|顺延至|顺延到|变更至|变更为|提前至|提前到)'
    r'|(?:新日期|新时间)\s*[：:为是]?'
    r'|(?:rescheduled|moved|changed|postponed|shifted)(?:\s+from\s+[^\n,;]+?)?\s+to\b'
    r'|new\s+date\s*[:：]?)',
    re.IGNORECASE,
)

_NON_EXAM_DEADLINE_RE = re.compile(
    r'(?:作业|习题集|实验报告|课程论文|论文提交|项目提交|大作业|课程设计|汇报|答辩|报名|选课|退课|签到|'
    r'homework|assignment|problem\s+set|lab\s+report|coursework|project|essay|presentation|registration|drop\s+deadline)',
    re.IGNORECASE,
)

_NON_EXAM_EVENT_RE = re.compile(
    r'(?:答疑|复习课|串讲|讲评|讲解|讲座|讨论|课节|辅导|说明会|动员会|'
    r'office\s+hours?|review\s+session|prep\s+session|help\s+session|q&a|lecture|seminar|tutorial)',
    re.IGNORECASE,
)

_ADJACENT_NON_EXAM_EVENT_RE = re.compile(
    r'(?:(?:期中|期末|补考|大考|考前|考试|考核)(?:考试|考核)?'
    r'(?:\s*#?(?:[1-9]|[一二三四五六七八九]|[ABab](?![A-Za-z]))\s*[次场卷]?)?\s*'
    r'(?:答疑|复习(?:课|会|安排)?|串讲|辅导|讲评|讲解|讲座|讨论(?:课)?|说明会|动员会|报名|查分|出分|成绩(?:公布|发布)|作业|练习|模拟(?:练|题))'
    r'|(?:midterm|final|resit|course)?\s*(?:exam)?(?:\s*#?(?:[1-9]|[ABab]\b))?\s*'
    r'(?:q&a|qa|review\s+session|prep\s+session|office\s+hours?|help\s+session|exam\s+(?:review|prep|tutorial|seminar|lecture|registration|signup|grades?|results?)))',
    re.IGNORECASE,
)

_ADJACENT_VALUE_EVENT_RE = re.compile(
    r'^(?:答疑|复习(?:课|会)?|串讲|辅导|讲评|讲座|报名|查分|出分|'
    r'q&a|qa|review\s+session|prep\s+session|office\s+hours?|tutorial|registration)',
    re.IGNORECASE,
)

_EXAM_SUBJECT_RE = re.compile(
    r'(?:期中|期末|补考|大考|考试|考核|midterm|final\s+exam|resit|retake|exam)',
    re.IGNORECASE,
)

_CONDITIONAL_PROSE_RE = re.compile(r'(?:如果|假如|万一|若是|若|\bif\b)', re.IGNORECASE)

_EXTRACT_DATE_RE = re.compile(
    r'(?:\b(20\d{2})-(\d{2})-(\d{2})\b|(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日号])'
)

_MONTH_DAY_ZH_RE = re.compile(r'(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]')
_ZH_NUM_MAP = {'一': '1', '二': '2', '三': '3', '四': '4', '五': '5', '六': '6', '七': '7', '八': '8', '九': '9'}


def _norm_exam_num(token):
    if not token:
        return ''
    t = token.strip().lstrip('#').lower()
    return _ZH_NUM_MAP.get(t, t)


def _extract_valid_dates(text):
    found = []
    for m in _EXTRACT_DATE_RE.finditer(text):
        y, mo, d = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(4), m.group(5), m.group(6))
        try:
            dt = date(int(y), int(mo), int(d))
        except ValueError:
            continue
        found.append((m.start(), m.end(), dt.isoformat(), dt))
    return found


def _parse_confirmed_reschedule(text):
    """Return (old_isos, (start, end, new_iso, new_dt)) for a confirmed reschedule line, else None."""
    if _CONDITIONAL_PROSE_RE.search(text):
        return None
    matches = list(_RESCHEDULE_TARGET_RE.finditer(text))
    if not matches:
        return None
    m = matches[-1]
    sep_idx = max(text.rfind(ch, 0, m.start()) for ch in (',', '，', ';', '；', '。'))
    target_clause = text[sep_idx + 1:]
    if _TENTATIVE_ONLY_RE.search(target_clause):
        return None
    before = text[:m.end()]
    after = text[m.end():]
    if re.search(r'(?:已取消|取消|作废|cancel(?:l)?ed)', after, re.IGNORECASE):
        return None
    old_dates = _extract_valid_dates(before)
    new_dates = _extract_valid_dates(after)
    if new_dates:
        return [d[2] for d in old_dates], new_dates[0]
    if old_dates:
        md = _MONTH_DAY_ZH_RE.search(after)
        if md:
            anchor = old_dates[-1][3]
            mo, day = int(md.group(1)), int(md.group(2))
            yr = anchor.year + (1 if mo < anchor.month and (anchor.month - mo) >= 6 else 0)
            try:
                dt = date(yr, mo, day)
                return [d[2] for d in old_dates], (m.end() + md.start(), m.end() + md.end(), dt.isoformat(), dt)
            except ValueError:
                return None
    return None


def _detect_exam_kind(text):
    # Strip recognizable dates first so date digits (e.g. "2027-05-01", "5月10日", "5/10") are not misread as exam numbers.
    cleaned = _EXTRACT_DATE_RE.sub(' ', text)
    cleaned = _MONTH_DAY_ZH_RE.sub(' ', cleaned)
    cleaned = re.sub(r'(?<!\d)\d{1,2}/\d{1,2}(?:/\d{2,4})?(?!\d)', ' ', cleaned)
    low = cleaned.lower()
    num = r'(?:#?[1-9]\d?(?!\d|[年月日号/-])|[一二三四五六七八九]|[ab](?![a-z]))'
    m = re.search(
        r'第\s*([1-9]\d?(?!\d|[年月日号/-])|[一二三四五六七八九])\s*[次场卷]?\s*期中'
        r'|期中(?:考试|考核|大考|日期|时间|卷)?\s*(?:第\s*)?(' + num + r')(?:\s*[次场卷])?'
        r'|\bmidterm(?:\s*(?:exam|paper|test))?\s*(' + num + r')\b',
        low,
    )
    if m:
        return 'midterm:' + _norm_exam_num(m.group(1) or m.group(2) or m.group(3))
    if '期中' in cleaned or re.search(r'\bmidterm\b', low):
        return 'midterm'
    m = re.search(
        r'第\s*([1-9]\d?(?!\d|[年月日号/-])|[一二三四五六七八九])\s*[次场卷]?\s*期末'
        r'|期末(?:考试|考核|大考|日期|时间|卷)?\s*(?:第\s*)?(' + num + r')(?:\s*[次场卷])?'
        r'|\bfinal(?:\s*(?:exam|paper|test))?\s*(' + num + r')\b',
        low,
    )
    if m:
        return 'final:' + _norm_exam_num(m.group(1) or m.group(2) or m.group(3))
    if '期末' in cleaned or re.search(r'\bfinal\b', low):
        return 'final'
    m = re.search(
        r'补考\s*(?:第\s*)?(' + num + r')'
        r'|\b(?:resit|retake|makeup)(?:\s*exam)?\s*(' + num + r')\b',
        low,
    )
    if m:
        return 'resit:' + _norm_exam_num(m.group(1) or m.group(2))
    if '补考' in cleaned or re.search(r'\b(?:resit|retake|makeup)\b', low):
        return 'resit'
    m = re.search(
        r'第\s*([1-9]\d?(?!\d|[年月日号/-])|[一二三四五六七八九])\s*[次场卷]?\s*(?:考试|考核|试卷)'
        r'|(?:考试|考核|试卷)\s*(?:第\s*)?(' + num + r')(?:\s*[次场卷])?'
        r'|\bexam\s*(' + num + r')\b',
        low,
    )
    if m:
        return 'exam:' + _norm_exam_num(m.group(1) or m.group(2) or m.group(3))
    m = re.search(
        r'第\s*([1-9]\d?(?!\d|[年月日号/-])|[一二三四五六七八九])\s*[次场]?\s*测验'
        r'|测验\s*(?:第\s*)?(' + num + r')'
        r'|\bquiz\s*(' + num + r')\b',
        low,
    )
    if m:
        return 'quiz:' + _norm_exam_num(m.group(1) or m.group(2) or m.group(3))
    return None


def _drop_exam_entries_by_dates(entries, dates_to_drop):
    if not dates_to_drop:
        return set()
    dropped = {k for k, v in entries.items() if v['date'] in dates_to_drop}
    for k in dropped:
        entries.pop(k, None)
    return dropped


def _drop_exam_entries_by_kind(entries, kind):
    if not kind:
        return set()
    if kind == 'all':
        dropped = set(entries)
        entries.clear()
        return dropped
    if kind == 'generic':
        to_drop = [k for k in entries if isinstance(k, tuple) and k[0] == 'generic']
        for k in to_drop:
            entries.pop(k, None)
        return set(to_drop)
    to_drop = []
    for k in entries:
        base = k[0] if isinstance(k, tuple) else k
        if ':' in kind:
            if base == kind:
                to_drop.append(k)
        elif base == kind or (isinstance(base, str) and base.startswith(kind + ':')):
            to_drop.append(k)
    for k in to_drop:
        entries.pop(k, None)
    return set(to_drop)


def _drop_exam_entries_scoped(entries, kind, dates_to_drop):
    """Drop only entries matching an explicit exam kind; fall back to date-wide drop only when untyped."""
    if kind:
        dropped = _drop_exam_entries_by_kind(entries, kind)
        for iso in dates_to_drop or ():
            if ('generic', iso) in entries:
                entries.pop(('generic', iso), None)
                dropped.add(('generic', iso))
        return dropped
    return _drop_exam_entries_by_dates(entries, dates_to_drop)


def _set_exam_entry(entries, key, iso, dt, src_name, context, today):
    if isinstance(key, tuple) and key[0] == 'generic':
        # Do not duplicate a date already owned by an explicit typed exam entry.
        if any(v['date'] == iso and not (isinstance(k, tuple) and k[0] == 'generic') for k, v in entries.items()):
            return
    else:
        entries.pop(('generic', iso), None)
    entries[key] = {
        'date': iso,
        'days_remaining': (dt - today).days,
        'source': src_name,
        'confirmed': True,
        'context': context,
    }


def extract_exam_dates(root, cp_text, today):
    """Apply the current checkpoint over course-wide dates without writing records."""
    exam_section_heading = re.compile(
        r'^(#{1,4})\s*(?:考试日期|考试时间|考核日期|Exam\s+Dates?)\b',
        re.IGNORECASE,
    )
    any_heading = re.compile(r'^(#{1,6})\s+\S')
    example_or_past = re.compile(
        r'(?:例如|示例|样例|范例|举例|真题|历年|往年|往届|past\s+paper|example|e\.g\.)',
        re.IGNORECASE,
    )
    # Chronological merge: course.md is the baseline archive, current.md applies latest
    # updates on top; within each file, later lines supersede earlier lines for the same exam.
    sources = []
    course_md = root / 'course.md'
    if not course_md.is_symlink() and course_md.is_file():
        try:
            sources.append(('course.md', course_md.read_text(encoding='utf-8')))
        except (OSError, UnicodeError):
            pass
    sources.append(('current.md', cp_text or ''))
    entries = {}
    unconfirmed_entries = {}

    def _drop_unconfirmed_for(kind_arg, dates_arg=None):
        _drop_exam_entries_scoped(unconfirmed_entries, kind_arg, dates_arg or set())

    def _add_unconfirmed(kind_arg, iso_arg, dt_arg, src_arg, ctx_arg, status_label='unconfirmed'):
        key = (kind_arg or 'generic', iso_arg)
        unconfirmed_entries[key] = {
            'date': iso_arg,
            'days_remaining': (dt_arg - today).days,
            'source': src_arg,
            'confirmed': False,
            'status': status_label,
            'context': ctx_arg,
        }
    for src_name, text in sources:
        in_exam_section = False
        exam_sec_level = 0
        fence_char, fence_len = None, 0
        for raw_line in text.splitlines():
            line = raw_line.strip()
            fm = re.match(r'^(`{3,}|~{3,})', line)
            if fm:
                tok = fm.group(1)
                if fence_char is None:
                    fence_char, fence_len = tok[0], len(tok)
                elif tok[0] == fence_char and len(tok) >= fence_len and line.strip(tok[0]) == '':
                    fence_char, fence_len = None, 0
                continue
            if fence_char is not None or not line or line.startswith('<!--') or line.startswith('>'):
                continue
            hm = any_heading.match(line)
            if hm:
                lvl = len(hm.group(1))
                if exam_section_heading.match(line):
                    in_exam_section, exam_sec_level = True, lvl
                elif in_exam_section and lvl <= exam_sec_level:
                    in_exam_section = False
                continue
            no_inline_code = re.sub(r'`[^`]+`', '', line)
            if re.match(r'^(?:[-*+]|\d+[.)])\s+\[[xX]\]', line):
                stripped_box = re.sub(r'^(?:[-*+]|\d+[.)])\s+\[[xX]\]\s*', '', no_inline_code)
                box_field = _FORMAL_EXAM_FIELD_RE.match(stripped_box)
                if (box_field or (in_exam_section and not _NON_EXAM_DEADLINE_RE.search(stripped_box)
                                  and not _ADJACENT_NON_EXAM_EVENT_RE.search(stripped_box))):
                    box_kind = _detect_exam_kind(stripped_box)
                    box_dates = {d[2] for d in _extract_valid_dates(stripped_box)}
                    _drop_exam_entries_scoped(entries, box_kind, box_dates)
                    _drop_unconfirmed_for(box_kind, box_dates)
                continue
            strike_segments = re.findall(r'~~(.*?)~~', no_inline_code)
            no_strike = re.sub(r'~~.*?~~', '', no_inline_code)
            if example_or_past.search(no_inline_code):
                continue
            field_match = _FORMAL_EXAM_FIELD_RE.match(no_strike)
            # Ignore adjacent non-exam activities (e.g. "期末考试答疑改期", "Final exam review session").
            if not field_match and _ADJACENT_NON_EXAM_EVENT_RE.search(no_strike):
                continue
            if field_match and _ADJACENT_VALUE_EVENT_RE.match(field_match.group(1).strip()):
                continue
            kind = _detect_exam_kind(no_inline_code)
            had_negated_date = bool(_NEGATED_DATE_PHRASE_RE.search(no_strike))
            stripped_neg_dates = _NEGATED_DATE_PHRASE_RE.sub('', no_strike)
            status_text = _NEGATED_STATUS_PHRASE_RE.sub('', stripped_neg_dates)
            if strike_segments and (field_match or in_exam_section or _EXAM_SUBJECT_RE.search(no_inline_code)):
                struck_dates = {d[2] for seg in strike_segments for d in _extract_valid_dates(seg)}
                _drop_exam_entries_scoped(entries, kind, struck_dates)
                _drop_unconfirmed_for(kind, struck_dates)
                if not _extract_valid_dates(no_strike) and kind:
                    _drop_exam_entries_by_kind(entries, kind)
                    _drop_exam_entries_by_kind(unconfirmed_entries, kind)
            # 1) Confirmed same-line reschedule (e.g. "原 2029-02-20，已确认改至 2029-03-01").
            resched = _parse_confirmed_reschedule(status_text)
            if resched is not None:
                old_isos, (_, _, new_iso, new_dt) = resched
                matches_existing = any(v['date'] in old_isos for v in entries.values())
                is_exam_resched = (
                    (bool(field_match) or in_exam_section or bool(_EXAM_SUBJECT_RE.search(status_text)) or matches_existing)
                    and (kind is not None or bool(field_match) or not _NON_EXAM_DEADLINE_RE.search(status_text))
                )
                if is_exam_resched:
                    dropped_keys = _drop_exam_entries_scoped(entries, kind, set(old_isos))
                    _drop_unconfirmed_for(kind, set(old_isos))
                    if kind:
                        target_key = kind
                    elif len(dropped_keys) == 1 and isinstance(next(iter(dropped_keys)), str):
                        target_key = next(iter(dropped_keys))
                    else:
                        target_key = ('generic', new_iso)
                    _set_exam_entry(entries, target_key, new_iso, new_dt, src_name, _clean_resume_line(no_strike)[:100], today)
                    continue
            # 2) Cancellation / unconfirmed reschedule / TBD supersedes earlier entries for that exam/date.
            line_dates = {d[2] for d in _extract_valid_dates(status_text)}
            is_formal_status = bool(field_match or in_exam_section) and bool(_UNCERTAIN_OR_CANCELLED_DATE_RE.search(status_text))
            is_explicit_cancel = (
                (bool(_EXAM_SUBJECT_RE.search(status_text)) or (bool(line_dates) and not _NON_EXAM_EVENT_RE.search(status_text)))
                and bool(_CANCELLED_OR_RESCHEDULED_RE.search(status_text))
                and not _CONDITIONAL_PROSE_RE.search(status_text)
                and (kind is not None or not _NON_EXAM_DEADLINE_RE.search(status_text))
            )
            if is_formal_status or is_explicit_cancel:
                is_hard_cancel = bool(re.search(r'(?:已取消|取消|作废|cancel(?:l)?ed)', status_text, re.IGNORECASE))
                if kind:
                    _drop_exam_entries_scoped(entries, kind, line_dates)
                    _drop_unconfirmed_for(kind, line_dates)
                elif re.search(r'(?:本课程|课程|全部|所有)\s*(?:考试|考核)|(?:all|course)\s+exams?', status_text, re.IGNORECASE):
                    _drop_exam_entries_by_kind(entries, 'all')
                    _drop_exam_entries_by_kind(unconfirmed_entries, 'all')
                elif line_dates:
                    _drop_exam_entries_by_dates(entries, line_dates)
                    _drop_exam_entries_by_dates(unconfirmed_entries, line_dates)
                elif (re.search(r'(?:考试|考核|exam)', status_text, re.IGNORECASE) and is_hard_cancel):
                    _drop_exam_entries_by_kind(entries, 'generic')
                    _drop_exam_entries_by_kind(unconfirmed_entries, 'generic')
                if not is_hard_cancel and (field_match or in_exam_section) and _TENTATIVE_ONLY_RE.search(status_text):
                    ctx_u = _clean_resume_line(no_strike)[:100]
                    for _, _, iso_u, dt_u in _extract_valid_dates(status_text):
                        _add_unconfirmed(kind, iso_u, dt_u, src_name, ctx_u, status_label='unconfirmed')
                continue
            if _UNCERTAIN_OR_CANCELLED_DATE_RE.search(status_text):
                continue
            if not field_match and not in_exam_section:
                continue
            if not field_match and (_NON_EXAM_DEADLINE_RE.search(no_strike) or _NON_EXAM_EVENT_RE.search(no_strike)):
                continue
            status_field_match = _FORMAL_EXAM_FIELD_RE.match(status_text)
            scan_target = status_field_match.group(1) if status_field_match else status_text
            context = _clean_resume_line(no_strike)[:100]
            # Extract explicit backup/alternate dates ("备选 2027-03-01") separately from primary confirmed dates.
            backup_matches = list(_BACKUP_DATE_PHRASE_RE.finditer(scan_target))
            backup_dates = []
            if backup_matches:
                for bm in backup_matches:
                    for _, _, b_iso, b_dt in _extract_valid_dates(bm.group(0)):
                        backup_dates.append((b_iso, b_dt))
                scan_target = _BACKUP_DATE_PHRASE_RE.sub('', scan_target)
            found_dates = _extract_valid_dates(scan_target)
            # Ambiguous free text (alternative dates or unresolved negation adjacent to a date) stays unconfirmed.
            is_ambiguous = (
                (len(found_dates) >= 2 and bool(_ALTERNATIVE_DATES_RE.search(scan_target)))
                or (len(found_dates) >= 2 and had_negated_date)
                or bool(_UNRESOLVED_NEGATION_NEAR_DATE_RE.search(scan_target))
            )
            if is_ambiguous:
                if kind:
                    _drop_exam_entries_by_kind(entries, kind)
                    _drop_exam_entries_by_kind(unconfirmed_entries, kind)
                for _, _, iso, dt in found_dates:
                    _add_unconfirmed(kind, iso, dt, src_name, context, status_label='unconfirmed')
                for b_iso, b_dt in backup_dates:
                    _add_unconfirmed(kind, b_iso, b_dt, src_name, context, status_label='backup')
                continue
            if found_dates:
                if kind:
                    _drop_exam_entries_by_kind(unconfirmed_entries, kind)
                    _drop_exam_entries_by_kind(entries, kind)
                else:
                    _drop_exam_entries_by_dates(unconfirmed_entries, {iso for _, _, iso, _ in found_dates})
            for _, _, iso, dt in found_dates:
                if kind and len(found_dates) == 1:
                    target_key = kind
                elif kind:
                    target_key = (kind, iso)
                else:
                    target_key = ('generic', iso)
                _set_exam_entry(entries, target_key, iso, dt, src_name, context, today)
            for b_iso, b_dt in backup_dates:
                _add_unconfirmed(kind, b_iso, b_dt, src_name, context, status_label='backup')
    exam_dates = sorted(entries.values(), key=lambda item: (item['date'], item['context']))
    confirmed_kind_dates = {
        ((k[0] if isinstance(k, tuple) else k), v['date'])
        for k, v in entries.items()
    }
    confirmed_iso_set = {e['date'] for e in exam_dates}
    unconfirmed_exam_dates = sorted(
        [
            u for (uk, uiso), u in unconfirmed_entries.items()
            if (uk, uiso) not in confirmed_kind_dates and not (uk == 'generic' and uiso in confirmed_iso_set)
        ],
        key=lambda item: (item['date'], item['context']),
    )
    return exam_dates, unconfirmed_exam_dates
