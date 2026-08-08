"""
Core engine: tu dong tich hop Nang luc so (NLS), Nang luc AI, va noi dung cho
hoc sinh khuyet tat hoa nhap (HSKT) vao giao an Tin hoc.

Ban nang cap:
- Do vi tri bang "ban do van ban phang" (flat text map) thay vi chi tim trong
  tung the <w:t> rieng le -- nho vay van nhan dung cac cum tu neo ngay ca khi
  Word chia chu thanh nhieu run khac nhau hoac van ban co chen ky tu an
  (zero-width joiner).
- Cho phep chon tich hop rieng NLS, rieng AI, hoac ca hai
  (competency="both" | "nls" | "ai").
"""
import re
import html
import json
import zipfile
import subprocess
import tempfile
import os
import bisect

BLUE = "0070C0"
PURPLE = "7030A0"
RED = "FF0000"

STOPWORDS = set("và của các được một là những cho trong khi để có thể như đã sẽ với từ "
                 "về này đó qua trên dưới ra vào theo cùng hay hoặc không rất nên sau "
                 "trước".split())


def build_flat_map(content):
    flat_parts = []
    pos_map = []
    flat_pos = 0
    for m in re.finditer(r'<w:t[^>]*>([^<]*)</w:t>', content):
        text = m.group(1)
        flat_parts.append(text)
        pos_map.append((flat_pos, flat_pos + len(text), m.start(1)))
        flat_pos += len(text)
    return ''.join(flat_parts), pos_map


def flat_to_xml_pos(pos_map, flat_pos):
    starts = [p[0] for p in pos_map]
    i = bisect.bisect_right(starts, flat_pos) - 1
    if i < 0:
        return None
    fs, fe, xs = pos_map[i]
    if fs <= flat_pos <= fe:
        return xs + (flat_pos - fs)
    return None


def fuzzy(phrase):
    parts = []
    for ch in phrase:
        if ch == ' ':
            parts.append(r'[\s\u200c\xa0]+')
        else:
            parts.append(re.escape(ch) + r'[\u200c]*')
    return ''.join(parts)


class FlatIndex:
    def __init__(self, content):
        self.content = content
        self.flat, self.pm = build_flat_map(content)

    def find_p_start(self, pos):
        idx = self.content.rfind('<w:p ', 0, pos)
        idx2 = self.content.rfind('<w:p>', 0, pos)
        return max(idx, idx2)

    def find_p_end(self, pos):
        idx = self.content.find('</w:p>', pos)
        return idx + len('</w:p>')

    def find_all_in_range(self, pattern, xml_start, xml_end):
        sub_pm = [(fs, fe, xs) for fs, fe, xs in self.pm if xml_start <= xs < xml_end]
        if not sub_pm:
            return []
        fstart, fend = sub_pm[0][0], sub_pm[-1][1]
        sub_flat = self.flat[fstart:fend]
        return [(fstart + m.start(), m.group()) for m in re.finditer(pattern, sub_flat)]

    def find_first_in_range(self, pattern, xml_start, xml_end):
        r = self.find_all_in_range(pattern, xml_start, xml_end)
        return r[0] if r else None

    def xml_pos(self, flat_pos):
        return flat_to_xml_pos(self.pm, flat_pos)


def _strip_zwnj(s):
    return s.replace('\u200c', '').replace('\xa0', ' ')


def _strip_tags(xml_fragment):
    text = re.sub(r'<[^>]+>', ' ', xml_fragment)
    text = html.unescape(_strip_zwnj(text))
    return re.sub(r'\s+', ' ', text).strip()


def _keywords(text):
    words = re.findall(r'[a-zA-ZÀ-ỹà-ỹ0-9]+', text.lower())
    return set(w for w in words if len(w) >= 3 and w not in STOPWORDS)


def _esc(s):
    return (s.replace('&', '&amp;').replace('<', '&lt;')
             .replace('>', '&gt;').replace('"', '&quot;'))


