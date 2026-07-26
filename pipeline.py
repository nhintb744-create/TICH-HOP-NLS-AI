"""
Core engine: tự động tích hợp Năng lực số (NLS) và Năng lực AI vào giáo án Tin học.

Cách hoạt động (tóm tắt):
1. Đọc file .docx (giáo án gộp nhiều bài).
2. Tìm các mốc "BÀI n" để tách thành từng bài.
3. Với mỗi bài, tra cứu dữ liệu (mã NLS/AI, mô tả, hoạt động gợi ý) trong data/khoiN.json.
4. Chèn mục tiêu NLS/AI (có mã, tô màu) trước mốc "Phẩm chất".
5. Tìm các "Hoạt động n:" trong bài, chấm điểm mức phù hợp với NLS/AI theo từ khóa,
   chọn hoạt động tốt nhất cho từng loại.
6. Chèn nội dung mở rộng vào đúng hoạt động đã chọn (mục tiêu, nội dung, và bước
   "Thực hiện nhiệm vụ" / "Bước 2").
7. Nếu phát hiện NLS cũ (mã dạng n.n.TCxx) thì xoá và thay bằng mã chính thức.

Giới hạn đã biết:
- Phụ thuộc việc giáo án dùng đúng các từ khóa neo: "BÀI n", "Hoạt động n:",
  "Phẩm chất", "Bước 2" / "Thực hiện nhiệm vụ", "Mục tiêu", "Nội dung".
  Nếu giáo án dùng từ ngữ khác hẳn, một số bài có thể không tự động chèn được.
- Việc "chọn hoạt động phù hợp" dựa trên so khớp từ khóa đơn giản, không phải
  AI hiểu ngữ nghĩa — nên rà soát lại kết quả trước khi dùng chính thức.
"""
import re
import html
import json
import zipfile
import shutil
import subprocess
import tempfile
import os

BLUE = "0070C0"
PURPLE = "7030A0"

STOPWORDS = set("và của các được một là những cho trong khi để có thể như đã sẽ với từ "
                 "về này đó qua trên dưới ra vào theo cùng hay hoặc không rất nên sau "
                 "trước".split())


def _esc(s):
    return (s.replace('&', '&amp;').replace('<', '&lt;')
             .replace('>', '&gt;').replace('"', '&quot;'))


def _keywords(text):
    words = re.findall(r'[a-zA-ZÀ-ỹà-ỹ0-9]+', text.lower())
    return set(w for w in words if len(w) >= 3 and w not in STOPWORDS)


def _strip_tags(xml_fragment):
    text = re.sub(r'<[^>]+>', ' ', xml_fragment)
    text = html.unescape(text)
    return re.sub(r'\s+', ' ', text).strip()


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


