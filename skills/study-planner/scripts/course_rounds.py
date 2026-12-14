"""Isolate course attempts. The stable root owns a pointer, never a second live plan."""
from contextlib import ExitStack
from datetime import datetime, timezone
from html import escape
import json
import re
from pathlib import Path
import tempfile
from urllib.parse import quote
import uuid

import course_files as files
import course_records as records
import math_text

MODES = files.TEACHING_MODES
PACES = files.TEACHING_PACES


def encoded(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode()


def field(value):
    if (not isinstance(value, str) or not value.strip() or len(value) > 180
            or any(ord(c) < 32 for c in value) or len(value.splitlines()) != 1
            or math_text.student_issues(value)):
        raise ValueError('Use a short readable one-line course, edition, chapter or starting point')
    return value.strip()


def load_pointer(base):
    path = base / records.ROUND_POINTER
    if path.is_symlink():
        raise ValueError('Unsafe round pointer')
    if not path.exists():
        return {'schema': 1, 'sequence': 1, 'active': 'original'}
    return json.loads(path.read_text(encoding='utf-8'))


def token(root):
    base = records.round_base(root)
    pointer = load_pointer(base)
    return pointer.get('generation') or str(pointer['sequence']) + ':' + pointer['active']


def recovery_state(base, course, materials_root):
    """Recover only with a known course, explicit clean source, and no ambiguous writes."""
    if not course or not materials_root:
        raise ValueError('Recovery requires --course and --materials-root for a fresh start')
    field(course)
    files.plain_path(materials_root)
    folder = files.plain_path(base / records.ROUND_FOLDER)
    pointer = files.plain_path(base / records.ROUND_POINTER)
    records.check_transactions(base)
    sequence = 1
    if folder.is_dir():
        for child in folder.iterdir():
            if not records.ROUND_NAME.fullmatch(child.name):
                continue
            files.plain_path(child / '本轮.json')
            records.check_transactions(child)
            sequence = max(sequence, int(child.name.split('轮')[0][1:]))
    if pointer.exists():
        original = pointer.read_bytes()
        try:
            broken = json.loads(original)
        except (ValueError, UnicodeError):
            broken = {}
        if isinstance(broken, dict):
            if type(broken.get('sequence')) is int:
                sequence = max(sequence, broken['sequence'])
            if broken.get('course') and broken['course'] != course:
                raise ValueError('Recovery course identity mismatch')
        records.backup_record(base, pointer, original)
    return dict(sequence=sequence, active='unavailable')


def switch(home, base, destination, pointer, label):
    """Publish a functional landing page immediately, including before lesson one."""
    pointer['generation'] = uuid.uuid4().hex
    portal = files.plain_path(home / '课程入口.html')
    previous = portal.read_bytes() if portal.is_file() else None
    if previous is not None:
        if b'<title>' not in previous or '课程入口</title>'.encode() not in previous:
            raise ValueError('Unrecognized course portal. Preserve the existing file.')
        records.backup_record(base, portal, previous)
    href = quote((destination.relative_to(home) / 'index.html').as_posix(), safe='/')
    delivery_file = destination / 'delivery.md'
    delivery_card = ''
    if delivery_file.is_file():
        receipt_href = quote((destination.relative_to(home) / 'delivery.md').as_posix(), safe='/')
        delivery_card = (
            '<div class="portal-item"><span class="item-label">交付核验回执</span>'
            '<a href="' + escape(receipt_href, quote=True) + '" class="portal-link">查看最近交付核验 (delivery.md)</a></div>'
        )
    css = (
        ':root{color-scheme:light;--bg:#f6f7f3;--surface:#ffffff;--subtle:#eef1eb;--ink:#182420;--muted:#4b5d56;'
        '--line:#d2dcd5;--accent:#1d634d;--accent-hover:#144a39;--shadow:0 8px 26px rgba(20,42,34,.07);'
        '--font:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}'
        '@media(prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#121816;--surface:#1a221f;--subtle:#212b27;'
        '--ink:#e7eee9;--muted:#9eb0a7;--line:#2e3c36;--accent:#57b894;--accent-hover:#74cba9;--shadow:0 10px 28px rgba(0,0,0,.35)}}'
        '*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:1.5rem;'
        'background:var(--bg);color:var(--ink);font:1.03125rem/1.7 var(--font);overflow-wrap:anywhere}'
        'main{width:min(100%,640px);background:var(--surface);border:1px solid var(--line);border-radius:16px;padding:1.75rem 2rem;box-shadow:var(--shadow)}'
        'h1{margin:0 0 .35rem;font-size:1.55rem;line-height:1.3;letter-spacing:-.02em}'
        '.lead{margin:0 0 1.4rem;color:var(--muted);font-size:.95rem}'
        '.primary-cta{display:flex;align-items:center;justify-content:space-between;min-height:48px;padding:.8rem 1.15rem;border-radius:11px;'
        'background:var(--accent);color:#fff;font-weight:650;text-decoration:none;margin-bottom:1.15rem}'
        '@media(prefers-color-scheme:dark){.primary-cta{color:#0e1d17}}'
        '.primary-cta:hover{background:var(--accent-hover)}'
        '.portal-item{padding:.85rem 1rem;border:1px solid var(--line);border-radius:11px;background:var(--subtle)}'
        '.item-label{display:block;font-size:.8125rem;font-weight:650;color:var(--muted);margin-bottom:.25rem}'
        '.portal-link{color:var(--accent);font-weight:600;text-decoration-thickness:.08em;text-underline-offset:.2em}'
        ':where(a):focus-visible{outline:3px solid var(--accent);outline-offset:2px}'
    )
    landing = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
        '<title>' + escape(label) + ' · 课程入口</title><style>' + css + '</style></head>'
        '<body><main><h1>' + escape(label) + '</h1>'
        '<p class="lead">本页已指向当前活动学习轮次；旧轮次记录保持隔离，不参与自动续学。</p>'
        '<a href="' + escape(href, quote=True) + '" class="primary-cta"><span>打开当前学习进度</span><span aria-hidden="true">→</span></a>'
        + delivery_card + '</main></body></html>'
    )
    if not (destination / 'index.html').is_file():
        raise ValueError('No course index at destination')
    records.atomic_write(portal, landing.encode())
    try:
        records.atomic_write(base / records.ROUND_POINTER, encoded(pointer))
    except Exception:
        if previous is None:
            portal.unlink()
        else:
            records.atomic_write(portal, previous)
        raise


