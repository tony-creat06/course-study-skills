#!/usr/bin/env python3
"""Render interactive exam-prep quizzes and flashcards as offline HTML with native MathML."""
import argparse
import base64
import hashlib
from html import escape
import importlib.util
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET


def helper(name, filename):
    path = Path(__file__).resolve().parents[2] / 'study-planner' / 'scripts' / filename
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


records = helper('quiz_records', 'course_records.py')
math_text = helper('quiz_math_text', 'math_text.py')
fragments = helper('quiz_fragments', 'render_review.py')
images = helper('quiz_passive_images', 'passive_images.py')
QUIZ_HTML_TAGS = set(fragments.HTML_TAGS) | {'figure', 'figcaption', 'caption'}
QUIZ_MATH_ATTRS = set(fragments.MATH_ATTRS) | {'form'}
QUIZ_HTML_ATTRS = {tag: (set(fragments.HTML_ATTRS.get(tag, set())) | {'lang'}) for tag in QUIZ_HTML_TAGS}

ASSETS = Path(__file__).resolve().parents[1] / 'assets'

ROOT_FIELDS = {
    'schema_version', 'course', 'unit', 'scope', 'mode_default',
    'time_limit_minutes', 'note_href', 'intro_html', 'questions', 'flashcards',
}
QUESTION_FIELDS = {
    'id', 'type', 'topic', 'ability', 'difficulty', 'origin', 'source',
    'note_href', 'note_anchor', 'prompt_html', 'options', 'placeholder', 'key_points',
    'model_answer_html', 'hints', 'explanation_html', 'citation_excerpt_html',
}
REQUIRED_QUESTION_FIELDS = {'id', 'type', 'topic', 'origin', 'source', 'prompt_html', 'explanation_html'}
OPTION_FIELDS = {'id', 'html', 'correct', 'rationale_html', 'misconception'}
REQUIRED_OPTION_FIELDS = {'id', 'html', 'correct', 'rationale_html'}
FLASHCARD_FIELDS = {'id', 'topic', 'source', 'note_href', 'note_anchor', 'front_html', 'back_html', 'hint_html'}
REQUIRED_FLASHCARD_FIELDS = {'id', 'topic', 'source', 'front_html', 'back_html'}

QUESTION_TYPES = {'single_choice': '单选题', 'multi_select': '多选题', 'short_answer': '简答 / 推导自测'}
ORIGINS = {
    'past-paper': '真题原题',
    'teacher-exercise': '老师习题',
    'variant': '有锚点变式',
    'self-authored': '自拟补充',
}
DIFFICULTIES = {'foundation': '基础', 'standard': '进阶', 'exam': '真题难度'}
HINT_LEVELS = {'L1': 'L1 定位检查', 'L2': 'L2 思路脚手架', 'L3': 'L3 关键跳步'}

ICONS = {
    'sun': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>',
    'printer': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/></svg>',
    'flag': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/></svg>',
    'lightbulb': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/></svg>',
    'book': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>',
    'shuffle': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="16 3 21 3 21 8"/><line x1="4" y1="20" x2="21" y2="3"/><polyline points="21 16 21 21 16 21"/><line x1="15" y1="15" x2="21" y2="21"/><line x1="4" y1="4" x2="9" y2="9"/></svg>',
    'copy': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>',
    'refresh': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>',
    'clock': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
    'message': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
}


def has_raw_math(value, *, in_code=False):
    return fragments.has_raw_math(value, strict=True, in_code=in_code)


def text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(label + ' must be a nonempty string')
    tok = fragments._find_raw_math_token(value, strict=True, in_code=False)
    if tok:
        raise ValueError('Raw LaTeX in ' + label + ' (near ' + repr(tok) + '); typeset formulas with MathML')
    return escape(value.strip(), quote=True)


def fragment(value, base, label='fragment', *, forbid_links=False):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(label + ' must be nonempty')
    return fragments.render_fragment(
        value, base,
        html_tags=QUIZ_HTML_TAGS,
        html_attrs=QUIZ_HTML_ATTRS,
        math_attrs=QUIZ_MATH_ATTRS,
        image_loader=images.image_data,
        strict_code_math=True,
        check_mo_form=True,
        forbid_links=forbid_links,
        label=label,
    )


def safe_note_href(value):
    if (not isinstance(value, str) or not value.strip() or not value.endswith('.html')
            or value.startswith('/') or '\\' in value or urlsplit(value).scheme
            or any(ch in value for ch in '?#<>"\' \t\r\n')):
        raise ValueError('note_href must be a local relative .html path')
    tail = value
    parent_hops = 0
    while tail.startswith('../'):
        tail = tail[3:]
        parent_hops += 1
        if parent_hops > 4:
            raise ValueError('note_href traverses too many parent directories')
    rel = Path(tail)
    if not tail or rel.is_absolute() or '..' in rel.parts or any(p.startswith('.') for p in rel.parts):
        raise ValueError('note_href cannot traverse parent directories')
    if parent_hops >= 2 and (not rel.parts or rel.parts[0] != 'notes'):
        raise ValueError('Multi-level parent note_href must target notes/ only')
    return value


