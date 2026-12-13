"""Render version 3 notes as continuous lectures with optional revision views."""
import base64
import hashlib
import importlib.util
from html import escape
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET


ASSETS = Path(__file__).resolve().parents[1] / 'assets'
ROOT_FIELDS = {'schema_version', 'course', 'unit', 'kind', 'scope', 'sources',
               'items', 'lesson_links', 'coverage', 'intro_html', 'terms', 'equations', 'quiz'}
REQUIRED_ITEM_FIELDS = {'id', 'title', 'source', 'source_refs', 'body_html', 'summary_html'}
ITEM_FIELDS = REQUIRED_ITEM_FIELDS | {'aliases', 'related', 'recall', 'hints',
                                     'answer_html', 'supplement_html', 'supplement_title',
                                     'exam_basis', 'exam_reference', 'parameter_plot', 'trajectory_plot'}
BASES = {'requirement': '课程明确要求', 'past-paper': '真题中出现过', 'reference': '自拟参考表达'}
QUIZ_REQUIRED = {'id', 'section_id', 'source_refs', 'prompt_html', 'options', 'explanation_html'}
QUIZ_FIELDS = QUIZ_REQUIRED | {'hints'}
QUIZ_OPTION_FIELDS = {'id', 'html', 'correct', 'rationale_html'}

ICONS = {
    'sun': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>',
    'printer': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/></svg>',
    'up': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="18 15 12 9 6 15"/></svg>',
    'message': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
}


def _safe_lesson_link_path(path):
    if (not isinstance(path, str) or not path.strip() or not path.endswith('.html')
            or path.startswith('/') or '\\' in path or urlsplit(path).scheme
            or any(ch in path for ch in '?#<>"\' \t\r\n')):
        raise ValueError('Lesson links must be local HTML paths inside notes')
    rel = Path(path)
    if rel.is_absolute() or '..' in rel.parts or any(p.startswith('.') for p in rel.parts):
        raise ValueError('Lesson links must be local HTML paths inside notes')
    return path


def trajectory_plot(plot, text):
    """An oriented planar path sampled in time order, not a graph of y as a function of x."""
    fields = {'caption', 'x_label', 'y_label', 'points', 'explanation'}
    if not isinstance(plot, dict) or not fields <= plot.keys() or plot.keys() - fields - {'prediction'}:
        raise ValueError('Invalid trajectory_plot fields')
    labels = {k: text(v, 'trajectory ' + k) for k, v in plot.items() if k != 'points'}
    points = plot['points']
    if (not isinstance(points, list) or not 3 <= len(points) <= 2000
            or any(not isinstance(p, list) or len(p) != 2 or any(
                type(v) not in (int, float) or not 0 <= abs(v) <= 1e100 for v in p) for p in points)):
        raise ValueError('Use 3–2000 finite [x,y] samples in time order')
    extent = max(abs(v) for p in points for v in p)
    if extent < 1e-100:
        raise ValueError('Choose a nonzero trajectory scale')
    xy = [(180 + 146 * (x / extent), 180 - 146 * (y / extent)) for x, y in points]
    lengths = [math.dist(a, b) for a, b in zip(xy, xy[1:])]
    total = sum(lengths)
    if total < 1:
        raise ValueError('A trajectory must show movement')
    path = ' '.join(f'{x:.3f},{y:.3f}' for x, y in xy)
    arrows = []
    # Follow the local tangent at a fixed arc length, skipping repeated samples.
    for frac in ([.25, .72] if total > 150 else [.5]):
        left = frac * total
        for (x, y), (u, v), length in zip(xy, xy[1:], lengths):
            if length and left <= length:
                angle = math.degrees(math.atan2(v-y, u-x))
                x += left * (u-x) / length
                y += left * (v-y) / length
                arrows.append(f'<path transform="translate({x:.3f} {y:.3f}) rotate({angle:.3f})" '
                              'd="M8 0L-6 -6L-3 0L-6 6Z" fill="currentColor"/>')
                break
            left -= length
    a, b = xy[0]
    c, d = xy[-1]
    prediction = ('<p class="plot-predict">先想一想　' + labels['prediction'] + '</p>') if 'prediction' in labels else ''
    return (
        '<figure class="trajectory-plot"><figcaption>' + labels['caption'] + '</figcaption>' + prediction +
        '<div>纵轴　' + labels['y_label'] + '</div>'
        '<svg viewBox="0 0 360 360" role="img" aria-label="' + labels['caption'] + '">'
        '<path d="M16 180H344M180 344V16M337 175L344 180L337 185M175 23L180 16L185 23" '
        'stroke="currentColor" opacity=".55" fill="none"/>'
        '<circle cx="180" cy="180" r="3" fill="currentColor"/>'
        f'<polyline points="{path}" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linejoin="round"/>'
        + ''.join(arrows) +
        f'<circle cx="{a:.3f}" cy="{b:.3f}" r="7" stroke="currentColor" stroke-width="2.2" fill="none"/>'
        f'<circle cx="{c:.3f}" cy="{d:.3f}" r="4.5" fill="currentColor"/></svg>'
        '<div class="plot-x">横轴　' + labels['x_label'] + '</div>'
        f'<p>○ 起点 ({points[0][0]:.5g}, {points[0][1]:.5g})　'
        f'● 终点 ({points[-1][0]:.5g}, {points[-1][1]:.5g})</p>'
        '<p>两轴等比例，交点为原点。箭头指向时间增加的方向。</p><p>' + labels['explanation'] + '</p></figure>'
    )