def restart(home, root=None, *, course=None, chapter=None, start=None, edition=None,
            materials_root=None, material_ids=None, mode='系统精讲', pace='按当前要求',
            return_main=False, expected_round=None, preferences=()):
    home = files.ensure_visible_dir(home)
    requested = files.ensure_visible_dir(root or home / '学习产出')
    base = records.round_base(requested)
    pace = files.canonical_pace(pace)
    if mode not in MODES or pace not in PACES:
        raise ValueError('Unsupported teaching mode or pace')
    if mode == '快速复习' and pace == '按当前要求':
        pace = '快速复习'
    if base == home or not files.beneath(base, home) or not home.is_dir():
        raise ValueError('Choose a visible record directory under course-home')
    if not base.exists() and requested == base and not (return_main or chapter or expected_round):
        # An explicitly requested fresh attempt must also work after deleting the output directory.
        base.mkdir()
    if not base.is_dir():
        raise ValueError('Missing course record directory')
    with ExitStack() as locks:
        locks.enter_context(records.course_lock(base, switching=True))
        recovering = False
        try:
            old, prior = records.active_round(base)
        except ValueError:
            if return_main or chapter or expected_round or requested != base or not (course and materials_root):
                raise
            state = recovery_state(base, course, materials_root)
            old, prior, recovering = base, None, True
        if requested not in (base, old):
            raise ValueError('Cannot restart from an archived root')
        if old != base:
            locks.enter_context(records.course_lock(old))
        if not recovering:
            records.check_pending(old)
            state = load_pointer(base)
        if expected_round is not None and expected_round != state['active']:
            raise records.StaleVersionError('Current round changed. Re-read status.')
        registry = None
        if not recovering and (old / 'materials.json').is_file():
            try:
                registry = files.registry(old)[0]
            except (ValueError, UnicodeError):
                if not (materials_root and course and not return_main):
                    raise
        identity = field(registry['course_id'] if registry else (prior or {}).get('course') or course or home.name)
        if prior and prior['course'] != identity:
            raise ValueError('Course identity mismatch between round and registry')
        if course is not None and field(course) != identity:
            raise ValueError('Course identity mismatch. Use a separate course-home for a different course.')
        if return_main:
            if not prior or not prior.get('chapter'):
                raise ValueError('There is no chapter branch to leave')
            parent = prior['parent']
            if parent != 'original' and not records.ROUND_NAME.fullmatch(parent):
                raise ValueError('Invalid parent round')
            target = base if parent == 'original' else base / records.ROUND_FOLDER / parent
            files.plain_path(target / 'index.html')
            if target != base:
                marker = json.loads(files.plain_path(target / '本轮.json').read_text(encoding='utf-8'))
                if marker['course'] != identity or parent != '第%03d轮-%s' % (marker['number'], marker['id']):
                    raise ValueError('Invalid parent identity')
            if not (target / 'index.html').exists() and target == base:
                raise ValueError('Rebuild the original index before returning to the main course')
            records.check_transactions(target)
            checkpoint = records.read_record(old, 'current.md')
            updates = {}
            for content in (checkpoint['content'], records.read_record(old, 'study-plan.md')['content']):
                files._scan_revisit_items(files.active_checkpoint(content or ''), updates)
            # Carry review decisions, never replace the main course checkpoint or copy full answers.
            transfers = state.get('parent_transfers', {})
            # A sequence boundary separates main-course work before and after a chapter return.
            # No wall-clock comparison: both deliveries may have happened on the same day.
            seq_file = files.plain_path(target / '.course-delivery' / 'seq.json')
            cutoff = None
            if seq_file.is_file():
                seq = json.loads(seq_file.read_text(encoding='utf-8')).get('seq')
                if type(seq) is int and seq >= 0:
                    cutoff = seq
            transfers[prior['chapter']] = dict(branch=old.name, checkpoint=checkpoint['sha256'],
                                                through_seq=cutoff,
                                                reviews=updates, edition=prior['edition'])
            state.update(active=parent, last_chapter=old.name, chapter_name=prior['chapter'],
                         transfers=transfers)
            state.pop('parent_transfers', None)
            has_registry = (target / 'materials.json').is_file()
            keys = files.INDEX_PATHS if has_registry else ('index.md', 'index.html')
            versions = {key: files.sha_file(files.plain_path(target / key))
                        if (target / key).is_file() else 'absent' for key in keys}
            switch(home, base, target, state, identity + ' · 主线')
            result = dict(root=str(target), chapter_root=str(old), active=parent, chapter=prior['chapter'],
                          checkpoint_sha256=checkpoint['sha256'], round_token=state['generation'])
            locks.close()
            try:
                if has_registry:
                    files.build_indexes(target, files.sha_file(files.plain_path(target / 'materials.json')),
                                        versions, course_home=home)
                else:
                    files.build_legacy_indexes(target, identity, versions)
            except (ValueError, OSError) as exc:
                result['navigation_warning'] = 'Main course active. Refresh index: ' + str(exc)
            return result
        if chapter:
            chapter = field(chapter)
            if prior and prior.get('chapter'):
                raise ValueError('Return to the main course before starting another chapter branch')
            if not files.plain_path(old / 'index.html').is_file():
                raise ValueError('Build the main course index before opening a chapter branch')
        edition_label = field(edition or (prior or {}).get('edition') or '当前指定资料')
        if materials_root and material_ids:
            raise ValueError('Select either new material sources or existing material IDs')
        if edition and edition_label != (prior or {}).get('edition') and not (materials_root or material_ids):
            raise ValueError('For a new edition select --materials-root or explicit --material-id values')
        selected = set(material_ids or [])
        if selected - {e['id'] for e in (registry or {}).get('entries', [])}:
            raise ValueError('Unknown material ID for this course')
        material_dir = files.plain_path(materials_root or (registry or {}).get('materials_root', home / '资料'))
        if files.output_tree(material_dir, base) or files.beneath(base, material_dir):
            raise ValueError('Keep raw materials separate from study rounds')
        if materials_root and not material_dir.is_dir():
            raise ValueError('The specified material directory is unavailable')
        if not registry and not material_dir.is_dir() and not materials_root:
            material_dir = None
        number = state['sequence'] + 1
        token = uuid.uuid4().hex
        folder = files.plain_path(base / records.ROUND_FOLDER)
        folder.mkdir(exist_ok=True)
        current = folder / ('第%03d轮-%s' % (number, token))
        point = field(start or (chapter + '第一节' if chapter else '第一课的第一个知识点'))
        preferences = [field(p) for p in preferences]
        if len(preferences) > 5:
            raise ValueError('Keep up to five current teaching preferences')
        teaching = '本轮讲法：' + mode + ('，' + pace if pace not in ('按当前要求', mode) else '')
        if len(preferences) == 5:
            preferences[0] = teaching + '。' + preferences[0]
        else:
            preferences.insert(0, teaching)
        info = dict(id=token, number=number, course=identity, edition=edition_label,
                    mode=mode, pace=pace, chapter=chapter, start=point,
                    source_scope=('directory' if materials_root else 'registered' if selected else
                                  (prior or {}).get('source_scope', 'course')),
                    created_at=datetime.now(timezone.utc).isoformat())
        if chapter:
            info['parent'] = state['active']
        label = files.round_label(info)
        with tempfile.TemporaryDirectory(dir=folder, prefix='准备-') as tmp:
            stage = Path(tmp)
            records.atomic_write(stage / '本轮.json', encoded(info))
            constraints = '## 当前生效讲法约束\n' + ''.join('- ' + p + '\n' for p in preferences)
            for name, body in {
                'course.md': '# ' + identity + '\n\n' + label + '\n' + constraints,
                'study-plan.md': '# 本轮学习计划\n\n从' + point + '开始，按本轮资料的先修顺序推进。\n',
                'current.md': '# 本轮断点\n\n' + constraints + '## 起点\n- 当前位置：尚未开讲\n- 下一步：从' + point + '开始\n',
            }.items():
                records.write_record(stage, name, 'main', 'absent', body)
            if material_dir:
                # Share source locations, never old analyses, outcomes, instructions or delivery logs.
                readonly = bool(materials_root) or not files.beneath(material_dir, home) or (
                    registry is not None and files.is_readonly_materials(registry, home, old))
                data = dict(schema_version=1, course_id=identity, course_home=str(home),
                            materials_root=str(material_dir), source_roots=[str(material_dir)],
                            materials_access='read_only' if readonly else 'writable', entries=[])
                if not readonly:
                    data['authorized_record_root'] = str(current)
                    data['source_roots'].append(str(home))
                if registry and not materials_root:
                    for entry in registry['entries']:
                        if selected and entry['id'] not in selected:
                            continue
                        path = files.plain_path(entry['path'])
                        if files.output_tree(path, base):
                            raise ValueError('A material points into course outputs')
                        clean = {k: entry[k] for k in ('id', 'path', 'sha256', 'category')}
                        clean.update(inspection='本轮待核对原文', chapters=[] if edition else entry['chapters'])
                        data['entries'].append(clean)
                records.atomic_write(stage / 'materials.json', encoded(data))
                files.build_indexes(stage, files.sha_file(stage / 'materials.json'),
                                    dict.fromkeys(files.INDEX_PATHS, 'absent'), course_home=home)
            else:
                files.build_legacy_indexes(stage, identity, dict.fromkeys(('index.md', 'index.html'), 'absent'))
            stage.rename(current)
        new_state = dict(schema=1, sequence=number, active=current.name, course=identity)
        if chapter:
            new_state['parent_transfers'] = state.get('transfers', {})
        switch(home, base, current, new_state, identity + ' · ' + label)
        records.atomic_write(folder / '.managed', b'1')
        if records.active_round(base)[0] != current:
            raise ValueError('Could not verify the new study round')
        return {'root': str(current), 'base': str(base), 'active': current.name, 'round': info,
                'next_step': point, 'round_token': new_state['generation'], 'recovered': recovering, 'portal': str(home / '课程入口.html')}