def _bullet_para(pid, text, ma, color):
    return (f'<w:p w14:paraId="{pid}" w14:textId="77777777" w:rsidR="00F5643D" '
            f'w:rsidRDefault="00F5643D"><w:pPr><w:rPr><w:rFonts w:ascii="Times New Roman" '
            f'w:hAnsi="Times New Roman"/><w:sz w:val="26"/></w:rPr></w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
            f'<w:u w:val="single"/><w:color w:val="{color}"/><w:sz w:val="26"/></w:rPr>'
            f'<w:t>{_esc(text)}</w:t></w:r>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
            f'<w:color w:val="{color}"/><w:sz w:val="26"/></w:rPr>'
            f'<w:t xml:space="preserve"> ({_esc(ma)})</w:t></w:r></w:p>')


def _heading_para(pid, text):
    return (f'<w:p w14:paraId="{pid}" w14:textId="77777777" w:rsidR="00F5643D" '
            f'w:rsidRDefault="00F5643D"><w:pPr><w:rPr><w:rFonts w:ascii="Times New Roman" '
            f'w:hAnsi="Times New Roman"/><w:b/><w:sz w:val="26"/></w:rPr></w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
            f'<w:b/><w:sz w:val="26"/></w:rPr><w:t>{_esc(text)}</w:t></w:r></w:p>')


def _activity_para(pid, label, text, ma, color):
    return (f'<w:p w14:paraId="{pid}" w14:textId="77777777" w:rsidR="00F5643D" '
            f'w:rsidRDefault="00F5643D"><w:pPr><w:rPr><w:rFonts w:ascii="Times New Roman" '
            f'w:hAnsi="Times New Roman"/><w:i/><w:sz w:val="26"/></w:rPr></w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
            f'<w:i/><w:color w:val="{color}"/><w:sz w:val="26"/></w:rPr>'
            f'<w:t xml:space="preserve">- GV mở rộng ({label}): {_esc(text)} </w:t></w:r>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
            f'<w:color w:val="{color}"/><w:sz w:val="26"/></w:rPr>'
            f'<w:t>({_esc(label)} {_esc(ma)})</w:t></w:r></w:p>')


def _addendum_para(pid, prefix, label, text, ma, color):
    return (f'<w:p w14:paraId="{pid}" w14:textId="77777777" w:rsidR="00F5643D" '
            f'w:rsidRDefault="00F5643D"><w:pPr><w:rPr><w:rFonts w:ascii="Times New Roman" '
            f'w:hAnsi="Times New Roman"/><w:i/><w:sz w:val="26"/></w:rPr></w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
            f'<w:i/><w:color w:val="{color}"/><w:sz w:val="26"/></w:rPr>'
            f'<w:t xml:space="preserve">{prefix} ({label}): {_esc(text)} </w:t></w:r>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
            f'<w:color w:val="{color}"/><w:sz w:val="26"/></w:rPr>'
            f'<w:t>({_esc(label)} {_esc(ma)})</w:t></w:r></w:p>')


def _heading_para_i(pid, text):
    return (f'<w:p w14:paraId="{pid}" w14:textId="77777777" w:rsidR="00F5643D" '
            f'w:rsidRDefault="00F5643D"><w:pPr><w:rPr><w:rFonts w:ascii="Times New Roman" '
            f'w:hAnsi="Times New Roman"/><w:i/><w:color w:val="{RED}"/><w:sz w:val="26"/></w:rPr></w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
            f'<w:i/><w:color w:val="{RED}"/><w:sz w:val="26"/></w:rPr>'
            f'<w:t>{_esc(text)}</w:t></w:r></w:p>')


def _bullet_para_i(pid, text):
    return (f'<w:p w14:paraId="{pid}" w14:textId="77777777" w:rsidR="00F5643D" '
            f'w:rsidRDefault="00F5643D"><w:pPr><w:rPr><w:rFonts w:ascii="Times New Roman" '
            f'w:hAnsi="Times New Roman"/><w:i/><w:color w:val="{RED}"/><w:sz w:val="26"/></w:rPr></w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
            f'<w:i/><w:color w:val="{RED}"/><w:sz w:val="26"/></w:rPr>'
            f'<w:t xml:space="preserve">+ {_esc(text)}</w:t></w:r></w:p>')