def parameter_plot(plot, text):
    """Discrete model comparisons. Only measured or precomputed arrays, never executable input."""
    fields = {'caption', 'x_label', 'y_label', 'parameter', 'x', 'series'}
    compare = {'prediction', 'explanation'}
    if not isinstance(plot, dict) or set(plot) not in (fields, fields | compare):
        raise ValueError('Invalid parameter_plot fields')
    labels = {k: text(plot[k], 'plot ' + k) for k in fields - {'x', 'series'}}
    before = after = ''
    if 'prediction' in plot:
        before = '<p class="plot-predict"><strong>先想一想</strong>　' + text(plot['prediction'], 'prediction') + '</p>'
        after = ('<details class="plot-explain"><summary>对照图像看原因</summary><p>'
                 + text(plot['explanation'], 'explanation') + '</p></details>')
    x, series = plot['x'], plot['series']

    def finite(values):
        return isinstance(values, list) and all(type(v) in (int, float) and abs(v) <= 1e100
                                                 and math.isfinite(v) for v in values)

    if not finite(x) or not 2 <= len(x) <= 1000 or any(a >= b for a, b in zip(x, x[1:])):
        raise ValueError('parameter_plot requires increasing finite x coordinates')
    if not isinstance(series, list) or not 2 <= len(series) <= 24:
        raise ValueError('parameter_plot needs 2–24 settings')
    names = []
    for line in series:
        if (not isinstance(line, dict) or set(line) != {'label', 'y'} or not finite(line['y'])
                or len(line['y']) != len(x)):
            raise ValueError('Invalid parameter_plot sample data')
        names.append(text(line['label'], 'parameter value'))
    if len(set(names)) != len(names):
        raise ValueError('Duplicate parameter settings')
    ys = [v for line in series for v in line['y']]
    low, high = min(ys), max(ys)
    if low == high or float(low) == float(high) or float(x[0]) == float(x[-1]):
        raise ValueError('parameter_plot needs distinct axis limits')
    def label(px, py, value, align):
        return f'<text x="{px}" y="{py}" text-anchor="{align}" fill="currentColor">{value}</text>'
    lines = []
    if before:
        for i in (1, 2, 3):
            y = 220 - 190 * i / 4
            tick = low + (high - low) * i / 4
            lines.append(f'<path d="M100 {y}H580" stroke="currentColor" opacity=".16"/>')
            lines.append(label(90, y + 5, f'{tick:.5g}', 'end'))
    for idx, line in enumerate(series):
        points = ' '.join(f'{100+480*((a-x[0])/(x[-1]-x[0])):.3f},{220-190*((b-low)/(high-low)):.3f}'
                          for a, b in zip(x, line['y']))
        if idx == 0 and before:
            lines.append(f'<polyline data-baseline="" points="{points}" fill="none" stroke="currentColor" '
                         'stroke-dasharray="7 6" stroke-width="2" opacity="0"/>')
        lines.append(f'<polyline data-curve="{names[idx]}" points="{points}" fill="none" '
                     f'stroke="currentColor" stroke-width="3" opacity="{0 if idx else 1}"/>')
    if before:
        after = ('<p data-comparison hidden>虚线为初始设置（' + names[0] + '），实线为当前设置。</p>' + after)
    return (
        '<figure class="parameter-plot"><figcaption>' + labels['caption'] + '</figcaption>' + before +
        '<div class="plot-axis">' + labels['y_label'] + '</div>'
        '<svg viewBox="0 0 620 260" role="img" aria-label="' + labels['caption'] + '">'
        '<path d="M100 30V220H580" fill="none" stroke="currentColor"/>'
        + label(90, 36, f'{high:.5g}', 'end') + label(90, 224, f'{low:.5g}', 'end')
        + label(100, 246, f'{x[0]:.5g}', 'start') + label(580, 246, f'{x[-1]:.5g}', 'end')
        + ''.join(lines) + '</svg><div class="plot-x">' + labels['x_label'] + '</div>'
        '<label>' + labels['parameter'] + ' <output aria-live="polite">' + names[0] + '</output>'
        '<input type="range" min="0" max="' + str(len(series)-1) + '" step="1" value="0" '
        'aria-valuetext="' + names[0] + '" hidden></label>' + after + '</figure>'
    )


