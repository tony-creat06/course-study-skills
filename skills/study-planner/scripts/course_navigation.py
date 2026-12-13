"""Render offline HTML and Markdown navigation from the same course snapshot."""
import base64
from datetime import date
import hashlib
from html import escape
import re


def _format_md_row(text, url, detail):
    mdtext = text.replace('\\', '\\\\').replace('[', '\\[').replace(']', '\\]').replace('\n', ' ')
    suffix = (' — ' + detail.replace('\n', ' ')) if detail else ''
    if url:
        return '- [' + mdtext + '](' + url + ')' + suffix + '\n'
    return '- ' + mdtext + suffix + '\n'


def _clean_resume_line(line):
    cleaned = re.sub(r'^(?:[-*+]|\d+[.)])\s+', '', line.strip())
    cleaned = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', cleaned)
    cleaned = cleaned.replace('**', '').replace('`', '').strip()
    return re.sub(r'\s+', ' ', cleaned)


def _render_navigation(course_id, notice, sections, resume=None):
    md = '# ' + course_id + ' · 课程文件导航\n\n' + notice + '\n'
    resume_html = ''
    if resume:
        md += '\n## 续学断点\n\n'
        rows_html = []
        if resume.get('where'):
            md += '- **上次停在哪**：' + resume['where'] + '\n'
            rows_html.append(
                '<div class="resume-row"><span class="resume-k">上次停在哪</span>'
                '<span class="resume-v">' + escape(resume['where']) + '</span></div>'
            )
        if resume.get('next_step'):
            md += '- **今天先做什么**：' + resume['next_step'] + '\n'
            rows_html.append(
                '<div class="resume-row"><span class="resume-k">今天先做什么</span>'
                '<span class="resume-v">' + escape(resume['next_step']) + '</span></div>'
            )
        upcoming_exams = [e for e in (resume.get('exam_dates') or []) if e['days_remaining'] >= 0]
        if upcoming_exams:
            nearest = upcoming_exams[0]
            today_iso = date.today().isoformat()
            fallback_cd = '（今天）' if nearest['days_remaining'] == 0 else f"（还有 {nearest['days_remaining']} 天）"
            md_cd = nearest['date'] + (f'（截至 {today_iso}：今天）' if nearest['days_remaining'] == 0 else f"（截至 {today_iso} 还有 {nearest['days_remaining']} 天）")
            md += '- **临近考试**：' + md_cd + '\n'
            rows_html.append(
                '<div class="resume-row"><span class="resume-k">临近考试</span>'
                '<span class="resume-v" data-exam-date="' + escape(nearest['date'], quote=True) + '" data-generated-date="' + escape(today_iso, quote=True) + '">'
                + escape(nearest['date']) + '<span class="exam-countdown" data-exam-countdown>' + escape(fallback_cd) + '</span></span></div>'
            )
        unconfirmed_exams = resume.get('unconfirmed_exam_dates') or []
        if unconfirmed_exams:
            parts = []
            for item in unconfirmed_exams[:4]:
                tag = '备选' if item.get('status') == 'backup' else '待确认'
                parts.append(item['date'] + '（' + tag + '）')
            unconf_str = ' / '.join(parts) + '（未计入正式倒计时，确认后更新）'
            md += '- **待确认考试日期**：' + unconf_str + '\n'
            rows_html.append(
                '<div class="resume-row"><span class="resume-k">待确认日期</span>'
                '<span class="resume-v" data-unconfirmed-exam-dates>' + escape(unconf_str) + '</span></div>'
            )
        if resume.get('missing_links'):
            message = '续学文件缺失，请核对来源或重新生成：' + '、'.join(resume['missing_links'])
            md += '- ' + message + '\n'
            rows_html.append('<div class="resume-row">' + escape(message) + '</div>')
        if resume.get('broken_anchors'):
            broken_list = '、'.join(ba['href'] for ba in resume['broken_anchors'])
            warn_str = broken_list + '（目标锚点不存在，已回退至页面首页，请修正 current.md）'
            md += '- **续学锚点待修正**：' + warn_str + '\n'
            rows_html.append(
                '<div class="resume-row"><span class="resume-k">锚点待修正</span>'
                '<span class="resume-v" data-broken-resume-anchors>' + escape(warn_str) + '</span></div>'
            )
        if resume.get('revisit_items'):
            revisit_str = '；'.join(resume['revisit_items'][:3])
            remaining = resume['revisit_items'][3:]
            if remaining:
                revisit_str += '（另有' + str(len(remaining)) + '项）'
            md += '- **待回访**：' + '；'.join(resume['revisit_items']) + '\n'
            rows_html.append(
                '<div class="resume-row"><span class="resume-k">待回访</span>'
                '<span class="resume-v">' + escape(revisit_str) + '</span></div>'
            )
            if remaining:
                rows_html.append('<details><summary>其余回访（' + str(len(remaining)) + '）</summary><ul>'
                                 + ''.join('<li>' + escape(t) + '</li>' for t in remaining) + '</ul></details>')
        link_pills = []
        md_links = []
        next_links = resume.get('next_links') or []
        where_links = resume.get('where_links') or []
        cp_url = resume.get('checkpoint_url')
        ordered_primary = next_links if next_links else where_links
        ordered_secondary = where_links if next_links else []
        if ordered_primary:
            for idx, (label, url) in enumerate(ordered_primary):
                cls = 'resume-cta' if idx == 0 else 'resume-link'
                link_pills.append('<a class="' + cls + '" href="' + escape(url, quote=True) + '">' + escape(label) + '</a>')
                md_links.append('[' + label + '](' + url + ')')
            for label, url in ordered_secondary:
                link_pills.append('<a class="resume-link" href="' + escape(url, quote=True) + '">' + escape(label) + '</a>')
                md_links.append('[' + label + '](' + url + ')')
            if cp_url:
                link_pills.append('<a class="resume-link" href="' + escape(cp_url, quote=True) + '">完整断点 current.md</a>')
                md_links.append('[完整断点 current.md](' + cp_url + ')')
        else:
            if cp_url:
                link_pills.append('<a class="resume-cta" href="' + escape(cp_url, quote=True) + '">查看完整断点 current.md</a>')
                md_links.append('[查看完整断点 current.md](' + cp_url + ')')
        if md_links:
            md += '- **直达入口**：' + ' · '.join(md_links) + '\n'
        resume_html = (
            '<section class="resume-card" aria-label="续学断点">'
            '<div class="resume-head"><span class="resume-badge">续学断点</span></div>'
            '<div class="resume-rows">' + ''.join(rows_html) + '</div>'
            + ('<div class="resume-actions">' + ''.join(link_pills) + '</div>' if link_pills else '') +
            '</section>'
        )
    counts = {label: len(rows) for label, rows in sections}
    stat_pairs = [
        ('资料', counts.get('资料分类', 0)),
        ('笔记', counts.get('课后与章节笔记', 0)),
        ('交互测验', counts.get('备考交互测验与闪卡', 0)),
        ('练习题', counts.get('练习题', 0)),
        ('题解集', counts.get('已展示的题解集', 0)),
    ]
    stats_html = ''.join(
        '<div class="stat-pill"><span class="stat-val">' + str(val) + '</span><span class="stat-lbl">' + lbl + '</span></div>'
        for lbl, val in stat_pairs if val or lbl in ('资料', '笔记', '交互测验')
    )
    section_blocks = []
    collapsible_labels = {'资料分类', '章节索引'}
    for label, rows in sections:
        md += '\n## ' + label + '\n\n'
        use_details = (not rows) or (label in collapsible_labels)
        if not rows:
            empty = ('作者解析单独保存在 questions/solutions/；按作答反馈或明确请求打开，当前总览不展开。'
                     if label == '作者答案解析' else '尚未生成或登记。')
            md += empty + '\n'
            block = (
                '<details class="nav-card nav-empty"><summary><span>' + escape(label) + '</span>'
                '<span class="sec-count">0</span></summary><p class="empty-note">' + escape(empty) + '</p></details>'
            )
        else:
            list_html = '<ul class="file-list">'
            for text, url, detail in rows:
                md += _format_md_row(text, url, detail)
                if url:
                    list_html += '<li><a href="' + escape(url, quote=True) + '">' + escape(text) + '</a>'
                else:
                    list_html += '<li><span>' + escape(text) + '</span>'
                if detail:
                    list_html += '<span class="row-detail"> — ' + escape(detail) + '</span>'
                list_html += '</li>'
            list_html += '</ul>'
            if use_details:
                open_attr = ' open' if len(rows) <= 12 else ''
                block = (
                    '<details class="nav-card nav-details"' + open_attr + '><summary><span>' + escape(label) + '</span>'
                    '<span class="sec-count">' + str(len(rows)) + '</span></summary>' + list_html + '</details>'
                )
            else:
                block = (
                    '<section class="nav-card"><h2>' + escape(label) + ' <span class="sec-count">'
                    + str(len(rows)) + '</span></h2>' + list_html + '</section>'
                )
        section_blocks.append(block)

    css = (
        ':root{color-scheme:light;--bg:#f6f7f3;--surface:#ffffff;--subtle:#eef1eb;--ink:#182420;--muted:#4b5d56;'
        '--line:#d2dcd5;--accent:#1d634d;--accent-hover:#144a39;--accent-soft:#e4f0ea;--accent-ink:#134435;'
        '--shadow:0 4px 18px rgba(20,42,34,.06);--font:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}'
        '@media(prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#121816;--surface:#1a221f;'
        '--subtle:#212b27;--ink:#e7eee9;--muted:#9eb0a7;--line:#2e3c36;--accent:#57b894;--accent-hover:#74cba9;'
        '--accent-soft:#1b352c;--accent-ink:#c4f0de;--shadow:0 6px 20px rgba(0,0,0,.3)}}'
        '@media print{:root,:root:not([data-theme="light"]){color-scheme:light;--bg:#fff;--surface:#fff;--subtle:#f5f5f5;--ink:#111;--muted:#444;--line:#ccc;--accent:#1d634d;--accent-soft:#eef3f0;--accent-ink:#134435;--shadow:none}}'
        '*{box-sizing:border-box}'
        'body{margin:0;background:var(--bg);color:var(--ink);font:1.03125rem/1.75 var(--font);overflow-wrap:anywhere}'
        '::selection{background:var(--accent-soft);color:var(--accent-ink)}'
        ':where(a,summary):focus-visible{outline:3px solid var(--accent);outline-offset:2px}'
        'main{max-width:980px;margin:0 auto;padding:2rem 1.25rem 4rem}'
        '.hub-head{padding-bottom:1.25rem;border-bottom:1px solid var(--line);margin-bottom:1.4rem}'
        'h1{margin:0;font-size:1.875rem;line-height:1.25;letter-spacing:-.02em}'
        '.notice{margin:.5rem 0 0;color:var(--muted);font-size:.95rem}'
        '.stats-row{display:flex;flex-wrap:wrap;gap:.6rem;margin-top:1rem}'
        '.stat-pill{padding:.55rem .85rem;border:1px solid var(--line);border-radius:10px;background:var(--surface);min-width:88px}'
        '.stat-val{display:block;font-size:1.25rem;font-weight:700;line-height:1.2;font-variant-numeric:tabular-nums;color:var(--accent-ink)}'
        '.stat-lbl{font-size:.8125rem;color:var(--muted)}'
        '.sec-count{font-size:.8125rem;font-weight:600;color:var(--muted);font-variant-numeric:tabular-nums;margin-left:.25rem}'
        '.resume-card{background:var(--surface);border:1.5px solid var(--accent);border-radius:14px;padding:1.15rem 1.35rem;margin-bottom:1.25rem;box-shadow:var(--shadow)}'
        '.resume-head{margin-bottom:.6rem}'
        '.resume-badge{display:inline-block;padding:.15rem .55rem;border-radius:999px;background:var(--accent-soft);color:var(--accent-ink);font-size:.8rem;font-weight:700}'
        '.resume-rows{display:grid;gap:.45rem}'
        '.resume-row{display:grid;grid-template-columns:7.2rem minmax(0,1fr);gap:.6rem;align-items:baseline}'
        '.resume-k{font-size:.875rem;font-weight:650;color:var(--muted)}'
        '.resume-v{font-size:.97rem;color:var(--ink)}'
        '.resume-actions{display:flex;flex-wrap:wrap;gap:.55rem;margin-top:.85rem;padding-top:.75rem;border-top:1px solid var(--subtle)}'
        '.resume-cta{display:inline-flex;align-items:center;padding:.4rem .85rem;border-radius:9px;background:var(--accent);color:#fff;font-size:.9rem;font-weight:650;text-decoration:none}'
        '@media(prefers-color-scheme:dark){.resume-cta{color:#0e1d17}}'
        '.resume-cta:hover{background:var(--accent-hover)}'
        '.resume-link{display:inline-flex;align-items:center;padding:.38rem .78rem;border-radius:9px;border:1px solid var(--line);background:var(--subtle);color:var(--accent-ink);font-size:.88rem;font-weight:600;text-decoration:none}'
        '.resume-link:hover{border-color:var(--accent)}'
        '.sections-grid{display:grid;gap:1rem}'
        '.nav-card{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:1.2rem 1.35rem;box-shadow:var(--shadow)}'
        '.nav-empty{padding:.85rem 1.25rem;background:var(--subtle);box-shadow:none}'
        'details.nav-card>summary{cursor:pointer;list-style:none;display:flex;align-items:baseline;justify-content:space-between;font-size:1.1rem;font-weight:700}'
        'details.nav-card>summary::-webkit-details-marker{display:none}'
        'details.nav-card[open]>summary{border-bottom:1px solid var(--line);padding-bottom:.5rem;margin-bottom:.75rem}'
        'h2{margin:0 0 .75rem;font-size:1.15rem;display:flex;align-items:baseline;justify-content:space-between;border-bottom:1px solid var(--line);padding-bottom:.5rem}'
        '.empty-note{margin:0;color:var(--muted);font-size:.9375rem}'
        '.file-list{margin:0;padding:0;list-style:none}'
        '.file-list li{padding:.42rem 0;border-bottom:1px solid var(--subtle)}'
        '.file-list li:last-child{border-bottom:0;padding-bottom:0}'
        '.file-list a{color:var(--accent);font-weight:600;text-decoration-thickness:.08em;text-underline-offset:.2em}'
        '.file-list a:hover{color:var(--accent-hover)}'
        '.row-detail{color:var(--muted);font-size:.92rem}'
        '@media(max-width:40rem){main{padding:1.25rem .9rem 2.5rem}h1{font-size:1.5rem}.nav-card,.resume-card{padding:1rem}.resume-row{grid-template-columns:1fr;gap:.15rem}}'
    )
    has_countdown = 'data-exam-date="' in resume_html
    countdown_script = (
        '(() => {"use strict";const n=new Date(),t=Date.UTC(n.getFullYear(),n.getMonth(),n.getDate());'
        'document.querySelectorAll("[data-exam-date]").forEach(e=>{'
        'const m=/^(\\d{4})-(\\d{2})-(\\d{2})$/.exec(e.getAttribute("data-exam-date")||"");if(!m)return;'
        'const d=Math.round((Date.UTC(+m[1],+m[2]-1,+m[3])-t)/86400000);'
        'const b=e.querySelector("[data-exam-countdown]");if(!b)return;'
        'b.textContent=d===0?"（今天）":d>0?`（还有 ${d} 天）`:`（已过去 ${Math.abs(d)} 天）`;});})();'
    )
    if has_countdown:
        script_hash = base64.b64encode(hashlib.sha256(countdown_script.encode('utf-8')).digest()).decode()
        csp = "default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-" + script_hash + "'; base-uri 'none'; form-action 'none'"
        script_tag = '<script>' + countdown_script + '</script>'
    else:
        csp = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
        script_tag = ''
    html = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="' + escape(csp, quote=True) + '">'
        '<title>' + escape(course_id) + ' · 课程文件导航</title><style>' + css + '</style></head>'
        '<body><main>'
        '<header class="hub-head">'
        '<h1>' + escape(course_id) + ' · 课程文件导航</h1>'
        '<p class="notice">' + escape(notice) + '</p>'
        '<div class="stats-row">' + stats_html + '</div>'
        '</header>'
        + resume_html +
        '<div class="sections-grid">' + ''.join(section_blocks) + '</div>'
        '</main>' + script_tag + '</body></html>'
    )
    return md, html