def _merge_intervals(ranges):
    rs = sorted(ranges)
    merged = []
    for s, e in rs:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def process_document_xml(content, db):
    """db: dict keyed by bài number (as string, e.g. '1', '9a') -> {
        ma_nls, mo_ta_nls, ma_ai, mo_ta_ai, muc_tieu_chung, nls_hoat_dong, ai_hoat_dong
    }
    Returns (new_content, log_lines)
    """
    def find_p_start(pos):
        idx = content.rfind('<w:p ', 0, pos)
        idx2 = content.rfind('<w:p>', 0, pos)
        return max(idx, idx2)

    def find_p_end(pos):
        idx = content.find('</w:p>', pos)
        return idx + len('</w:p>')

    tbl_events = [(m.start(), m.group() == '<w:tbl>')
                  for m in re.finditer(r'<w:tbl>|</w:tbl>', content)]

    def in_table(pos):
        d = 0
        for p, o in tbl_events:
            if p >= pos:
                break
            d += 1 if o else -1
        return d > 0

    bai_pat = re.compile(r'<w:t[^>]*>\s*BÀI\s*(\d+)(a?)[^<]{0,150}</w:t>')
    bai_matches = list(bai_pat.finditer(content))
    boundaries = [m.start() for m in bai_matches] + [len(content)]
    segments = []
    seen = set()
    for i, m in enumerate(bai_matches):
        key = m.group(1) + m.group(2)
        if key in seen:
            continue
        seen.add(key)
        segments.append((key, boundaries[i], boundaries[i + 1]))

    old_bullet_pat = re.compile(r'<w:t[^>]*>\d\.\d\.TC\d[a-z]?:[^<]*</w:t>')
    pc_pat = re.compile(r'<w:t[^>]*>[^<]{0,10}[Pp]hẩm chất[^<]{0,10}</w:t>')
    hd_pat = re.compile(r'<w:t[^>]*>([^<]{0,10}Hoạt động\s*\d+[:\.][^<]{0,80})</w:t>')
    step_pat = re.compile(
        r'<w:t[^>]*>[^<]{0,10}(?:Bước\s*2\b|Thực hiện nhiệm vụ)[^<]{0,40}</w:t>')
    mt_pat = re.compile(r'<w:t[^>]*>[^<]{0,5}Mục tiêu[^<]*</w:t>')
    nd_pat = re.compile(r'<w:t[^>]*>[^<]{0,5}Nội dung[^<]*</w:t>')

    ops = []
    pid_counter = 90000000
    log = []

    for key, start, end in segments:
        seg = content[start:end]
        entry = db.get(key)
        if not entry:
            log.append(f"Bài {key}: không có trong dữ liệu tham chiếu — bỏ qua")
            continue

        # ---- Xoá NLS cũ (nếu có) và chèn mục tiêu NLS/AI ----
        old_bullets = list(old_bullet_pat.finditer(seg))
        mt_target_inserted_via_old = False
        if old_bullets:
            ranges = []
            for m in old_bullets:
                abs_pos = start + m.start()
                ranges.append((find_p_start(abs_pos), find_p_end(abs_pos)))
            merged_ranges = _merge_intervals(ranges)
            for ci, (p_s, p_e) in enumerate(merged_ranges):
                if ci == 0:
                    pid1, pid2, pid3 = pid_counter, pid_counter + 1, pid_counter + 2
                    pid_counter += 3
                    repl = (_bullet_para(pid1, entry['mo_ta_nls'], entry['ma_nls'], BLUE) +
                            _heading_para(pid2, "Năng lực AI") +
                            _bullet_para(pid3, entry['mo_ta_ai'], entry['ma_ai'], PURPLE))
                else:
                    repl = ''
                ops.append((p_s, p_e, repl))
            log.append(f"Bài {key}: thay {len(old_bullets)} NLS cũ -> mã Phụ lục + AI")
        else:
            pc_match = pc_pat.search(seg)
            if pc_match:
                abs_pos = start + pc_match.start()
                p_s = find_p_start(abs_pos)
                pid1, pid2, pid3, pid4 = (pid_counter, pid_counter + 1,
                                           pid_counter + 2, pid_counter + 3)
                pid_counter += 4
                ins = (_heading_para(pid1, "Các năng lực số (NLS) được phát triển:") +
                       _bullet_para(pid2, entry['mo_ta_nls'], entry['ma_nls'], BLUE) +
                       _heading_para(pid3, "Năng lực AI được phát triển:") +
                       _bullet_para(pid4, entry['mo_ta_ai'], entry['ma_ai'], PURPLE))
                ops.append((p_s, p_s, ins))
                log.append(f"Bài {key}: chèn mới mục tiêu NLS + AI")
            else:
                log.append(f"Bài {key}: không tìm thấy mốc 'Phẩm chất' để chèn mục tiêu")

        # ---- Chọn hoạt động phù hợp cho NLS / AI ----
        hd_all = list(hd_pat.finditer(seg))
        hd_matches = [m for m in hd_all if not in_table(start + m.start())]
        if not hd_matches:
            log.append(f"Bài {key}: không tìm thấy 'Hoạt động n:' — bỏ qua phần hoạt động")
            continue
        hd_bounds = []
        for i, hm in enumerate(hd_matches):
            hs = hm.start()
            he = hd_matches[i + 1].start() if i + 1 < len(hd_matches) else len(seg)
            hd_bounds.append((hm.group(1), hs, he))

        nls_kw = _keywords(entry.get('nls_hoat_dong', '') + ' ' + entry.get('muc_tieu_chung', ''))
        ai_kw = _keywords(entry.get('ai_hoat_dong', '') + ' ' + entry.get('muc_tieu_chung', ''))
        scores_nls = [len(nls_kw & _keywords(_strip_tags(seg[hs:he]))) for _, hs, he in hd_bounds]
        scores_ai = [len(ai_kw & _keywords(_strip_tags(seg[hs:he]))) for _, hs, he in hd_bounds]
        best_nls = max(range(len(hd_bounds)), key=lambda i: scores_nls[i])
        best_ai = max(range(len(hd_bounds)), key=lambda i: scores_ai[i])

        def first_match(hs, he, pat):
            m = pat.search(seg[hs:he])
            return None if not m else start + hs + m.start()

        nls_title, nls_hs, nls_he = hd_bounds[best_nls]
        ai_title, ai_hs, ai_he = hd_bounds[best_ai]

        nls_step = first_match(nls_hs, nls_he, step_pat) or (start + nls_hs)
        ai_step = first_match(ai_hs, ai_he, step_pat) or (start + ai_hs)

        if nls_step == ai_step:
            p_s = find_p_start(nls_step)
            pidN, pidA = pid_counter, pid_counter + 1
            pid_counter += 2
            ops.append((p_s, p_s,
                        _activity_para(pidN, "NLS", entry['nls_hoat_dong'], entry['ma_nls'], BLUE) +
                        _activity_para(pidA, "AI", entry['ai_hoat_dong'], entry['ma_ai'], PURPLE)))
        else:
            pidN = pid_counter; pid_counter += 1
            s1 = find_p_start(nls_step)
            ops.append((s1, s1, _activity_para(pidN, "NLS", entry['nls_hoat_dong'], entry['ma_nls'], BLUE)))
            pidA = pid_counter; pid_counter += 1
            s2 = find_p_start(ai_step)
            ops.append((s2, s2, _activity_para(pidA, "AI", entry['ai_hoat_dong'], entry['ma_ai'], PURPLE)))

        # ---- Bổ sung "Mục tiêu" / "Nội dung" của hoạt động đã chọn ----
        mt_m = mt_pat.search(seg[nls_hs:nls_he])
        if mt_m:
            pe = find_p_end(start + nls_hs + mt_m.start())
            pid = pid_counter; pid_counter += 1
            ops.append((pe, pe, _addendum_para(pid, "- Bổ sung mục tiêu", "NLS",
                                                entry['nls_hoat_dong'], entry['ma_nls'], BLUE)))
        nd_m = nd_pat.search(seg[nls_hs:nls_he])
        if nd_m:
            pe = find_p_end(start + nls_hs + nd_m.start())
            pid = pid_counter; pid_counter += 1
            ops.append((pe, pe, _addendum_para(pid, "- Bổ sung nội dung", "NLS",
                                                entry['nls_hoat_dong'], entry['ma_nls'], BLUE)))
        if ai_hs != nls_hs:
            mt_m2 = mt_pat.search(seg[ai_hs:ai_he])
            if mt_m2:
                pe = find_p_end(start + ai_hs + mt_m2.start())
                pid = pid_counter; pid_counter += 1
                ops.append((pe, pe, _addendum_para(pid, "- Bổ sung mục tiêu", "AI",
                                                    entry['ai_hoat_dong'], entry['ma_ai'], PURPLE)))
            nd_m2 = nd_pat.search(seg[ai_hs:ai_he])
            if nd_m2:
                pe = find_p_end(start + ai_hs + nd_m2.start())
                pid = pid_counter; pid_counter += 1
                ops.append((pe, pe, _addendum_para(pid, "- Bổ sung nội dung", "AI",
                                                    entry['ai_hoat_dong'], entry['ma_ai'], PURPLE)))
        else:
            if mt_m:
                pe = find_p_end(start + nls_hs + mt_m.start())
                pid = pid_counter; pid_counter += 1
                ops.append((pe, pe, _addendum_para(pid, "- Bổ sung mục tiêu", "AI",
                                                    entry['ai_hoat_dong'], entry['ma_ai'], PURPLE)))
            if nd_m:
                pe = find_p_end(start + nls_hs + nd_m.start())
                pid = pid_counter; pid_counter += 1
                ops.append((pe, pe, _addendum_para(pid, "- Bổ sung nội dung", "AI",
                                                    entry['ai_hoat_dong'], entry['ma_ai'], PURPLE)))

        combine = (nls_step == ai_step)
        log.append(f"Bài {key}: NLS→'{nls_title.strip()}' | AI→'{ai_title.strip()}'" +
                   (" (gộp)" if combine else ""))

    # ---- An toàn: loại bỏ các op chồng lấn (nếu có) trước khi ghi ----
    all_sorted = sorted(ops, key=lambda x: (x[0], x[1]))
    cleaned = []
    last_end = -1
    for s, e, text in all_sorted:
        if s < last_end:
            continue
        cleaned.append((s, e, text))
        last_end = max(last_end, e)

    events = sorted(cleaned, key=lambda x: x[0], reverse=True)
    new_content = content
    for s, e, text in events:
        new_content = new_content[:s] + text + new_content[e:]

    return new_content, log