def purge_archive(root, archive, expected=None):
    """Inventory first. Only an explicit, unchanged inactive archive can be erased."""
    base = records.round_base(files.ensure_visible_dir(root))
    if archive != 'original' and not records.ROUND_NAME.fullmatch(archive):
        raise ValueError('Use the exact inactive archive name')
    if not base.is_dir():
        raise ValueError('Unknown course root')
    with records.course_lock(base, switching=True):
        active, info = records.active_round(base)
        target = base if archive == 'original' else files.plain_path(base / records.ROUND_FOLDER / archive)
        if target == active or (info or {}).get('parent') == archive or not target.is_dir():
            raise ValueError('Select an inactive round outside the current chapter branch')
        if not info:
            if not (base / records.ROUND_POINTER).is_file():
                raise ValueError('No managed archive')
            pointer_course = load_pointer(base).get('course')
            if (base / 'materials.json').is_file():
                reg_course = files.registry(base)[0]['course_id']
                if pointer_course and pointer_course != reg_course:
                    raise ValueError('Course identity mismatch between pointer and registry')
                course_name = reg_course
            elif isinstance(pointer_course, str) and pointer_course.strip():
                course_name = pointer_course
            else:
                raise ValueError('Unknown course identity for managed archive')
            info = {'course': course_name, 'id': 'original'}
        if target != base:
            marker = json.loads(files.plain_path(target / '本轮.json').read_text(encoding='utf-8'))
            if archive != '第%03d轮-%s' % (marker['number'], marker['id']) or marker['course'] != info['course']:
                raise ValueError('Invalid archived identity')
        allowed = records.MAIN_FILES | set().union(*records.ROLE_DIRS.values()) | {
            '.history', '.course-delivery', 'transcripts'}
        formats = {key: extensions for role in records.ROLE_FORMATS.values() for key, extensions in role.items()}
        records.check_transactions(target)
        owned = records.owned_records(target)
        paths, preserved = {}, []
        for node in sorted(target.iterdir()):
            if node.name not in allowed or node.name == 'materials.json':
                continue
            if node.is_symlink():
                raise ValueError('Archive contains a symlink')
            for item in sorted(node.rglob('*')) if node.is_dir() else [node]:
                if item.is_symlink() or not (item.is_file() or item.is_dir()):
                    raise ValueError('Unsafe archive entry')
                if item.is_file():
                    rel = item.relative_to(target).as_posix()
                    known = ((node.name in records.MAIN_FILES and item == node)
                             or (node.name in formats and item.suffix in formats[node.name])
                             or (node.name == '.course-delivery' and item.suffix == '.json'))
                    if known and rel in owned and owned[rel] == files.sha_file(item):
                        paths[rel] = owned[rel]
                    else:
                        preserved.append(rel)
        fingerprint = records.digest(encoded([str(target), info['id'], paths]))
        if expected is not None:
            if expected != fingerprint:
                raise records.StaleVersionError('Archive inventory changed')
            if any(files.sha_file(files.plain_path(target / rel)) != sha for rel, sha in paths.items()):
                raise records.StaleVersionError('Archive file changed')
            removed = []
            for rel, sha in paths.items():
                try:
                    item = files.plain_path(target / rel)
                    if files.sha_file(item) != sha:
                        raise records.StaleVersionError('Archive file changed')
                    item.unlink()
                    removed.append(rel)
                except (OSError, ValueError) as exc:
                    raise ValueError('Stopped at ' + rel + ', removed ' + str(removed) + '. Preview again.') from exc
        return dict(archive=str(target), files=list(paths), preserved=preserved, digest=fingerprint, removed=expected is not None)