def safe_anchor(value, label='note_anchor'):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_\-]+', value):
        raise ValueError(label + ' must match [A-Za-z0-9_-]+')
    return value


def note_link_html(note_href, note_anchor, label='回到对应笔记核对', header=False):
    if not note_href:
        return ''
    href = note_href + ('#' + note_anchor if note_anchor else '')
    extra_attr = ' data-header-note-link' if header else ''
    return (
        '<a class="note-backlink" href="' + escape(href, quote=True) + '"' + extra_attr + '>'
        + ICONS['book'] + '<span>' + escape(label) + '</span></a>'
    )


def validate_and_prepare(data, base):
    if not isinstance(data, dict) or type(data.get('schema_version')) is not int or data['schema_version'] != 1:
        raise ValueError('Interactive quiz requires schema_version 1')
    extra = set(data) - ROOT_FIELDS
    if extra:
        raise ValueError('Unsupported quiz metadata fields: ' + ', '.join(sorted(extra)))

    course = text(data.get('course'), 'course')
    unit = text(data.get('unit'), 'unit')
    scope = text(data.get('scope'), 'scope')
    mode_default = data.get('mode_default', 'practice')
    if not isinstance(mode_default, str) or mode_default not in {'practice', 'exam'}:
        raise ValueError('mode_default must be practice or exam')

    time_limit = data.get('time_limit_minutes')
    if time_limit is not None and (type(time_limit) is not int or not 1 <= time_limit <= 300):
        raise ValueError('time_limit_minutes must be an integer between 1 and 300')

    note_href = safe_note_href(data['note_href']) if 'note_href' in data else None
    intro_html = fragment(data['intro_html'], base, 'intro_html') if 'intro_html' in data else ''

    raw_questions = data.get('questions', [])
    raw_flashcards = data.get('flashcards', [])
    if not isinstance(raw_questions, list) or not isinstance(raw_flashcards, list):
        raise ValueError('questions and flashcards must be lists')
    if not raw_questions and not raw_flashcards:
        raise ValueError('Quiz must include at least one question or flashcard')

    seen_qids = set()
    questions = []
    topics = []
    for index, raw in enumerate(raw_questions, 1):
        if not isinstance(raw, dict):
            raise ValueError('Each question must be an object')
        if not REQUIRED_QUESTION_FIELDS <= set(raw):
            missing = sorted(REQUIRED_QUESTION_FIELDS - set(raw))
            raise ValueError('Missing question fields: ' + ', '.join(missing))
        extra_q = set(raw) - QUESTION_FIELDS
        if extra_q:
            raise ValueError('Unsupported question fields: ' + ', '.join(sorted(extra_q)))
        qid = text(raw['id'], 'question id')
        if qid in seen_qids:
            raise ValueError('Duplicate question id: ' + qid)
        seen_qids.add(qid)

        qtype = raw['type']
        if not isinstance(qtype, str) or qtype not in QUESTION_TYPES:
            raise ValueError('Unsupported question type: ' + str(qtype))
        origin = raw['origin']
        if not isinstance(origin, str) or origin not in ORIGINS:
            raise ValueError('Unsupported question origin: ' + str(origin))
        difficulty = raw.get('difficulty', 'standard')
        if not isinstance(difficulty, str) or difficulty not in DIFFICULTIES:
            raise ValueError('Unsupported question difficulty: ' + str(difficulty))

        topic = text(raw['topic'], 'question topic')
        if topic not in topics:
            topics.append(topic)
        ability = text(raw['ability'], 'question ability') if 'ability' in raw else ''
        source = text(raw['source'], 'question source')
        q_note_href = safe_note_href(raw['note_href']) if 'note_href' in raw else ''
        anchor = safe_anchor(raw['note_anchor']) if 'note_anchor' in raw else ''
        prompt = fragment(raw['prompt_html'], base, f'question {qid} prompt_html')
        explanation = fragment(raw['explanation_html'], base, f'question {qid} explanation_html')
        citation = fragment(raw['citation_excerpt_html'], base, f'question {qid} citation_excerpt_html') if 'citation_excerpt_html' in raw else ''

        hints = []
        if 'hints' in raw:
            raw_hints = raw['hints']
            if not isinstance(raw_hints, list) or not 1 <= len(raw_hints) <= 4:
                raise ValueError('hints must contain 1 to 4 entries')
            for hint in raw_hints:
                if not isinstance(hint, dict) or not {'title', 'html'} <= set(hint) or set(hint) - {'title', 'html', 'level'}:
                    raise ValueError('Each hint requires title, html and optional level')
                level = hint.get('level')
                if level is not None and (not isinstance(level, str) or level not in HINT_LEVELS):
                    raise ValueError('hint level must be L1, L2 or L3')
                hints.append({
                    'title': text(hint['title'], 'hint title'),
                    'html': fragment(hint['html'], base, 'hint html'),
                    'level': level or '',
                })

        options = []
        model_answer = ''
        key_points = []
        placeholder = ''
        if qtype in {'single_choice', 'multi_select'}:
            if 'model_answer_html' in raw or 'key_points' in raw or 'placeholder' in raw:
                raise ValueError('Choice questions cannot declare short_answer fields')
            raw_options = raw.get('options')
            if not isinstance(raw_options, list) or not 2 <= len(raw_options) <= 8:
                raise ValueError('Choice questions require 2 to 8 options')
            seen_oids = set()
            correct_count = 0
            for opt in raw_options:
                if not isinstance(opt, dict) or not REQUIRED_OPTION_FIELDS <= set(opt) or set(opt) - OPTION_FIELDS:
                    raise ValueError('Each option requires id, html, correct and rationale_html')
                oid = text(opt['id'], 'option id')
                if oid in seen_oids:
                    raise ValueError('Duplicate option id in question ' + qid)
                seen_oids.add(oid)
                if type(opt['correct']) is not bool:
                    raise ValueError('Option correct must be boolean')
                if opt['correct']:
                    correct_count += 1
                misconception = text(opt['misconception'], 'option misconception') if 'misconception' in opt else ''
                options.append({
                    'id': oid,
                    'html': fragment(opt['html'], base, f'question {qid} option {oid} html', forbid_links=True),
                    'correct': opt['correct'],
                    'rationale_html': fragment(opt['rationale_html'], base, f'question {qid} option {oid} rationale_html'),
                    'misconception': misconception,
                })
            if qtype == 'single_choice' and correct_count != 1:
                raise ValueError('single_choice requires exactly 1 correct option')
            if qtype == 'multi_select' and correct_count < 1:
                raise ValueError('multi_select requires at least 1 correct option')
        else:
            if 'options' in raw:
                raise ValueError('short_answer cannot declare options')
            model_answer = fragment(raw.get('model_answer_html'), base, 'model_answer_html')
            if 'placeholder' in raw:
                placeholder = text(raw['placeholder'], 'placeholder')
            if 'key_points' in raw:
                raw_kp = raw['key_points']
                if not isinstance(raw_kp, list) or not raw_kp:
                    raise ValueError('key_points must be a nonempty list')
                key_points = [fragment(kp, base, 'key_point') for kp in raw_kp]

        questions.append({
            'number': index,
            'id': qid,
            'type': qtype,
            'topic': topic,
            'ability': ability,
            'difficulty': difficulty,
            'origin': origin,
            'source': source,
            'note_href': q_note_href,
            'note_anchor': anchor,
            'prompt': prompt,
            'options': options,
            'model_answer': model_answer,
            'key_points': key_points,
            'placeholder': placeholder or '在此先写出你的思路、关键步骤或答案要点（仅保存在本地浏览器，不自动上传）…',
            'hints': hints,
            'explanation': explanation,
            'citation': citation,
        })

    seen_fids = set()
    flashcards = []
    for index, raw in enumerate(raw_flashcards, 1):
        if not isinstance(raw, dict) or not REQUIRED_FLASHCARD_FIELDS <= set(raw) or set(raw) - FLASHCARD_FIELDS:
            raise ValueError('Flashcards require id, topic, source, front_html and back_html')
        fid = text(raw['id'], 'flashcard id')
        if fid in seen_fids:
            raise ValueError('Duplicate flashcard id: ' + fid)
        seen_fids.add(fid)
        flashcards.append({
            'number': index,
            'id': fid,
            'topic': text(raw['topic'], 'flashcard topic'),
            'source': text(raw['source'], 'flashcard source'),
            'note_href': safe_note_href(raw['note_href']) if 'note_href' in raw else '',
            'note_anchor': safe_anchor(raw['note_anchor'], 'flashcard note_anchor') if 'note_anchor' in raw else '',
            'front': fragment(raw['front_html'], base, 'front_html'),
            'back': fragment(raw['back_html'], base, 'back_html'),
            'hint': fragment(raw['hint_html'], base, 'hint_html') if 'hint_html' in raw else '',
        })

    return {
        'course': course,
        'unit': unit,
        'title': course + ' · ' + unit,
        'scope': scope,
        'mode_default': mode_default,
        'time_limit': time_limit,
        'note_href': note_href,
        'intro': intro_html,
        'questions': questions,
        'flashcards': flashcards,
        'topics': topics,
    }