def _hskt_activity_note_para(pid, label, text):
    return (f'<w:p w14:paraId="{pid}" w14:textId="77777777" w:rsidR="00F5643D" '
            f'w:rsidRDefault="00F5643D"><w:pPr><w:rPr><w:rFonts w:ascii="Times New Roman" '
            f'w:hAnsi="Times New Roman"/><w:i/><w:color w:val="{RED}"/><w:sz w:val="26"/></w:rPr></w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
            f'<w:color w:val="{RED}"/><w:sz w:val="26"/></w:rPr><w:t xml:space="preserve">- </w:t></w:r>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
            f'<w:i/><w:color w:val="{RED}"/><w:sz w:val="26"/></w:rPr>'
            f'<w:t xml:space="preserve">[Dành cho HSKT hòa nhập{" - " + _esc(label) if label else ""}]: '
            f'{_esc(text)}</w:t></w:r></w:p>')


def _build_table_checker(content):
    tbl_events = [(m.start(), m.group() == '<w:tbl>')
                  for m in re.finditer(r'<w:tbl>|</w:tbl>', content)]

    def in_table(pos):
        d = 0
        for p, o in tbl_events:
            if p >= pos:
                break
            d += 1 if o else -1
        return d > 0
    return in_table


def _find_bai_segments(fi):
    bai_matches = list(re.finditer(r'BÀI[\s\u200c\xa0]+(\d+)(a?)', fi.flat))
    boundaries = [fi.xml_pos(m.start()) for m in bai_matches] + [len(fi.content)]
    segments = []
    seen = set()
    for i, m in enumerate(bai_matches):
        key = m.group(1) + m.group(2)
        if key in seen:
            continue
        seen.add(key)
        segments.append((key, boundaries[i], boundaries[i + 1]))
    return segments


PC_PAT = fuzzy('Phẩm chất')
HD_PAT = (fuzzy('Hoạt động') + r'[\s\u200c\xa0]*\d+[^\n]{0,80}' + r'|' +
          fuzzy('Nhiệm vụ') + r'[\s\u200c\xa0]*\d+[^\n]{0,80}')
STEP_PAT = fuzzy('Bước') + r'[\s\u200c\xa0]*2\b[^\n]{0,10}|' + fuzzy('Thực hiện nhiệm vụ')
MT_PAT = r'(?:' + fuzzy('a.') + r'[\s\u200c\xa0]*)?' + fuzzy('Mục') + r'[\s\u200c\xa0]*' + fuzzy('tiêu')
ND_PAT = r'(?:' + fuzzy('b.') + r'[\s\u200c\xa0]*)?' + fuzzy('Nội') + r'[\s\u200c\xa0]*' + fuzzy('dung')
OLD_BULLET_PAT = r'\d\.\d\.TC\d[a-z]?:[^\n]*'