RED = "FF0000"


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


def process_hskt_xml(content, hskt_db, disability_type="both"):
    """Chèn nội dung điều chỉnh cho học sinh khuyết tật hòa nhập (HSKT) —
    tô đỏ, in nghiêng. hskt_db keyed theo bài (vd '1', '9a') -> {
        muc_tieu_tri_tue, muc_tieu_van_dong,
        hoat_dong_note (kiểu cũ, 1 ghi chú chung) HOẶC
        hoat_dong_note_tri_tue + hoat_dong_note_van_dong (kiểu mới, tách riêng)
    }
    disability_type: "both" | "tri_tue" | "van_dong" — chọn chèn loại nào.
    Trả về (new_content, log_lines).
    """
    include_tri_tue = disability_type in ("both", "tri_tue")
    include_van_dong = disability_type in ("both", "van_dong")

    def find_p_start(pos):
        idx = content.rfind('<w:p ', 0, pos)
        idx2 = content.rfind('<w:p>', 0, pos)
        return max(idx, idx2)

    def find_p_end(pos):
        idx = content.find('</w:p>', pos)
        return idx + len('</w:p>')

    tbl_events = [(m.start(), m.group() == '<w:tbl>')
                  for m in re.finditer(r'<w:tbl>|</w:tbl>', content)]

    def in_table(pos):
        d = 0
        for p, o in tbl_events:
            if p >= pos:
                break
            d += 1 if o else -1
        return d > 0

    bai_pat = re.compile(r'<w:t[^>]*>\s*BÀI\s*(\d+)(a?)[^<]{0,150}</w:t>')
    bai_matches = list(bai_pat.finditer(content))
    boundaries = [m.start() for m in bai_matches] + [len(content)]
    segments = []
    seen = set()
    for i, m in enumerate(bai_matches):
        key = m.group(1) + m.group(2)
        if key in seen:
            continue
        seen.add(key)
        segments.append((key, boundaries[i], boundaries[i + 1]))

    pc_pat = re.compile(r'<w:t[^>]*>[^<]{0,10}[Pp]hẩm chất')
    hd_pat = re.compile(r'<w:t[^>]*>([^<]{0,10}Hoạt động\s*\d+[:\.][^<]{0,80})</w:t>')
    mt_pat = re.compile(r'<w:t[^>]*>[^<]{0,10}Mục tiêu[^<]*</w:t>')

    ops = []
    pid_counter = 93000000
    log = []

    for key, start, end in segments:
        seg = content[start:end]
        entry = hskt_db.get(key)
        if not entry:
            continue

        pc_m = pc_pat.search(seg)
        if pc_m:
            abs_pos = start + pc_m.start()
            p_s = find_p_start(abs_pos)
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

        hd_all = list(hd_pat.finditer(seg))
        hd_matches = [m for m in hd_all if not in_table(start + m.start())]
        if not hd_matches:
            log.append(f"Bài {key}: không tìm thấy Hoạt động cho ghi chú HSKT")
            continue
        hd_bounds = []
        for i, hm in enumerate(hd_matches):
            hs = hm.start()
            he = hd_matches[i + 1].start() if i + 1 < len(hd_matches) else len(seg)
            hd_bounds.append((hm.group(1), hs, he))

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
        scores = [len(note_kw & _keywords(_strip_tags(seg[hs:he]))) for _, hs, he in hd_bounds]
        best_idx = max(range(len(hd_bounds)), key=lambda i: (scores[i], -i))
        title, hs, he = hd_bounds[best_idx]

        mt_m = mt_pat.search(seg[hs:he])
        if mt_m:
            pe = find_p_end(start + hs + mt_m.start())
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
                log.append(f"Bài {key}: ghi chú HSKT -> '{title.strip()}'")
        else:
            log.append(f"Bài {key}: không tìm thấy 'Mục tiêu' trong hoạt động đã chọn")

    events = sorted(ops, key=lambda x: (x[0], x[1]))
    cleaned = []
    last_end = -1
    for s, e, text in events:
        if s < last_end:
            continue
        cleaned.append((s, e, text))
        last_end = max(last_end, e)

    events = sorted(cleaned, key=lambda x: x[0], reverse=True)
    new_content = content
    for s, e, text in events:
        new_content = new_content[:s] + text + new_content[e:]

    return new_content, log