def render_question(q, note_href, paper_prefix):
    meta_parts = [
        '<span class="q-type">' + QUESTION_TYPES[q['type']] + '</span>',
        '<span class="q-topic" data-q-topic>' + q['topic'] + '</span>',
        '<span class="q-origin">' + ORIGINS[q['origin']] + ' · ' + DIFFICULTIES[q['difficulty']] + '</span>',
    ]
    if q['ability']:
        meta_parts.append('<span class="q-ability" data-q-ability hidden>所测能力：' + q['ability'] + '</span>')

    paper_code = f'{paper_prefix}{q["number"]:02d}'
    internal_id_tag = (
        ' <span class="q-id-tag" data-q-id-tag hidden>[' + q['id'] + ']</span>'
        if q['id'] != paper_code else ''
    )

    header = (
        '<header class="q-head">'
        '<div class="q-head-top">'
        '<span class="q-num">第 <span class="q-pos">' + str(q['number']) + '</span> 题 '
        '<span class="q-code-tag" data-q-paper-code>[' + paper_code + ']</span>' + internal_id_tag + '</span>'
        '<div class="q-meta">' + ''.join(meta_parts) + '</div>'
        '<div class="q-head-actions">'
        '<button type="button" class="flag-btn uncertain-btn" data-uncertain-btn aria-pressed="false"><span>不稳/猜测</span></button>'
        '<button type="button" class="flag-btn" data-flag-btn aria-pressed="false">'
        + ICONS['flag'] + '<span>标星</span></button>'
        '</div>'
        '</div>'
        '<p class="retry-history-note" data-retry-history hidden></p>'
        '<p class="exam-prelocked-note" data-exam-prelocked-note hidden>本题此前已在练习模式展开解析，已锁定不计入本次模考独立尝试；如需整卷重考可使用顶部「重新做题」。</p>'
        '</header>'
    )

    body = '<div class="q-prompt">' + q['prompt'] + '</div>'

    hints_html = ''
    if q['hints']:
        hint_items = []
        for idx, h in enumerate(q['hints'], 1):
            label = HINT_LEVELS[h['level']] + ' · ' + h['title'] if h['level'] else h['title']
            hint_items.append(
                '<div class="hint-item" data-hint-item hidden>'
                '<h4>' + label + '</h4>' + h['html'] + '</div>'
            )
        hints_html = (
            '<div class="q-hints">'
            '<button type="button" class="hint-trigger" data-hint-btn aria-expanded="false">'
            + ICONS['lightbulb'] + '<span>提示 (0/' + str(len(q['hints'])) + ')</span></button>'
            '<div class="hint-list">' + ''.join(hint_items) + '</div>'
            '</div>'
        )

    interaction = ''
    if q['type'] in {'single_choice', 'multi_select'}:
        letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
        opts_html = []
        for idx, opt in enumerate(q['options']):
            marker = letters[idx] if idx < len(letters) else str(idx + 1)
            opts_html.append(
                '<div class="opt-item" data-opt-id="' + opt['id'] + '"'
                ' data-correct="' + ('true' if opt['correct'] else 'false') + '"'
                + (' data-misconception="' + opt['misconception'] + '"' if opt['misconception'] else '')
                + '>'
                '<button type="button" class="opt-btn" data-opt-btn aria-pressed="false">'
                '<span class="opt-key" aria-hidden="true">' + marker + '</span>'
                '<span class="opt-label">' + opt['html'] + '</span>'
                '<span class="opt-badge" data-opt-badge hidden></span>'
                '</button>'
                '<div class="opt-rationale" data-opt-rationale hidden>'
                '<p class="opt-rationale-tag">' + ('正确依据' if opt['correct'] else '误区分析') + '</p>'
                + opt['rationale_html']
                + '</div>'
                '</div>'
            )
        submit_row = ''
        if q['type'] == 'multi_select':
            submit_row = '<div class="q-submit-row"><button type="button" class="primary-btn" data-submit-multi>确认提交多选</button><span class="multi-hint">选出所有正确项后提交</span></div>'
        interaction = (
            '<div class="opt-list" role="group" aria-label="选项">'
            + ''.join(opts_html) + '</div>' + submit_row
            + '<div class="extra-rationales-bar" data-extra-rationales hidden>'
            '<button type="button" class="ghost-btn" data-toggle-all-rationales aria-pressed="false">展开其余选项分析</button>'
            '</div>'
        )
    else:
        kp_html = ''
        if q['key_points']:
            kp_items = ''.join(
                '<label class="kp-item"><input type="checkbox" data-kp-check><span>' + kp + '</span></label>'
                for kp in q['key_points']
            )
            kp_html = '<div class="kp-box"><h4>参考评分要点（勾选核对）</h4><div class="kp-list">' + kp_items + '</div></div>'
        interaction = (
            '<div class="sa-box">'
            '<label class="sa-label" for="sa-' + q['id'] + '">你的作答草稿</label>'
            '<textarea id="sa-' + q['id'] + '" class="sa-input" rows="4" data-sa-input placeholder="' + q['placeholder'] + '"></textarea>'
            '<p class="exam-sa-note" data-exam-sa-note hidden>模考中：草稿自动保存，点击「交卷并批改」后统一锁定并展开解析。</p>'
            '<div class="q-submit-row">'
            '<button type="button" class="primary-btn" data-reveal-sa>核对参考解析与评分点</button>'
            '</div>'
            '<div class="sa-reveal" data-sa-reveal hidden>'
            '<div class="sa-model"><h4>参考解析</h4>' + q['model_answer'] + '</div>'
            + kp_html +
            '<p class="sa-unattempted-note" data-sa-unattempted-note hidden>查看解析前未填写作答草稿，本轮已记录为「未尝试直接看解析」（无法自评为答对）。</p>'
            '<div class="sa-eval" role="group" aria-label="诚实自评">'
            '<span class="sa-eval-title">核对后自评：</span>'
            '<button type="button" class="eval-btn" data-self-eval="correct">思路与结论均对</button>'
            '<button type="button" class="eval-btn" data-self-eval="partial">部分正确</button>'
            '<button type="button" class="eval-btn" data-self-eval="incorrect">需要订正</button>'
            '</div>'
            '</div>'
            '</div>'
        )

    citation_html = ''
    if q['citation']:
        citation_html = (
            '<details class="citation-box">'
            '<summary>查看课程原文依据</summary>'
            '<div class="citation-body">' + q['citation'] + '</div>'
            '</details>'
        )

    backlink = note_link_html(q['note_href'] or note_href, q['note_anchor'])
    tutor_btn = '<button type="button" class="ghost-btn tutor-ask-btn" data-copy-tutor-prompt>' + ICONS['message'] + '<span>复制追问给 AI 教师</span></button>'
    explain_panel = (
        '<section class="q-explain" data-q-explain hidden>'
        '<div class="q-verdict" data-q-verdict role="status"></div>'
        '<div class="q-explain-body"><h4>深度解析</h4>' + q['explanation'] + '</div>'
        + citation_html +
        '<div class="q-source-row">'
        '<span class="source-loc">来源：' + q['source'] + '</span>'
        '<div class="source-actions">' + tutor_btn + backlink + '</div>'
        '</div>'
        '<textarea class="sa-input tutor-prompt-fallback" data-tutor-fallback rows="3" readonly hidden aria-label="可复制给 AI 教师的追问提示词"></textarea>'
        '</section>'
    )

    return (
        '<article class="quiz-card" tabindex="-1" data-question-card'
        ' data-qid="' + q['id'] + '"'
        ' data-paper-code="' + paper_code + '"'
        ' data-index="' + str(q['number']) + '"'
        ' data-type="' + q['type'] + '"'
        ' data-topic="' + q['topic'] + '"'
        ' data-origin="' + q['origin'] + '"'
        ' data-difficulty="' + q['difficulty'] + '"'
        ' data-source="' + q['source'] + '">'
        + header + body + hints_html + interaction + explain_panel +
        '</article>'
    )