def process_document_xml(content, db, competency="both"):
    do_nls = competency in ("both", "nls")
    do_ai = competency in ("both", "ai")

    fi = FlatIndex(content)
    in_table = _build_table_checker(content)
    segments = _find_bai_segments(fi)

    ops = []
    pid_counter = 90000000
    log = []

    for key, start, end in segments:
        entry = db.get(key)
        if not entry:
            log.append(f"Bài {key}: không có trong dữ liệu tham chiếu — bỏ qua")
            continue

        old_bullets = fi.find_all_in_range(OLD_BULLET_PAT, start, end)
        if old_bullets:
            ranges = []
            for fp, _txt in old_bullets:
                xp = fi.xml_pos(fp)
                ranges.append((fi.find_p_start(xp), fi.find_p_end(xp)))
            ranges.sort()
            merged_ranges = []
            for s, e in ranges:
                if merged_ranges and s <= merged_ranges[-1][1]:
                    merged_ranges[-1] = (merged_ranges[-1][0], max(merged_ranges[-1][1], e))
                else:
                    merged_ranges.append((s, e))
            for ci, (p_s, p_e) in enumerate(merged_ranges):
                if ci == 0:
                    parts = []
                    if do_nls:
                        pid = pid_counter; pid_counter += 1
                        parts.append(_bullet_para(pid, entry['mo_ta_nls'], entry['ma_nls'], BLUE))
                    if do_ai:
                        pid1 = pid_counter; pid_counter += 1
                        pid2 = pid_counter; pid_counter += 1
                        parts.append(_heading_para(pid1, "Năng lực AI"))
                        parts.append(_bullet_para(pid2, entry['mo_ta_ai'], entry['ma_ai'], PURPLE))
                    repl = ''.join(parts)
                else:
                    repl = ''
                ops.append((p_s, p_e, repl))
            log.append(f"Bài {key}: thay {len(old_bullets)} NLS cũ -> mã mới")
        else:
            pc = fi.find_first_in_range(PC_PAT, start, end)
            if pc:
                p_s = fi.find_p_start(fi.xml_pos(pc[0]))
                parts = []
                if do_nls:
                    pid1 = pid_counter; pid_counter += 1
                    pid2 = pid_counter; pid_counter += 1
                    parts.append(_heading_para(pid1, "2.3. Các năng lực số (NLS) được phát triển:"))
                    parts.append(_bullet_para(pid2, entry['mo_ta_nls'], entry['ma_nls'], BLUE))
                if do_ai:
                    pid3 = pid_counter; pid_counter += 1
                    pid4 = pid_counter; pid_counter += 1
                    parts.append(_heading_para(pid3, "2.4. Năng lực AI được phát triển:"))
                    parts.append(_bullet_para(pid4, entry['mo_ta_ai'], entry['ma_ai'], PURPLE))
                ops.append((p_s, p_s, ''.join(parts)))
            else:
                log.append(f"Bài {key}: không tìm thấy mốc 'Phẩm chất' để chèn mục tiêu")

        hd_all = fi.find_all_in_range(HD_PAT, start, end)
        hd_all = [(fp, txt) for fp, txt in hd_all if not in_table(fi.xml_pos(fp))]
        if not hd_all:
            log.append(f"Bài {key}: không tìm thấy 'Hoạt động n:' — bỏ qua phần hoạt động")
            continue
        hd_bounds = []
        for i, (fp, txt) in enumerate(hd_all):
            fend = hd_all[i + 1][0] if i + 1 < len(hd_all) else None
            xs = fi.xml_pos(fp)
            xe = fi.xml_pos(fend) if fend else end
            hd_bounds.append((txt, xs, xe))

        def score_for(text_key1, text_key2):
            kw = _keywords(entry.get(text_key1, '') + ' ' + entry.get(text_key2, ''))
            return [len(kw & _keywords(_strip_tags(content[xs:xe]))) for _, xs, xe in hd_bounds]

        targets = []
        if do_nls:
            scores = score_for('nls_hoat_dong', 'muc_tieu_chung')
            idx = max(range(len(hd_bounds)), key=lambda i: scores[i])
            title, xs, xe = hd_bounds[idx]
            targets.append(("NLS", xs, xe, entry['ma_nls'], entry['nls_hoat_dong'], BLUE, title))
        if do_ai:
            scores = score_for('ai_hoat_dong', 'muc_tieu_chung')
            idx = max(range(len(hd_bounds)), key=lambda i: scores[i])
            title, xs, xe = hd_bounds[idx]
            targets.append(("AI", xs, xe, entry['ma_ai'], entry['ai_hoat_dong'], PURPLE, title))

        def first_step(xs, xe):
            r = fi.find_first_in_range(STEP_PAT, xs, xe)
            return fi.xml_pos(r[0]) if r else xs

        step_groups = {}
        for label, xs, xe, ma, text, color, title in targets:
            sp = first_step(xs, xe)
            step_groups.setdefault(sp, []).append((label, ma, text, color))
        for sp, items in step_groups.items():
            p_s = fi.find_p_start(sp)
            parts = []
            for label, ma, text, color in items:
                pid = pid_counter; pid_counter += 1
                parts.append(_activity_para(pid, label, text, ma, color))
            ops.append((p_s, p_s, ''.join(parts)))

        for label, xs, xe, ma, text, color, title in targets:
            mt_r = fi.find_first_in_range(MT_PAT, xs, xe)
            if mt_r:
                pe = fi.find_p_end(fi.xml_pos(mt_r[0]))
                pid = pid_counter; pid_counter += 1
                ops.append((pe, pe, _addendum_para(pid, "- Bổ sung mục tiêu", label, text, ma, color)))
            nd_r = fi.find_first_in_range(ND_PAT, xs, xe)
            if nd_r:
                pe = fi.find_p_end(fi.xml_pos(nd_r[0]))
                pid = pid_counter; pid_counter += 1
                ops.append((pe, pe, _addendum_para(pid, "- Bổ sung nội dung", label, text, ma, color)))

        title_summary = " | ".join(f"{l}->'{t.strip()[:25]}'" for l, xs, xe, ma, text, color, t in targets)
        log.append(f"Bài {key}: {title_summary}")

    new_content = _apply_ops(content, ops)
    return new_content, log