def prepare(data, base, source_list, fragment, text, content):
    """Validate the entire v3 draft before rendering or entering a write lock."""
    if not isinstance(data, dict) or type(data.get('schema_version')) is not int or data['schema_version'] != 3:
        raise ValueError('Lecture notes require schema_version 3')
    if set(data) - ROOT_FIELDS:
        raise ValueError('Unsupported note metadata; learner evidence belongs to the planner')
    if not isinstance(data.get('kind'), str) or data['kind'] not in {'lesson', 'chapter', 'course'}:
        raise ValueError('Version 3 kind must be lesson, chapter or course')
    title = text(data.get('course'), 'course') + ' · ' + text(data.get('unit'), 'unit')
    scope = text(data.get('scope'), 'scope')
    sources = source_list(data)
    source_paths = {source['path'] for source in sources}
    items = data.get('items')
    if not isinstance(items, list) or not items:
        raise ValueError('items must contain taught sections')
    references = None
    if 'terms' in data or 'equations' in data:
        spec = importlib.util.spec_from_file_location('lecture_references', Path(__file__).with_name('lecture_references.py'))
        reference_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reference_module)
        references = reference_module.Registry(data, items, source_paths, base, fragment, text, content.anchor)

    def section_fragment(value, section_id, field):
        if references:
            return references.fragment(value, section_id, field)
        lbl = (str(section_id) + '.' + field) if section_id else field
        return fragment(value, base, label=lbl, forbid_links=(field == 'quiz_option_html'))

    seen, prepared = set(), []
    for item in items:
        if not isinstance(item, dict) or not REQUIRED_ITEM_FIELDS <= set(item) or set(item) - ITEM_FIELDS:
            raise ValueError('Lecture sections require id/title/source/source_refs/body_html/summary_html')
        text(item['id'], 'section id')
        if item['id'] in seen:
            raise ValueError('Duplicate section id')
        seen.add(item['id'])
        item_title = text(item['title'], 'section title')
        source = text(item['source'], 'source locator')
        refs = item['source_refs']
        if not isinstance(refs, list) or not refs or any(not isinstance(ref, str) or ref not in source_paths for ref in refs):
            raise ValueError('source_refs must refer to declared module feedback')
        body = section_fragment(item['body_html'], item['id'], 'body_html')
        if 'trajectory_plot' in item:
            body += trajectory_plot(item['trajectory_plot'], text)
        if 'parameter_plot' in item:
            body += parameter_plot(item['parameter_plot'], text)
        summary = section_fragment(item['summary_html'], item['id'], 'summary_html')
        recall = item.get('recall', [])
        if not isinstance(recall, list):
            raise ValueError('recall must be a list')
        prompts = [text(prompt, 'recall prompt') for prompt in recall]
        for key in ('aliases', 'related'):
            values = item.get(key, [])
            if not isinstance(values, list):
                raise ValueError(key + ' must be a string list')
            for value in values:
                text(value, key)
        hints = item.get('hints', [])
        if not isinstance(hints, list):
            raise ValueError('hints must contain title/html objects')
        hint_panels = []
        for hint in hints:
            if not isinstance(hint, dict) or set(hint) != {'title', 'html'}:
                raise ValueError('hints must contain title/html objects')
            hint_panels.append((text(hint['title'], 'hint title'), section_fragment(hint['html'], item['id'], 'hint_html')))
        answer = section_fragment(item['answer_html'], item['id'], 'answer_html') if 'answer_html' in item else ''
        if (hint_panels or answer) and not prompts:
            raise ValueError('Hints and reference answers require a recall prompt')
        supplement = section_fragment(item['supplement_html'], item['id'], 'supplement_html') if 'supplement_html' in item else ''
        if 'supplement_title' in item and not supplement:
            raise ValueError('supplement_title requires supplement_html')
        supplement_title = text(item.get('supplement_title', '补充说明'), 'supplement title')
        basis = ''
        if 'exam_basis' in item or 'exam_reference' in item:
            basis_key = item.get('exam_basis')
            if not isinstance(basis_key, str) or basis_key not in BASES:
                raise ValueError('Exam expressions require a declared basis')
            if basis_key != 'reference' and not any(source['module'] == 'exam-analysis' and source['path'] in refs for source in sources):
                raise ValueError('Exam requirements/past papers require exam-analysis feedback')
            basis = '<p class="source-note">' + BASES[basis_key] + ' · ' + text(item.get('exam_reference'), 'exam reference') + '</p>'
        search_aliases = list(item.get('aliases', []))
        if references:
            for term in references.terms.values():
                if term['section_id'] == item['id']:
                    search_aliases.extend([term['term_zh'], term['term_en'], *term.get('aliases', [])])
        prepared.append(dict(item=item, title=item_title, source=source, body=body, search_aliases=search_aliases,
                             summary=summary, prompts=prompts, hints=hint_panels,
                             answer=answer, supplement=supplement,
                             supplement_title=supplement_title, basis=basis))
    if not isinstance(data.get('coverage'), list) or not data['coverage']:
        raise ValueError('Version 3 notes require a feedback-topic coverage inventory')
    coverage = content.validate(data, source_paths)
    for entry in coverage:
        for key in ('id', 'topic', 'reason', 'source_location'):
            if key in entry:
                text(entry[key], 'coverage ' + key)
    lesson_links = data.get('lesson_links', [])
    if not isinstance(lesson_links, list):
        raise ValueError('lesson_links must be a list')
    links = []
    for link in lesson_links:
        if not isinstance(link, dict) or set(link) != {'title', 'path'}:
            raise ValueError('Lesson links require title and path')
        path = _safe_lesson_link_path(link['path'])
        links.append('<li><a href="' + escape(path, quote=True) + '">' + text(link['title'], 'lesson link title') + '</a></li>')
    intro = section_fragment(data['intro_html'], None, 'intro_html') if 'intro_html' in data else ''
    section_by_id = {entry['item']['id']: entry['item'] for entry in prepared}
    quiz_items = []
    if 'quiz' in data:
        raw_quiz = data['quiz']
        if not isinstance(raw_quiz, list):
            raise ValueError('quiz must be a list of concept checks')
        seen_quiz = set()
        for q in raw_quiz:
            if not isinstance(q, dict) or not QUIZ_REQUIRED <= set(q) or set(q) - QUIZ_FIELDS:
                raise ValueError('Quiz items require id, section_id, source_refs, prompt_html, options and explanation_html')
            qid = text(q['id'], 'quiz id')
            if qid in seen_quiz:
                raise ValueError('Duplicate quiz id')
            seen_quiz.add(qid)
            sid = q['section_id']
            if not isinstance(sid, str) or sid not in section_by_id:
                raise ValueError('Quiz section_id must identify an included section')
            qrefs = q['source_refs']
            if not isinstance(qrefs, list) or not qrefs or any(not isinstance(r, str) or r not in source_paths for r in qrefs):
                raise ValueError('Quiz source_refs must identify declared feedback')
            if not set(qrefs) & set(section_by_id[sid]['source_refs']):
                raise ValueError('Quiz item and its section must share feedback provenance')
            raw_opts = q['options']
            if not isinstance(raw_opts, list) or not 2 <= len(raw_opts) <= 6:
                raise ValueError('Quiz options must contain 2 to 6 items')
            seen_opt = set()
            options = []
            correct_count = 0
            for opt in raw_opts:
                if not isinstance(opt, dict) or set(opt) != QUIZ_OPTION_FIELDS:
                    raise ValueError('Quiz option requires id, html, correct and rationale_html')
                oid = text(opt['id'], 'quiz option id')
                if oid in seen_opt:
                    raise ValueError('Duplicate quiz option id')
                seen_opt.add(oid)
                if type(opt['correct']) is not bool:
                    raise ValueError('Quiz option correct must be boolean')
                if opt['correct']:
                    correct_count += 1
                options.append({
                    'id': oid,
                    'html': section_fragment(opt['html'], sid, 'quiz_option_html'),
                    'correct': opt['correct'],
                    'rationale': section_fragment(opt['rationale_html'], sid, 'quiz_rationale_html'),
                })
            if correct_count != 1:
                raise ValueError('Note concept quiz requires exactly 1 correct option')
            qhints = []
            if 'hints' in q:
                if not isinstance(q['hints'], list) or not 1 <= len(q['hints']) <= 3:
                    raise ValueError('Quiz hints must contain 1 to 3 items')
                for h in q['hints']:
                    if not isinstance(h, dict) or set(h) != {'title', 'html'}:
                        raise ValueError('Quiz hints must contain title/html objects')
                    qhints.append((text(h['title'], 'quiz hint title'), section_fragment(h['html'], sid, 'quiz_hint_html')))
            quiz_items.append({
                'id': qid,
                'section_id': sid,
                'prompt': section_fragment(q['prompt_html'], sid, 'quiz_prompt_html'),
                'options': options,
                'hints': qhints,
                'explanation': section_fragment(q['explanation_html'], sid, 'quiz_explanation_html'),
            })
    term_counts = {}
    eq_counts = {}
    if references:
        references.finish()
        for term in references.terms.values():
            sid = term['section_id']
            term_counts[sid] = term_counts.get(sid, 0) + 1
        for eq in references.equations.values():
            sid = eq['section_id']
            eq_counts[sid] = eq_counts.get(sid, 0) + 1
    return dict(title=title, scope=scope, sources=sources, coverage=coverage,
                sections=prepared, lesson_links=links, intro=intro,
                terminology=references.glossary_html() if references else '',
                term_counts=term_counts, eq_counts=eq_counts,
                quiz=quiz_items)