def render_flashcards(flashcards, note_href):
    if not flashcards:
        return ''
    cards_html = []
    for fc in flashcards:
        hint_block = (
            '<div class="fc-hint">'
            '<button type="button" class="ghost-btn" data-fc-hint-btn aria-expanded="false">'
            + ICONS['lightbulb'] + '<span>看提示</span></button>'
            '<div class="fc-hint-body" data-fc-hint-body hidden>' + fc['hint'] + '</div>'
            '</div>'
        ) if fc['hint'] else ''
        backlink = note_link_html(fc['note_href'] or note_href, fc['note_anchor'])
        cards_html.append(
            '<article class="fc-card" data-fc-card data-fc-id="' + fc['id'] + '" data-topic="' + fc['topic'] + '">'
            '<div class="fc-top">'
            '<span class="fc-pos">' + str(fc['number']) + ' / ' + str(len(flashcards)) + '</span>'
            '<span class="fc-topic">' + fc['topic'] + '</span>'
            '</div>'
            '<div class="fc-front"><h3>思考与回忆</h3>' + fc['front'] + '</div>'
            + hint_block +
            '<div class="fc-reveal-bar">'
            '<button type="button" class="primary-btn" data-fc-flip aria-expanded="false">显示答案与来源</button>'
            '</div>'
            '<div class="fc-back" data-fc-back hidden>'
            '<h4>参考解答</h4>' + fc['back'] +
            '<div class="fc-triage" role="group" aria-label="记忆状态">'
            '<button type="button" class="triage-btn triage-retry" data-fc-mark="review">需再练 (1)</button>'
            '<button type="button" class="triage-btn triage-known" data-fc-mark="known">已熟悉 (2)</button>'
            '</div>'
            '<div class="q-source-row"><span class="source-loc">来源：' + fc['source'] + '</span><div class="source-actions"><button type="button" class="ghost-btn tutor-ask-btn" data-fc-tutor-prompt>' + ICONS['message'] + '<span>复制追问给 AI 教师</span></button>' + backlink + '</div></div>'
            '<textarea class="sa-input tutor-prompt-fallback" data-fc-tutor-fallback rows="3" readonly hidden aria-label="可复制给 AI 教师的闪卡追问提示词"></textarea>'
            '</div>'
            '</article>'
        )

    return (
        '<section id="flashcards-stage" class="fc-stage" hidden>'
        '<div class="fc-toolbar">'
        '<div class="fc-stats" data-fc-stats>已熟悉 0 / ' + str(len(flashcards)) + ' · 待加强 0</div>'
        '<div class="segmented" role="group" aria-label="闪卡筛选">'
        '<button type="button" class="seg-btn" data-fc-filter="all" aria-pressed="true">全部 (' + str(len(flashcards)) + ')</button>'
        '<button type="button" class="seg-btn" data-fc-filter="review" aria-pressed="false">只看需再练</button>'
        '</div>'
        '<button type="button" class="ghost-btn" data-fc-shuffle>' + ICONS['shuffle'] + '<span>乱序</span></button>'
        '</div>'
        '<div class="fc-deck">' + ''.join(cards_html) + '</div>'
        '<div class="empty-state" data-fc-empty hidden><p>当前筛选下没有待加强闪卡。</p><button type="button" class="ghost-btn" data-fc-show-all>显示全部闪卡</button></div>'
        '<div class="fc-nav">'
        '<button type="button" class="ghost-btn" data-fc-prev>上一张 (←)</button>'
        '<span class="fc-kbd-hint">快捷键：Space 翻卡 · H 提示 · 1 需再练 · 2 已熟悉</span>'
        '<button type="button" class="ghost-btn" data-fc-next>下一张 (→)</button>'
        '</div>'
        '</section>'
    )