def process_hskt_xml(content, hskt_db, disability_type="both"):
    include_tri_tue = disability_type in ("both", "tri_tue")
    include_van_dong = disability_type in ("both", "van_dong")

    fi = FlatIndex(content)
    in_table = _build_table_checker(content)
    segments = _find_bai_segments(fi)

    ops = []
    pid_counter = 93000000
    log = []

    for key, start, end in segments:
        entry = hskt_db.get(key)
        if not entry:
            continue

        pc = fi.find_first_in_range(PC_PAT, start, end)
        if pc:
            p_s = fi.find_p_start(fi.xml_pos(pc[0]))
            heading_text = {
                "both": "Mục tiêu điều chỉnh cho học sinh khuyết tật trí tuệ và khuyết tật vận động:",
                "tri_tue": "Mục tiêu điều chỉnh cho học sinh khuyết tật trí tuệ:",
                "van_dong": "Mục tiêu điều chỉnh cho học sinh khuyết tật vận động:",
            }[disability_type]
            pid1 = pid_counter; pid_counter += 1
            parts = [_heading_para_i(pid1, heading_text)]
            if include_tri_tue and entry.get("muc_tieu_tri_tue"):
                pid2 = pid_counter; pid_counter += 1
                parts.append(_bullet_para_i(pid2, entry["muc_tieu_tri_tue"]))
            if include_van_dong and entry.get("muc_tieu_van_dong"):
                pid3 = pid_counter; pid_counter += 1
                parts.append(_bullet_para_i(pid3, entry["muc_tieu_van_dong"]))
            ops.append((p_s, p_s, ''.join(parts)))
            log.append(f"Bài {key}: chèn mục tiêu HSKT ({disability_type})")
        else:
            log.append(f"Bài {key}: không tìm thấy 'Phẩm chất' cho mục tiêu HSKT")

        hd_all = fi.find_all_in_range(HD_PAT, start, end)
        hd_all = [(fp, txt) for fp, txt in hd_all if not in_table(fi.xml_pos(fp))]
        if not hd_all:
            log.append(f"Bài {key}: không tìm thấy 'Hoạt động n:' — bỏ qua ghi chú HSKT")
            continue
        hd_bounds = []
        for i, (fp, txt) in enumerate(hd_all):
            fend = hd_all[i + 1][0] if i + 1 < len(hd_all) else None
            xs = fi.xml_pos(fp)
            xe = fi.xml_pos(fend) if fend else end
            hd_bounds.append((txt, xs, xe))

        has_split = "hoat_dong_note_tri_tue" in entry and "hoat_dong_note_van_dong" in entry
        if has_split:
            score_parts = []
            if include_tri_tue:
                score_parts.append(entry["hoat_dong_note_tri_tue"])
            if include_van_dong:
                score_parts.append(entry["hoat_dong_note_van_dong"])
            note_text_for_scoring = ' '.join(score_parts)
        else:
            note_text_for_scoring = entry.get("hoat_dong_note", "")

        note_kw = _keywords(note_text_for_scoring)
        scores = [len(note_kw & _keywords(_strip_tags(content[xs:xe]))) for _, xs, xe in hd_bounds]
        best_idx = max(range(len(hd_bounds)), key=lambda i: (scores[i], -i))
        title, hs, he = hd_bounds[best_idx]

        mt_r = fi.find_first_in_range(MT_PAT, hs, he)
        if mt_r:
            pe = fi.find_p_end(fi.xml_pos(mt_r[0]))
            parts = []
            if has_split:
                if include_tri_tue:
                    pid1 = pid_counter; pid_counter += 1
                    parts.append(_hskt_activity_note_para(pid1, "trí tuệ", entry["hoat_dong_note_tri_tue"]))
                if include_van_dong:
                    pid2 = pid_counter; pid_counter += 1
                    parts.append(_hskt_activity_note_para(pid2, "vận động", entry["hoat_dong_note_van_dong"]))
            else:
                pid1 = pid_counter; pid_counter += 1
                parts.append(_hskt_activity_note_para(pid1, "", entry.get("hoat_dong_note", "")))
            if parts:
                ops.append((pe, pe, ''.join(parts)))
                log.append(f"Bài {key}: ghi chú HSKT -> '{title.strip()[:30]}'")
        else:
            log.append(f"Bài {key}: không tìm thấy 'Mục tiêu' trong hoạt động đã chọn")

    new_content = _apply_ops(content, ops)
    return new_content, log