def validate_for_publish(data, source_list, text, content, helper, raw_math):
    """Check all v3 fields and safe markup without needing the original asset folder.

    Embedded images receive the same byte checks as rendering. The existing API
    has no asset base path, so legacy local files retain syntax-only validation
    here; rendering resolves and checks those files before embedding them.
    """
    validator = helper('lecture_publish_fragments', 'render_review.py')
    note_html_tags = set(validator.HTML_TAGS) | {'figure', 'figcaption', 'caption'}
    note_math_attrs = set(validator.MATH_ATTRS) | {'form'}
    note_html_attrs = {tag: (set(validator.HTML_ATTRS.get(tag, set())) | {'lang'}) for tag in note_html_tags}

    image_spec = importlib.util.spec_from_file_location('publish_note_images', Path(__file__).with_name('note_images.py'))
    images = importlib.util.module_from_spec(image_spec)
    image_spec.loader.exec_module(images)

    def image_path(value, _base):
        return images.validate_reference(value)

    def check_fragment(value, base, *, label=None, forbid_links=False):
        return validator.render_fragment(
            value, base,
            html_tags=note_html_tags,
            html_attrs=note_html_attrs,
            math_attrs=note_math_attrs,
            image_loader=image_path,
            strict_code_math=True,
            check_mo_form=True,
            forbid_links=forbid_links,
            label=label,
        )

    prepare(data, Path('.'), source_list, check_fragment, text, content)