def content_version(prepared):
    canonical = json.dumps(prepared, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:12]


def render_with_meta(data, base, *, scope=None):
    prepared = validate_and_prepare(data, base)
    has_q = bool(prepared['questions'])
    has_fc = bool(prepared['flashcards'])
    locations = {q['id']: q['number'] for q in prepared['questions']}
    paper_prefix = 'Q'
    while any(locations.get(f'{paper_prefix}{n:02d}', n) != n for n in locations.values()):
        paper_prefix = 'P' + paper_prefix
    # Changing the meaning of a printed number requires a new paper version.
    versioned_content = prepared if paper_prefix == 'Q' else dict(prepared, paper_prefix=paper_prefix)
    if scope:
        versioned_content = dict(versioned_content, study_scope=scope)
    quiz_version = content_version(versioned_content)
    base_key = 'quiz-studio-' + hashlib.sha256((prepared['course'] + '::' + prepared['unit']).encode('utf-8')).hexdigest()[:16]
    storage_key = base_key + ':' + quiz_version

    css = (ASSETS / 'quiz.css').read_text(encoding='utf-8')
    script = '\n'.join(path.read_text(encoding='utf-8') for path in (
        ASSETS.parents[1] / 'study-planner/assets/math-copy.js', ASSETS / 'quiz-retry.js', ASSETS / 'quiz.js',
    ))
    script_hash = base64.b64encode(hashlib.sha256(script.encode('utf-8')).digest()).decode()
    csp = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'sha256-" + script_hash + "'; base-uri 'none'; form-action 'none'"

    studio_switch = ''
    if has_q and has_fc:
        studio_switch = (
            '<div class="segmented" role="group" aria-label="学习模式">'
            '<button type="button" class="seg-btn" data-studio-tab="quiz" aria-pressed="true">交互测验 (' + str(len(prepared['questions'])) + ')</button>'
            '<button type="button" class="seg-btn" data-studio-tab="flashcards" aria-pressed="false">记忆闪卡 (' + str(len(prepared['flashcards'])) + ')</button>'
            '</div>'
        )

    quiz_controls = ''
    if has_q:
        timer_html = ''
        if prepared['time_limit']:
            timer_html = (
                '<button type="button" class="timer-pill" data-timer-toggle data-minutes="' + str(prepared['time_limit']) + '" aria-pressed="false" aria-label="开始或暂停倒计时" title="点击开始或暂停倒计时">'
                + ICONS['clock'] + '<span data-timer-display>' + f"{prepared['time_limit']:02d}:00" + '</span><span class="timer-cue" data-timer-cue>计时</span>'
                '</button>'
            )
        quiz_controls = (
            '<div class="segmented" role="group" aria-label="作答规则">'
            '<button type="button" class="seg-btn" data-mode-choice="practice" aria-pressed="' + ('true' if prepared['mode_default'] == 'practice' else 'false') + '">练习 · 即时解析</button>'
            '<button type="button" class="seg-btn" data-mode-choice="exam" aria-pressed="' + ('true' if prepared['mode_default'] == 'exam' else 'false') + '">模考 · 交卷评分</button>'
            '</div>'
            '<div class="segmented" role="group" aria-label="浏览方式">'
            '<button type="button" class="seg-btn" data-layout-choice="focus" aria-pressed="true">单题专注</button>'
            '<button type="button" class="seg-btn" data-layout-choice="all" aria-pressed="false">全卷浏览</button>'
            '</div>'
            + timer_html +
            '<button type="button" class="ghost-btn" data-shuffle-quiz>' + ICONS['shuffle'] + '<span>乱序</span></button>'
        )

    worksheet_btn = (
        '<button type="button" class="ghost-btn" id="print-worksheet">' + ICONS['printer'] + '<span>打印空白卷</span></button>'
        if has_q else ''
    )
    top_utilities = (
        '<div class="toolbar-utilities">'
        '<button type="button" class="ghost-btn" id="theme-toggle" aria-pressed="false">' + ICONS['sun'] + '<span>深色模式</span></button>'
        + worksheet_btn +
        '<button type="button" class="ghost-btn" id="print-quiz">' + ICONS['printer'] + '<span>打印解析版</span></button>'
        '<button type="button" class="ghost-btn" id="reset-progress">' + ICONS['refresh'] + '<span>重新做题</span></button>'
        '<button type="button" class="ghost-btn" id="erase-progress" title="永久删除本机这份测验的作答和草稿">清除本机记录</button>'
        '</div>'
    )

    topic_options = '<option value="all">全部主题 (' + str(len(prepared['questions'])) + ')</option>' + ''.join(
        '<option value="' + t + '">' + t + '</option>' for t in prepared['topics']
    )

    nav_pills = ''.join(
        '<button type="button" class="nav-pill" data-nav-qid="' + q['id'] + '" aria-label="第 ' + str(q['number']) + ' 题">'
        + str(q['number']) + '</button>'
        for q in prepared['questions']
    )

    quiz_stage = ''
    if has_q:
        cards = ''.join(render_question(q, prepared['note_href'], paper_prefix) for q in prepared['questions'])
        quiz_stage = (
            '<div id="quiz-stage" class="quiz-layout">'
            '<aside class="quiz-rail" aria-label="题目导航与筛选">'
            '<div class="rail-card">'
            '<div class="rail-progress-head">'
            '<span>作答进度</span>'
            '<strong data-progress-text>0 / ' + str(len(prepared['questions'])) + '</strong>'
            '</div>'
            '<div class="progress-track" aria-hidden="true"><div class="progress-fill" data-progress-fill></div></div>'
            '<div class="rail-filters">'
            '<label class="sr-only" for="topic-filter">按主题筛选</label>'
            '<select id="topic-filter" class="topic-select" data-topic-filter>' + topic_options + '</select>'
            '<div class="segmented rail-status-filter" role="group" aria-label="状态筛选">'
            '<button type="button" class="seg-btn" data-status-filter="all" aria-pressed="true">全部</button>'
            '<button type="button" class="seg-btn" data-status-filter="unanswered" aria-pressed="false">未答</button>'
            '<button type="button" class="seg-btn" data-status-filter="flagged" aria-pressed="false">错/标星</button>'
            '</div>'
            '</div>'
            '<div class="nav-grid" data-nav-grid>' + nav_pills + '</div>'
            '<div class="rail-actions">'
            '<button type="button" class="primary-btn full-width" data-exam-submit hidden>交卷并批改</button>'
            '<button type="button" class="ghost-btn full-width" data-open-summary>查看诊断报告</button>'
            '</div>'
            '</div>'
            '</aside>'
            '<div class="quiz-main">'
            '<div class="stage-banner" data-exam-banner hidden></div>'
            '<div class="stage-banner stage-banner-retry" data-retry-banner hidden><span data-retry-banner-text></span><button type="button" class="ghost-btn" data-exit-retry>退出重练 · 返回全卷</button></div>'
            '<div class="stage-banner stage-banner-warn" data-exam-confirm hidden><span data-exam-confirm-text></span><div class="banner-actions"><button type="button" class="primary-btn" data-confirm-exam-submit>确认交卷并锁定</button><button type="button" class="ghost-btn" data-cancel-exam-submit>继续作答</button></div></div>'
            '<div class="empty-state" data-quiz-empty hidden><p>当前筛选条件下没有题目。</p><button type="button" class="ghost-btn" data-clear-filters>显示全部题目</button></div>'
            '<div id="questions-container" class="questions-container">' + cards + '</div>'
            '<div class="focus-footer" data-focus-footer>'
            '<button type="button" class="ghost-btn" data-prev-q>上一题 (←)</button>'
            '<span class="kbd-hint">快捷键：1–8 选答案 · H 提示 · F 标星 · G 标为不稳 · ←/→ 切题</span>'
            '<button type="button" class="primary-btn" data-next-q>下一题 (→)</button>'
            '</div>'
            '<section id="diagnostic-summary" class="summary-panel" hidden>'
            '<div class="summary-head">'
            '<h2 data-summary-title>本次测验诊断报告</h2>'
            '<button type="button" class="ghost-btn" data-close-summary>返回题目</button>'
            '</div>'
            '<p class="honest-note" data-summary-note>本页结果按独立完成、使用提示、需订正与未作答分别统计，仅作本地自我检验，不直接等同于课程长期掌握。</p>'
            '<button type="button" class="ghost-btn" data-review-correction hidden>回看原题</button>'
            '<div class="stat-grid" data-stat-grid></div>'
            '<div class="stage-banner" data-summary-exam-lock-notice hidden>'
            '<span>模考尚未交卷：按主题分布、易错点诊断与逐题反馈摘要将在交卷并锁定后开放。</span>'
            '<button type="button" class="primary-btn" data-summary-go-submit>前往交卷并批改</button>'
            '</div>'
            '<div class="summary-cols" data-summary-cols>'
            '<section class="summary-block"><h3>各主题作答情况</h3><div data-topic-breakdown></div></section>'
            '<section class="summary-block"><h3>值得核对的地方</h3><div data-misconception-list></div></section>'
            '</div>'
            '<div class="summary-actions">'
            '<button type="button" class="primary-btn" data-copy-feedback>' + ICONS['copy'] + '<span>复制反馈摘要给 AI 规划器</span></button>'
            '<button type="button" class="ghost-btn" data-retry-missed>只重练错题与标星题</button>'
            '<button type="button" class="ghost-btn" data-retry-all>全部重置并乱序重练</button>'
            '</div>'
            '<p class="summary-toast" data-summary-toast hidden role="status"></p>'
            '<div class="feedback-export" data-feedback-export hidden>'
            '<label for="feedback-text">已生成含题号、测验版本与帮助条件的摘要——直接贴回聊天即可记入正式批改并获取回看推导 / 下一步变式建议：</label>'
            '<textarea id="feedback-text" class="sa-input" rows="6" readonly data-feedback-textarea></textarea>'
            '</div>'
            '</section>'
            '</div>'
            '</div>'
        )

    fc_stage = render_flashcards(prepared['flashcards'], prepared['note_href'])
    if not has_q and fc_stage:
        fc_stage = fc_stage.replace(' class="fc-stage" hidden>', ' class="fc-stage">', 1)

    intro = '<div class="intro">' + prepared['intro'] + '</div>' if prepared['intro'] else ''
    note_top = note_link_html(prepared['note_href'], '', '打开对应章节笔记', header=True)

    html = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="' + escape(csp, quote=True) + '">'
        '<title>' + prepared['title'] + ' · 备考测验</title>'
        '<style>' + css + '</style></head>'
        '<body data-mode="' + prepared['mode_default'] + '" data-exam-active="' + ('true' if (has_q and prepared['mode_default'] == 'exam') else 'false') + '" data-layout="focus" data-studio="' + ('quiz' if has_q else 'flashcards') + '" data-storage-key="' + storage_key + '" data-quiz-version="' + quiz_version + '">'
        '<a class="skip-link" href="#main-studio">跳到测验内容</a>'
        '<div class="studio-shell">'
        '<header class="studio-header">'
        '<div class="header-title-row">'
        '<div><h1>' + prepared['title'] + '</h1><p class="subtitle">' + prepared['scope'] + '</p>'
        '<p class="print-version-stamp">纸质作答回传标识：测验版本 <code>quiz_version=' + quiz_version + '</code>（拍照交卷时请保留此版本号与各题中性编号 <code>[' + paper_prefix + '01]</code>…，系统按版本号自动映射回内部题号）</p>'
        '</div>'
        + note_top +
        '</div>'
        + intro +
        '<div class="studio-toolbar">'
        '<div class="toolbar-primary">' + studio_switch + quiz_controls + '</div>'
        + top_utilities +
        '</div>'
        '</header>'
        '<main id="main-studio">' + quiz_stage + fc_stage + '</main>'
        '<footer class="studio-footer">离线交互自测文档 · 内容版本 <code data-quiz-version-badge>' + quiz_version + '</code> · 独立尝试与提示使用分开记录 · 练习或交卷后可打印解析版，未交卷模考与空白卷打印不展开答案与解析。</footer>'
        '</div>'
        '<script>' + script + '</script>'
        '</body></html>'
    )
    return html, quiz_version