def merge_runs(unpacked_dir):
    """Gọi script merge_runs.py có sẵn trong môi trường Claude nếu tồn tại;
    nếu không có, bỏ qua bước này (vẫn hoạt động, chỉ kém tối ưu hơn với các
    file có run bị chia nhỏ)."""
    script = "/mnt/skills/public/docx/scripts/merge_runs.py"
    if os.path.exists(script):
        subprocess.run(["python3", script, unpacked_dir], check=False,
                        capture_output=True)


def integrate_docx(input_path, output_path, khoi, include_hskt=False, disability_type="both"):
    """Hàm chính: nhận file .docx đầu vào, khối (6/7/8/9), trả về file đã tích hợp.
    include_hskt=True: đồng thời chèn nội dung điều chỉnh cho học sinh khuyết tật
    hòa nhập (HSKT), nếu có file data/khoiN_hskt.json tương ứng.
    disability_type: "both" | "tri_tue" | "van_dong" — loại khuyết tật cần tích hợp."""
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

        new_content, log = process_document_xml(content, db)

        if hskt_db is not None:
            new_content, hskt_log = process_hskt_xml(new_content, hskt_db, disability_type)
            log.append("--- Học sinh khuyết tật hòa nhập (HSKT) ---")
            log.extend(hskt_log)
        elif include_hskt:
            log.append(f"(Chưa có dữ liệu HSKT cho khối {khoi} — bỏ qua phần này)")

        with open(doc_xml_path, "w", encoding="utf-8") as f:
            f.write(new_content)

        # Đóng gói lại thành .docx
        if os.path.exists(output_path):
            os.remove(output_path)
        with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for root, _, files in os.walk(unpacked):
                for file in files:
                    full = os.path.join(root, file)
                    rel = os.path.relpath(full, unpacked)
                    zf.write(full, rel)

    return log