def render(data, base, source_list, fragment, text, content):
    prepared = prepare(data, base, source_list, fragment, text, content)
    by_id = {section['item']['id']: section for section in prepared['sections']}
    full, summaries, recall_tasks, toc = [], [], [], []

    def back_link(anchor, label='返回正文'):
        return '<a href="#' + anchor + '" data-open-section="' + anchor + '">' + label + '</a>'

    for section_number, section in enumerate(prepared['sections'], 1):
        item = section['item']
        anchor = content.anchor(item['id'])
        toc.append('<li><a href="#' + anchor + '" data-recall-label="第 ' + str(section_number) + ' 节">' + section['title'] + '</a></li>')
        aliases = escape(' '.join(section['search_aliases']), quote=True)
        body = '<section class="note-section" id="' + anchor + '" data-search-aliases="' + aliases + '"><h2>' + section['title'] + '</h2>'
        body += section['basis'] + section['body']
        if section['supplement']:
            body += '<details class="supplement"><summary>' + section['supplement_title'] + '</summary><div>' + section['supplement'] + '</div></details>'
        if item.get('related'):
            related = '、'.join(back_link(content.anchor(ref), by_id[ref]['title']) for ref in item['related'])
            body += '<p class="source-note">相关小节：' + related + '</p>'
        body += '<p class="source-note">来源：' + section['source'] + '</p></section>'
        full.append(body)
        summaries.append('<section class="summary-section"><h2>' + section['title'] + '</h2>' + section['summary'] + '<p>' + back_link(anchor, '阅读这一节的完整解释') + '</p></section>')
        if section['prompts']:
            # A neutral label keeps an answer-bearing section title out of recall prompts.
            recall_ver = hashlib.sha256(
                json.dumps(
                    {'prompts': section['prompts'], 'answer': section['answer'], 'hints': section['hints']},
                    ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                ).encode('utf-8')
            ).hexdigest()[:12]
            task = '<section class="recall-task" data-recall-id="' + escape(item['id'], quote=True) + '" data-recall-version="' + recall_ver + '" data-recall-title="' + escape(item['title'].strip(), quote=True) + '" data-recall-source="' + escape(item['source'].strip(), quote=True) + '"><h2>回忆 ' + str(len(recall_tasks) + 1) + '</h2><ol>' + ''.join('<li data-recall-question>' + prompt + '</li>' for prompt in section['prompts']) + '</ol>'
            if section['hints']:
                hint_ids = []
                task += '<div class="hint-set">'
                for hint_number, (hint_title, hint_html) in enumerate(section['hints'], 1):
                    hint_id = anchor + '-hint-' + str(hint_number)
                    hint_ids.append(hint_id)
                    task += '<div class="hint" id="' + hint_id + '" hidden><h3>' + hint_title + '</h3>' + hint_html + '</div>'
                task += '<button type="button" data-reveal-hint="' + hint_ids[0] + '" aria-controls="' + ' '.join(hint_ids) + '" aria-expanded="false">看一条提示</button></div>'
            if section['answer']:
                task += '<details class="answer"><summary>核对参考答案</summary><div>' + section['answer'] + '</div></details>'
            task += '<div class="recall-task-foot">' + back_link(anchor, '回到正文核对')
            task += '<div class="recall-triage" role="group" aria-label="本次回忆自评"><button type="button" class="ghost-btn tutor-ask-btn" data-note-tutor-prompt>' + ICONS['message'] + '<span>复制追问给 AI 教师</span></button><button type="button" class="triage-btn" data-recall-mark="review">需再回看</button><button type="button" class="triage-btn" data-recall-mark="known">顺畅复述</button></div></div>'
            task += '<textarea class="tutor-prompt-fallback" data-note-tutor-fallback rows="3" readonly hidden aria-label="可复制给 AI 教师的回忆追问提示词"></textarea></section>'
            recall_tasks.append(task)
    if prepared['terminology']:
        full.append(prepared['terminology'])
        toc.append('<li><a href="#note-terms" data-note-target="note-terms">术语与符号速查</a></li>')
    if prepared['lesson_links']:
        heading = {'lesson': '相关笔记', 'chapter': '本章课笔记', 'course': '章节笔记索引'}[data['kind']]
        full.append('<section class="note-index"><h2>' + heading + '</h2><ul>' + ''.join(prepared['lesson_links']) + '</ul></section>')
    pending = ['<li><strong>' + text(entry['topic'], 'pending topic') + '</strong>：' + text(entry['reason'], 'pending reason') + '</li>'
               for entry in prepared['coverage'] if entry['status'] in {'omitted', 'unresolved'}]
    if pending:
        full.append('<section class="pending"><h2>本次未展开的内容</h2><ul>' + ''.join(pending) + '</ul></section>')
    if recall_tasks:
        recall_html = (
            '<div class="recall-bar">'
            '<div class="segmented" role="group" aria-label="回忆浏览方式">'
            '<button type="button" class="seg-btn" data-recall-layout="list" aria-pressed="true">列表浏览</button>'
            '<button type="button" class="seg-btn" data-recall-layout="deck" aria-pressed="false">闪卡专注</button>'
            '</div>'
            '<div class="recall-meta">'
            '<span class="recall-progress" data-recall-progress>0 / ' + str(len(recall_tasks)) + ' 顺畅复述</span>'
            '<button type="button" class="ghost-btn" data-recall-filter="review" aria-pressed="false">只看需再回看</button>'
            '</div>'
            '</div>'
            '<p class="recall-honest-note">本页自查仅用于本次复习，不记作课程掌握。</p>'
            '<div class="recall-deck">' + ''.join(recall_tasks) + '</div>'
            '<div class="recall-deck-nav" data-recall-deck-nav hidden>'
            '<button type="button" class="ghost-btn" data-recall-prev>上一张 (←)</button>'
            '<span class="recall-deck-pos" data-recall-deck-pos>1 / ' + str(len(recall_tasks)) + '</span>'
            '<button type="button" class="ghost-btn" data-recall-next>下一张 (→)</button>'
            '</div>'
        )
    else:
        recall_html = '<p>本次没有单独整理回忆题。可阅读正文或切换到精简视图复习。</p>'
    quiz_panel_html = ''
    quiz_button_html = ''
    if prepared['quiz']:
        quiz_button_html = '<button type="button" class="seg-btn" data-view-choice="quiz" aria-pressed="false">概念自测</button>'
        quiz_cards = []
        letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
        for qnum, q in enumerate(prepared['quiz'], 1):
            sec_anchor = content.anchor(q['section_id'])
            sec_title = by_id[q['section_id']]['title']
            opts_html = []
            for oidx, opt in enumerate(q['options']):
                marker = letters[oidx] if oidx < len(letters) else str(oidx + 1)
                opts_html.append(
                    '<div class="nq-opt" data-nq-opt="' + opt['id'] + '" data-correct="' + ('true' if opt['correct'] else 'false') + '">'
                    '<button type="button" class="nq-opt-btn" data-nq-pick aria-pressed="false">'
                    '<span class="nq-key" aria-hidden="true">' + marker + '</span>'
                    '<span class="nq-label">' + opt['html'] + '</span>'
                    '<span class="nq-badge" data-nq-badge hidden></span>'
                    '</button>'
                    '<div class="nq-rationale" data-nq-rationale hidden>' + opt['rationale'] + '</div>'
                    '</div>'
                )
            qhints_html = ''
            if q['hints']:
                hint_divs = ''.join('<div class="hint" hidden><h4>' + ht + '</h4>' + hh + '</div>' for ht, hh in q['hints'])
                qhints_html = '<div class="nq-hints">' + hint_divs + '<button type="button" class="ghost-btn" data-nq-hint>看一条提示</button></div>'
            quiz_cards.append(
                '<section class="note-quiz-item" data-nq-item data-nq-id="' + q['id'] + '">'
                '<div class="nq-head"><span class="nq-num">第 ' + str(qnum) + ' 题</span><span class="nq-sec" hidden>' + sec_title + '</span></div>'
                '<div class="nq-prompt">' + q['prompt'] + '</div>'
                + qhints_html +
                '<div class="nq-options">' + ''.join(opts_html) + '</div>'
                '<div class="nq-explain" data-nq-explain hidden>'
                '<p class="nq-verdict" data-nq-verdict role="status"></p>'
                '<div class="nq-explain-body">' + q['explanation'] + '</div>'
                '<div class="nq-explain-foot">' + back_link(sec_anchor, '回到正文核对') + '<button type="button" class="ghost-btn tutor-ask-btn" data-note-tutor-prompt>' + ICONS['message'] + '<span>复制追问给 AI 教师</span></button></div>'
                '<textarea class="tutor-prompt-fallback" data-note-tutor-fallback rows="3" readonly hidden aria-label="可复制给 AI 教师的自测追问提示词"></textarea>'
                '</div>'
                '</section>'
            )
        quiz_panel_html = (
            '<div class="view-panel" data-panel="quiz" hidden>'
            '<div class="nq-bar">'
            '<span class="nq-score" data-nq-score role="status">已完成 0 / ' + str(len(prepared['quiz'])) + '</span>'
            '<div class="nq-actions">'
            '<button type="button" class="ghost-btn" data-nq-retry-missed>只重做错题</button>'
            '<button type="button" class="ghost-btn" data-nq-show-all hidden>显示全部题目</button>'
            '<button type="button" class="ghost-btn" data-nq-reset>重置自测</button>'
            '</div>'
            '</div>'
            + ''.join(quiz_cards) +
            '</div>'
        )
    css = (ASSETS / 'lecture.css').read_text(encoding='utf-8')
    script = (ASSETS.parents[1] / 'study-planner/assets/math-copy.js').read_text(encoding='utf-8') + '\n' + (ASSETS / 'lecture.js').read_text(encoding='utf-8')
    script_hash = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    csp = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'sha256-" + script_hash + "'; base-uri 'none'; form-action 'none'"
    versions = json.dumps(prepared['sources'], ensure_ascii=False)
    mapping = json.dumps(prepared['coverage'], ensure_ascii=False)
    intro = '<div class="intro">' + prepared['intro'] + '</div>' if prepared['intro'] else ''
    controls = (
        '<div class="toolbar">'
        '<div class="view-switch segmented" role="group" aria-label="阅读视图">'
        '<button type="button" class="seg-btn" data-view-choice="full" aria-pressed="true">完整正文</button>'
        '<button type="button" class="seg-btn" data-view-choice="summary" aria-pressed="false">精简复习</button>'
        '<button type="button" class="seg-btn" data-view-choice="recall" aria-pressed="false">回忆</button>'
        + quiz_button_html +
        '</div>'
        '<div class="toolbar-utilities">'
        '<div class="font-controls" role="group" aria-label="字号调节">'
        '<button type="button" class="util-btn" id="font-dec" aria-label="减小字号">A-</button>'
        '<button type="button" class="util-btn" id="font-inc" aria-label="增大字号">A+</button>'
        '</div>'
        '<button type="button" class="util-btn" id="theme-toggle" aria-pressed="false">' + ICONS['sun'] + '<span>深色</span></button>'
        '<button type="button" class="util-btn" id="print-notes">' + ICONS['printer'] + '<span>打印 / 保存 PDF</span></button>'
        '</div>'
        '</div>'
    )
    search = '<details id="reading-tools"><summary>查找正文 (⌘K)</summary><label for="chapter-search">关键词</label><input id="chapter-search" type="search" placeholder="中文、英文术语或正文关键词" autocomplete="off"/><p id="search-status" role="status" aria-live="polite">输入关键词筛选正文小节；清空搜索可恢复全文。</p></details>'
    sidebar = '<aside class="sidebar"><details id="chapter-contents" open><summary>正文目录</summary><nav id="chapter-nav" aria-label="笔记目录"><ul>' + ''.join(toc) + '</ul></nav></details></aside>'
    term_counts = prepared.get('term_counts', {})
    eq_counts = prepared.get('eq_counts', {})
    has_structure = any(s['item'].get('related') for s in prepared['sections']) or bool(term_counts) or bool(eq_counts)
    concept_map_html = ''
    if len(prepared['sections']) >= 2 and has_structure:
        map_nodes = []
        for idx, section in enumerate(prepared['sections'], 1):
            item = section['item']
            sid = item['id']
            anchor = content.anchor(sid)
            stats = []
            if term_counts.get(sid):
                stats.append(str(term_counts[sid]) + ' 个术语')
            if eq_counts.get(sid):
                stats.append(str(eq_counts[sid]) + ' 个公式')
            meta = '<p class="concept-meta">' + ' · '.join(stats) + '</p>' if stats else ''
            rel_html = ''
            if item.get('related'):
                rel_links = '、'.join(back_link(content.anchor(ref), by_id[ref]['title']) for ref in item['related'])
                rel_html = '<p class="concept-related">关联：' + rel_links + '</p>'
            map_nodes.append(
                '<li class="concept-node">'
                '<div class="concept-node-head"><span class="concept-idx">' + str(idx) + '</span>'
                '<a href="#' + anchor + '" data-open-section="' + anchor + '">' + section['title'] + '</a></div>'
                + meta + rel_html +
                '</li>'
            )
        concept_map_html = (
            '<details class="concept-map" open>'
            '<summary>本章知识脉络图</summary>'
            '<ol class="concept-map-grid">' + ''.join(map_nodes) + '</ol>'
            '</details>'
        )
    summary_panel_body = concept_map_html + ''.join(summaries)
    panels = '<div id="chapter-content"><article class="view-panel" data-panel="full">' + ''.join(full) + '</article><div class="view-panel" data-panel="summary" hidden>' + summary_panel_body + '</div><div class="view-panel" data-panel="recall" hidden>' + recall_html + '</div>' + quiz_panel_html + '</div>'
    key_seed = data['course'] + '::' + data['unit'] + ('' if data.get('kind') == 'chapter' else '::' + str(data.get('kind', '')))
    storage_key = 'lecture-notes-' + hashlib.sha256(key_seed.encode('utf-8')).hexdigest()[:16]
    return '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="' + escape(csp, quote=True) + '"><meta name="feedback-versions" content="' + escape(versions, quote=True) + '"><meta name="note-coverage" content="' + escape(mapping, quote=True) + '"><title>' + prepared['title'] + '</title><style>' + css + '</style></head><body data-view="full" data-storage-key="' + storage_key + '"><div class="reading-progress" aria-hidden="true"><div class="reading-progress-bar" id="reading-progress-bar"></div></div><a class="skip-link" href="#chapter-content">跳到笔记正文</a><main class="notebook"><header class="chapter-header"><h1>' + prepared['title'] + '</h1><p class="subtitle">' + prepared['scope'] + '</p>' + intro + controls + search + '</header><div class="page-layout">' + sidebar + panels + '</div><footer class="chapter-footer"><p>可离线阅读。打印时包含完整正文和补充说明；结束打印后恢复原来的阅读视图。</p></footer><button type="button" id="back-to-top" class="back-to-top" hidden>' + ICONS['up'] + '<span>顶部</span></button></main><script>' + script + '</script></body></html>'