def render(data, base):
    html, _ = render_with_meta(data, base)
    return html


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, help='Internal quiz draft JSON')
    parser.add_argument('--output', help='New .html preview file outside shared records')
    parser.add_argument('--root', help='Shared course record root')
    parser.add_argument('--path', help='Course-relative output path (quizzes/<ID>.html)')
    parser.add_argument('--expected', help='SHA256 from course_records.py read, or absent')
    parser.add_argument('--lock-timeout', type=float, default=2.0)
    args = parser.parse_args()
    try:
        protected = args.root is not None
        if protected:
            if args.output or args.path is None or args.expected is None:
                raise ValueError('Protected output requires --root --path --expected and no --output')
            if Path(args.path).suffix != '.html':
                raise ValueError('Rendered quiz destination must be HTML')
            destination = Path(args.root) / args.path
        else:
            if not args.output or args.path is not None or args.expected is not None:
                raise ValueError('Use --output for preview output, or the full protected-output options')
            destination = Path(args.output)
        if args.input == '-':
            raw_text = sys.stdin.read()
            base_dir = Path.cwd()
        else:
            source = Path(args.input)
            if source.resolve() == destination.resolve() or (destination.exists() and source.samefile(destination)):
                raise ValueError('Output must not overwrite source records')
            source = source.resolve()
            raw_text = source.read_text(encoding='utf-8')
            base_dir = source.parent
        data = json.loads(raw_text)
        html, quiz_version = render_with_meta(data, base_dir, scope=records.storage_scope(args.root) if protected and records.require_active(args.root) else None)
        if protected:
            html = records.bind_page(args.root, html)
            saved = records.write_record(args.root, args.path, 'questions', args.expected, html, args.lock_timeout)
            print(json.dumps(dict(saved, content_version=quiz_version, questions=len(data.get('questions', [])), flashcards=len(data.get('flashcards', []))), ensure_ascii=False))
            return
        records.write_preview(destination, html.encode('utf-8'), '.html')
        print(json.dumps({'output': str(destination), 'content_version': quiz_version, 'questions': len(data.get('questions', [])), 'flashcards': len(data.get('flashcards', []))}, ensure_ascii=False))
    except (OSError, ValueError, UnicodeError, TypeError, KeyError) as exc:
        parser.exit(2, str(exc) + '\n')


if __name__ == '__main__':
    main()