def _apply_ops(content, ops):
    events = sorted(ops, key=lambda x: (x[0], x[1]))
    cleaned = []
    last_end = -1
    for s, e, t in events:
        if s < last_end:
            continue
        cleaned.append((s, e, t))
        last_end = max(last_end, e)

    events2 = sorted(cleaned, key=lambda x: x[0], reverse=True)
    new_content = content
    for s, e, t in events2:
        new_content = new_content[:s] + t + new_content[e:]
    return new_content


def merge_runs(unpacked_dir):
    script = "/mnt/skills/public/docx/scripts/merge_runs.py"
    if os.path.exists(script):
        subprocess.run(["python3", script, unpacked_dir], check=False,
                        capture_output=True)


def integrate_docx(input_path, output_path, khoi, include_hskt=False,
                    disability_type="both", competency="both"):
    here = os.path.dirname(os.path.abspath(__file__))
    db_path = os.path.join(here, "data", f"khoi{khoi}.json")
    with open(db_path, encoding="utf-8") as f:
        db = json.load(f)

    hskt_db = None
    if include_hskt:
        hskt_path = os.path.join(here, "data", f"khoi{khoi}_hskt.json")
        if os.path.exists(hskt_path):
            with open(hskt_path, encoding="utf-8") as f:
                hskt_db = json.load(f)

    with tempfile.TemporaryDirectory() as tmp:
        unpacked = os.path.join(tmp, "unpacked")
        os.makedirs(unpacked)
        with zipfile.ZipFile(input_path) as z:
            z.extractall(unpacked)

        merge_runs(unpacked)

        doc_xml_path = os.path.join(unpacked, "word", "document.xml")
        with open(doc_xml_path, encoding="utf-8") as f:
            content = f.read()

        new_content, log = process_document_xml(content, db, competency=competency)

        if hskt_db is not None:
            new_content, hskt_log = process_hskt_xml(new_content, hskt_db, disability_type)
            log.append("--- Học sinh khuyết tật hòa nhập (HSKT) ---")
            log.extend(hskt_log)
        elif include_hskt:
            log.append(f"(Chưa có dữ liệu HSKT cho khối {khoi} — bỏ qua phần này)")

        with open(doc_xml_path, "w", encoding="utf-8") as f:
            f.write(new_content)

        if os.path.exists(output_path):
            os.remove(output_path)
        with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for root, _, files in os.walk(unpacked):
                for file in files:
                    full = os.path.join(root, file)
                    rel = os.path.relpath(full, unpacked)
                    zf.write(full, rel)

    return log
