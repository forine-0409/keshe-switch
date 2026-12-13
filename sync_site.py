import argparse
import datetime
import html
import os
import re
import shutil
import subprocess
import urllib.parse
import zipfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SOURCE_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "课设"))
FILES_DIR = os.path.join(BASE_DIR, "files")
INDEX_HTML = os.path.join(BASE_DIR, "index.html")
NOJEKYLL = os.path.join(BASE_DIR, ".nojekyll")
ZIP_NAME = "声光控开关_全部课设资料打包.zip"

# 默认排除包含个人聊天隐私的群截图
EXCLUDE_FILES = {
    "0a7f678c6967841656c517c41f867fe5.jpg",
}

# 友好的显示名称和分类说明（新增文件也会自动识别收录）
FILE_META = {
    "声光控开关_硬件原理图_Proteus参考.png": ("图纸与原理图", "硬件原理图（高清 PNG，可直接照搭 Proteus / 插报告）", "图"),
    "声光控开关_硬件原理图_Proteus参考.svg": ("图纸与原理图", "硬件原理图（无损矢量 SVG，无限放大不糊）", "SVG"),
    "声光控开关_系统框图.png": ("图纸与原理图", "系统总体框图（高清 PNG，组会展示 / 报告第2章）", "图"),
    "声光控开关_系统框图.svg": ("图纸与原理图", "系统总体框图（无损矢量 SVG）", "SVG"),
    "声光控开关_课设方案与进度汇报指南.md": ("方案与文档", "完整方案、参数计算、Proteus 避坑与组会汇报稿", "MD"),
    "1503190030《传感与检测技术》课程设计_2026.1_2024级_格式模板（包括：评分表 & 任务书）(3).doc": ("题目与模板", "学院官方格式模板（含评分表 & 任务书）", "DOC"),
    "2ef846105f7392dcdb5bd39f73dd99af.jpg": ("题目与模板", "《声光控开关的设计》原始任务要求截图", "图"),
}

CHANGELOG = [
    ("2026-12-13", "完成《声光控开关的设计》STC89C52 总体方案设计、系统框图、Proteus 8 硬件参考原理图（含器件库名与避坑指南）及组会汇报话术。"),
]


def fmt_size(num_bytes):
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def classify_file(filename):
    if filename in FILE_META:
        return FILE_META[filename]
    ext = os.path.splitext(filename)[1].lower()
    if ext in (".c", ".h", ".hex", ".uvproj", ".pdsprj", ".dsn"):
        return ("代码与仿真", f"程序 / Proteus 仿真文件 ({ext})", ext.lstrip(".").upper())
    if ext in (".png", ".jpg", ".jpeg", ".svg", ".bmp"):
        return ("图纸与原理图", f"图像资源 ({ext})", "图")
    if ext in (".doc", ".docx", ".pdf", ".md", ".txt"):
        return ("方案与文档", f"文档资料 ({ext})", ext.lstrip(".").upper())
    return ("其他资料", f"课设附件 ({ext or 'FILE'})", "FILE")


def inline_md(text):
    text = html.escape(text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)
    # Clean basic LaTeX-style expressions for readable display without external CDN
    text = re.sub(r"\$\$([^$]+)\$\$", r'<span class="math">\1</span>', text)
    text = re.sub(r"\$([^$]+)\$", r'<span class="math">\1</span>', text)
    replacements = {
        r"\approx": "≈",
        r"\times": "×",
        r"\implies": "⇒",
        r"\sim": "~",
        r"\Omega": "Ω",
        r"\mu": "μ",
        r"\tau": "τ",
        r"\quad": "  ",
        r"\text{": "",
        r"}": "",
        r"{": "",
        r"\frac": "",
    }
    # Keep simple clean display for inline formulas
    def clean_math(m):
        s = m.group(1)
        s = re.sub(r"\\frac\{([^}]+)\}\{([^}]+)\}", r"(\1) / (\2)", s)
        s = re.sub(r"\\text\{([^}]+)\}", r"\1", s)
        for k, v in [(r"\approx", "≈"), (r"\times", "×"), (r"\implies", "⇒"), (r"\sim", "~"), (r"\Omega", "Ω"), (r"\mu", "μ"), (r"\tau", "τ"), (r"\quad", "  ")]:
            s = s.replace(k, v)
        s = s.replace("{", "").replace("}", "")
        return f'<span class="math">{s}</span>'

    text = re.sub(r'<span class="math">(.*?)</span>', clean_math, text)
    return text


def md_to_html(md_text):
    lines = md_text.splitlines()
    out = []
    i = 0
    in_ul = False
    in_ol = False
    in_bq = False

    def close_lists():
        nonlocal in_ul, in_ol, in_bq
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False
        if in_bq:
            out.append("</blockquote>")
            in_bq = False

    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.strip()

        if not stripped:
            close_lists()
            i += 1
            continue

        if stripped == "---":
            close_lists()
            out.append("<hr/>")
            i += 1
            continue

        # Tables
        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:\-\|]+\|$", lines[i + 1].strip()):
            close_lists()
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            out.append('<div class="table-wrap"><table><thead><tr>')
            for h in headers:
                out.append(f"<th>{inline_md(h)}</th>")
            out.append("</tr></thead><tbody>")
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                cols = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                out.append("<tr>")
                for c in cols:
                    out.append(f"<td>{inline_md(c)}</td>")
                out.append("</tr>")
                i += 1
            out.append("</tbody></table></div>")
            continue

        # Headings
        m_h = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m_h:
            close_lists()
            lvl = len(m_h.group(1))
            tag = f"h{min(lvl + 1, 5)}"
            out.append(f"<{tag}>{inline_md(m_h.group(2))}</{tag}>")
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            if in_ul:
                out.append("</ul>"); in_ul = False
            if in_ol:
                out.append("</ol>"); in_ol = False
            if not in_bq:
                out.append("<blockquote>")
                in_bq = True
            out.append(f"<p>{inline_md(stripped[1:].strip())}</p>")
            i += 1
            continue

        # Unordered list
        m_ul = re.match(r"^[-*•]\s+(.*)$", stripped)
        if m_ul:
            if in_ol:
                out.append("</ol>"); in_ol = False
            if in_bq:
                out.append("</blockquote>"); in_bq = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{inline_md(m_ul.group(1))}</li>")
            i += 1
            continue

        # Ordered list
        m_ol = re.match(r"^\d+\.\s+(.*)$", stripped)
        if m_ol:
            if in_ul:
                out.append("</ul>"); in_ul = False
            if in_bq:
                out.append("</blockquote>"); in_bq = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            out.append(f"<li>{inline_md(m_ol.group(1))}</li>")
            i += 1
            continue

        # Standalone display math line
        if stripped.startswith("$$") and stripped.endswith("$$"):
            close_lists()
            out.append(f'<div class="math-block">{inline_md(stripped)}</div>')
            i += 1
            continue

        close_lists()
        out.append(f"<p>{inline_md(stripped)}</p>")
        i += 1

    close_lists()
    return "\n".join(out)


def sync_files():
    os.makedirs(FILES_DIR, exist_ok=True)
    # Clean stale files in files/
    for existing in os.listdir(FILES_DIR):
        p = os.path.join(FILES_DIR, existing)
        if os.path.isfile(p):
            os.remove(p)

    collected = []
    for name in sorted(os.listdir(SOURCE_DIR)):
        if name in EXCLUDE_FILES or name.startswith(".") or name.startswith("~$"):
            continue
        src = os.path.join(SOURCE_DIR, name)
        if not os.path.isfile(src):
            continue
        dst = os.path.join(FILES_DIR, name)
        shutil.copy2(src, dst)
        st = os.stat(src)
        cat, desc, badge = classify_file(name)
        collected.append({
            "name": name,
            "cat": cat,
            "desc": desc,
            "badge": badge,
            "size": fmt_size(st.st_size),
            "mtime": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        })

    # Build all-in-one ZIP
    zip_path = os.path.join(FILES_DIR, ZIP_NAME)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in collected:
            zf.write(os.path.join(FILES_DIR, item["name"]), arcname=item["name"])
    zip_size = fmt_size(os.path.getsize(zip_path))

    return collected, zip_size


def build_html(collected, zip_size):
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    # Read guide markdown if present
    guide_md_path = os.path.join(SOURCE_DIR, "声光控开关_课设方案与进度汇报指南.md")
    guide_html = "<p>暂无方案说明文档。</p>"
    if os.path.exists(guide_md_path):
        with open(guide_md_path, "r", encoding="utf-8") as f:
            guide_html = md_to_html(f.read())

    # Group files by category order
    cat_order = ["图纸与原理图", "代码与仿真", "方案与文档", "题目与模板", "其他资料"]
    grouped = {c: [] for c in cat_order}
    for item in collected:
        grouped.setdefault(item["cat"], []).append(item)

    files_sections = []
    for cat in cat_order:
        items = grouped.get(cat, [])
        if not items:
            continue
        rows = []
        for it in items:
            href = f"./files/{urllib.parse.quote(it['name'])}"
            is_img = it["name"].lower().endswith((".png", ".jpg", ".jpeg", ".svg"))
            preview_btn = (
                f'<button class="btn-ghost" onclick="openLightbox(\'{href}\', \'{html.escape(it["name"])}\')">在线预览</button>'
                if is_img else ""
            )
            rows.append(f"""
            <div class="file-row">
              <div class="file-main">
                <span class="badge">{html.escape(it['badge'])}</span>
                <div class="file-info">
                  <div class="file-name">{html.escape(it['name'])}</div>
                  <div class="file-desc">{html.escape(it['desc'])} · {it['size']} · 更新于 {it['mtime']}</div>
                </div>
              </div>
              <div class="file-actions">
                {preview_btn}
                <a class="btn-dl" href="{html.escape(href)}" download="{html.escape(it['name'])}">下载</a>
              </div>
            </div>""")
        files_sections.append(f"""
        <div class="cat-group">
          <div class="cat-title">{html.escape(cat)}</div>
          {''.join(rows)}
        </div>""")

    changelog_items = "".join(
        f'<li><span class="log-date">{d}</span><span>{html.escape(msg)}</span></li>'
        for d, msg in CHANGELOG
    )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>《传感与检测技术》课设资料站 · 智能声光控开关</title>
  <style>
    :root {{
      --bg: #f4f6fb;
      --card: #ffffff;
      --primary: #1a237e;
      --primary-light: #e8eaf6;
      --accent: #0277bd;
      --text: #1f2937;
      --muted: #6b7280;
      --border: #e5e7eb;
    }}
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      width: 100%;
      overflow-x: hidden;
      font-family: "Microsoft YaHei", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.65;
      -webkit-text-size-adjust: 100%;
    }}
    .hero {{
      background: linear-gradient(135deg, #1a237e 0%, #283593 60%, #0277bd 100%);
      color: #fff;
      padding: 28px 0 24px;
    }}
    .container {{
      width: 100%;
      max-width: 1080px;
      margin: 0 auto;
      padding: 0 14px;
    }}
    .hero h1 {{
      margin: 0 0 8px;
      font-size: 24px;
      line-height: 1.3;
      letter-spacing: 0.3px;
    }}
    .hero .sub {{
      margin: 0 0 16px;
      color: #dbeafe;
      font-size: 14px;
    }}
    .hero-bar {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
      justify-content: space-between;
    }}
    .pill {{
      display: inline-block;
      background: rgba(255,255,255,0.16);
      border: 1px solid rgba(255,255,255,0.28);
      padding: 6px 12px;
      border-radius: 999px;
      font-size: 12.5px;
    }}
    .btn-zip {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      background: #ffb300;
      color: #1a237e;
      text-decoration: none;
      font-weight: 700;
      padding: 10px 18px;
      border-radius: 10px;
      font-size: 14.5px;
      box-shadow: 0 4px 12px rgba(0,0,0,0.18);
      transition: transform 0.15s ease, background 0.15s ease;
    }}
    .btn-zip:hover {{ background: #ffc107; transform: translateY(-1px); }}
    .quick-nav {{
      position: sticky;
      top: 0;
      z-index: 100;
      background: rgba(255,255,255,0.95);
      backdrop-filter: blur(8px);
      border-bottom: 1px solid var(--border);
    }}
    .quick-nav-inner {{
      display: flex;
      gap: 8px;
      padding: 8px 14px;
      max-width: 1080px;
      margin: 0 auto;
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
    }}
    .quick-nav a {{
      flex-shrink: 0;
      text-decoration: none;
      color: var(--primary);
      background: var(--primary-light);
      font-size: 13px;
      font-weight: 600;
      padding: 5px 12px;
      border-radius: 999px;
    }}
    main {{ padding: 18px 0 48px; }}
    .card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 20px;
      margin-bottom: 18px;
      box-shadow: 0 2px 8px rgba(15,23,42,0.04);
      max-width: 100%;
      overflow: hidden;
    }}
    .card-title {{
      margin: 0 0 14px;
      font-size: 17.5px;
      color: var(--primary);
      display: flex;
      align-items: center;
      gap: 8px;
      border-left: 4px solid var(--primary);
      padding-left: 10px;
      line-height: 1.35;
    }}
    .log-list {{
      list-style: none;
      margin: 0;
      padding: 0;
    }}
    .log-list li {{
      display: flex;
      gap: 10px;
      padding: 8px 0;
      border-bottom: 1px dashed var(--border);
      font-size: 14px;
      word-break: break-word;
    }}
    .log-list li:last-child {{ border-bottom: none; }}
    .log-date {{
      flex-shrink: 0;
      background: var(--primary-light);
      color: var(--primary);
      font-weight: 700;
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 12px;
      height: fit-content;
    }}
    .gallery {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
    }}
    .img-card {{
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow: hidden;
      background: #fafafa;
      display: flex;
      flex-direction: column;
      min-width: 0;
    }}
    .img-wrap {{
      background: #fff;
      padding: 8px;
      cursor: zoom-in;
      border-bottom: 1px solid var(--border);
    }}
    .img-wrap img {{
      width: 100%;
      height: 210px;
      object-fit: contain;
      display: block;
    }}
    .img-foot {{
      padding: 10px 12px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .img-foot strong {{ font-size: 14px; }}
    .cat-group {{ margin-bottom: 16px; }}
    .cat-group:last-child {{ margin-bottom: 0; }}
    .cat-title {{
      font-size: 13px;
      font-weight: 700;
      color: var(--muted);
      margin: 12px 0 8px;
      letter-spacing: 0.5px;
    }}
    .file-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding: 12px;
      border: 1px solid var(--border);
      border-radius: 10px;
      margin-bottom: 8px;
      background: #fcfdff;
      flex-wrap: wrap;
    }}
    .file-main {{
      display: flex;
      align-items: flex-start;
      gap: 10px;
      min-width: 0;
      flex: 1 1 220px;
    }}
    .badge {{
      flex-shrink: 0;
      min-width: 40px;
      text-align: center;
      background: var(--primary-light);
      color: var(--primary);
      font-weight: 700;
      font-size: 11.5px;
      padding: 4px 7px;
      border-radius: 7px;
      margin-top: 2px;
    }}
    .file-info {{ min-width: 0; flex: 1; }}
    .file-name {{
      font-weight: 600;
      font-size: 14px;
      word-break: break-all;
      line-height: 1.4;
    }}
    .file-desc {{
      font-size: 12.5px;
      color: var(--muted);
      margin-top: 2px;
      word-break: break-word;
    }}
    .file-actions {{
      display: flex;
      gap: 8px;
      flex-shrink: 0;
    }}
    .btn-dl, .btn-ghost {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      padding: 7px 13px;
      border-radius: 8px;
      font-size: 13px;
      font-weight: 600;
      text-decoration: none;
      cursor: pointer;
      border: none;
      white-space: nowrap;
    }}
    .btn-dl {{
      background: var(--primary);
      color: #fff;
    }}
    .btn-dl:hover {{ background: #283593; }}
    .btn-ghost {{
      background: #eef2ff;
      color: var(--primary);
    }}
    .btn-ghost:hover {{ background: #dfe5ff; }}

    /* Markdown Reader */
    .doc-body {{
      overflow-wrap: anywhere;
      word-break: break-word;
      font-size: 14.5px;
    }}
    .doc-body ul, .doc-body ol {{
      padding-left: 20px;
    }}
    .doc-body h2 {{ font-size: 19px; color: var(--primary); margin-top: 20px; }}
    .doc-body h3 {{ font-size: 16.5px; color: #0d47a1; border-bottom: 1px solid var(--border); padding-bottom: 6px; margin-top: 22px; }}
    .doc-body h4 {{ font-size: 15px; color: #1f2937; margin-top: 16px; }}
    .doc-body blockquote {{
      margin: 12px 0;
      padding: 10px 14px;
      background: #f0f7ff;
      border-left: 4px solid var(--accent);
      border-radius: 0 8px 8px 0;
      color: #1e3a5f;
    }}
    .doc-body code {{
      background: #f1f5f9;
      padding: 1px 5px;
      border-radius: 4px;
      font-family: Consolas, monospace;
      font-size: 12.5px;
      color: #b71c1c;
      word-break: break-all;
    }}
    .doc-body .math {{
      font-family: "Cambria Math", Georgia, serif;
      background: #fffbeb;
      padding: 1px 5px;
      border-radius: 4px;
      color: #92400e;
    }}
    .doc-body .math-block {{
      text-align: center;
      margin: 10px 0;
      padding: 10px;
      background: #fffbeb;
      border-radius: 8px;
      font-size: 14px;
      overflow-x: auto;
    }}
    .table-wrap {{
      width: 100%;
      max-width: 100%;
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      margin: 12px 0;
      border: 1px solid var(--border);
      border-radius: 8px;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 13px;
      min-width: 540px;
    }}
    th, td {{
      border: 1px solid var(--border);
      padding: 8px 10px;
      text-align: left;
      vertical-align: top;
    }}
    th {{ background: #f8fafc; color: var(--primary); font-weight: 700; }}
    tr:nth-child(even) td {{ background: #fcfdff; }}

    /* Lightbox */
    .lightbox {{
      display: none;
      position: fixed;
      inset: 0;
      background: rgba(15, 23, 42, 0.92);
      z-index: 9999;
      flex-direction: column;
      padding: 12px;
    }}
    .lightbox.open {{ display: flex; }}
    .lb-bar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      color: #fff;
      margin-bottom: 10px;
      gap: 8px;
      flex-wrap: wrap;
      font-size: 14px;
    }}
    .lb-controls {{
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .lb-stage {{
      flex: 1;
      overflow: auto;
      -webkit-overflow-scrolling: touch;
      display: flex;
      align-items: center;
      justify-content: center;
      background: rgba(255,255,255,0.06);
      border-radius: 10px;
      padding: 8px;
    }}
    .lb-stage img {{
      max-width: 100%;
      max-height: 100%;
      background: #fff;
      border-radius: 6px;
      transform-origin: center center;
      transition: transform 0.15s ease;
    }}
    footer {{
      text-align: center;
      color: var(--muted);
      font-size: 12px;
      padding: 12px 14px 32px;
    }}

    /* Mobile Responsive Overrides */
    @media (max-width: 680px) {{
      .hero {{ padding: 20px 0 18px; }}
      .hero h1 {{ font-size: 19px; }}
      .hero .sub {{ font-size: 13px; margin-bottom: 12px; }}
      .btn-zip {{ width: 100%; padding: 11px 14px; font-size: 14px; }}
      .pill {{ width: 100%; text-align: center; }}
      .card {{ padding: 14px; border-radius: 12px; margin-bottom: 14px; }}
      .card-title {{ font-size: 16px; }}
      .gallery {{ grid-template-columns: 1fr; }}
      .img-wrap img {{ height: 185px; }}
      .log-list li {{ flex-direction: column; gap: 5px; }}
      .file-row {{ flex-direction: column; align-items: stretch; }}
      .file-main {{ flex: none; width: 100%; }}
      .file-actions {{ width: 100%; justify-content: flex-end; padding-top: 8px; border-top: 1px dashed #eef2f7; }}
      .file-actions .btn-dl, .file-actions .btn-ghost {{ flex: 1; padding: 8px 10px; }}
      .doc-body {{ font-size: 14px; }}
      .lb-bar strong {{ width: 100%; }}
      .lb-controls {{ width: 100%; }}
      .lb-controls button, .lb-controls a {{ flex: 1; padding: 7px 6px; font-size: 12px; }}
    }}
  </style>
</head>
<body>
  <header class="hero">
    <div class="container">
      <h1>《传感与检测技术》课程设计 · 声光控开关资料站</h1>
      <p class="sub">基于 STC89C52 的智能声光控延时开关 —— 图纸高清预览、方案与组会汇报稿在线看、全部资料直接下载</p>
      <div class="hero-bar">
        <span class="pill">最近同步时间：{now_str} · 共 {len(collected)} 个文件</span>
        <a class="btn-zip" href="./files/{urllib.parse.quote(ZIP_NAME)}" download="{html.escape(ZIP_NAME)}">
          ⬇ 一键打包下载全部资料 ({zip_size})
        </a>
      </div>
    </div>
  </header>

  <nav class="quick-nav">
    <div class="quick-nav-inner">
      <a href="#sec-log">最新进展</a>
      <a href="#sec-diagrams">图纸预览</a>
      <a href="#sec-files">全部下载</a>
      <a href="#sec-guide">方案与汇报稿</a>
    </div>
  </nav>

  <main class="container">
    <section class="card" id="sec-log">
      <h2 class="card-title">最新同步进展</h2>
      <ul class="log-list">
        {changelog_items}
      </ul>
    </section>

    <section class="card" id="sec-diagrams">
      <h2 class="card-title">核心图纸在线预览（点击放大）</h2>
      <div class="gallery">
        <div class="img-card">
          <div class="img-wrap" onclick="openLightbox('./files/{urllib.parse.quote('声光控开关_硬件原理图_Proteus参考.png')}', '硬件原理图（Proteus参考）')">
            <img src="./files/{urllib.parse.quote('声光控开关_硬件原理图_Proteus参考.png')}" alt="硬件原理图" />
          </div>
          <div class="img-foot">
            <strong>硬件原理图（Proteus 8 参考）</strong>
            <div>
              <a class="btn-dl" href="./files/{urllib.parse.quote('声光控开关_硬件原理图_Proteus参考.png')}" download="声光控开关_硬件原理图_Proteus参考.png">下载 PNG</a>
            </div>
          </div>
        </div>
        <div class="img-card">
          <div class="img-wrap" onclick="openLightbox('./files/{urllib.parse.quote('声光控开关_系统框图.png')}', '系统总体框图')">
            <img src="./files/{urllib.parse.quote('声光控开关_系统框图.png')}" alt="系统总体框图" />
          </div>
          <div class="img-foot">
            <strong>系统总体框图</strong>
            <div>
              <a class="btn-dl" href="./files/{urllib.parse.quote('声光控开关_系统框图.png')}" download="声光控开关_系统框图.png">下载 PNG</a>
            </div>
          </div>
        </div>
      </div>
    </section>

    <section class="card" id="sec-files">
      <h2 class="card-title">全部文件直接下载</h2>
      {''.join(files_sections)}
    </section>

    <section class="card doc-body" id="sec-guide">
      <h2 class="card-title">课设总体方案、Proteus 避坑与组会汇报稿（手机直接看）</h2>
      {guide_html}
    </section>
  </main>

  <footer>
    自动同步生成 · 每次课设更新后刷新本页面即可获取最新图纸、代码与文档
  </footer>

  <div class="lightbox" id="lightbox" onclick="if(event.target===this) closeLightbox()">
    <div class="lb-bar">
      <strong id="lbTitle">图纸预览</strong>
      <div class="lb-controls">
        <button class="btn-ghost" onclick="zoomImg(1.3)">放大 +</button>
        <button class="btn-ghost" onclick="zoomImg(0.75)">缩小 -</button>
        <a class="btn-ghost" id="lbOpen" href="#" target="_blank" rel="noopener">新页查看</a>
        <a class="btn-dl" id="lbDl" href="#" download>下载原图</a>
        <button class="btn-ghost" onclick="closeLightbox()">关闭 ✕</button>
      </div>
    </div>
    <div class="lb-stage">
      <img id="lbImg" src="" alt="预览" />
    </div>
  </div>

  <script>
    let scale = 1;
    function openLightbox(src, title) {{
      scale = 1;
      const img = document.getElementById('lbImg');
      img.src = src;
      img.style.transform = 'scale(1)';
      document.getElementById('lbTitle').textContent = title;
      document.getElementById('lbDl').href = src;
      document.getElementById('lbOpen').href = src;
      document.getElementById('lightbox').classList.add('open');
    }}
    function closeLightbox() {{
      document.getElementById('lightbox').classList.remove('open');
    }}
    function zoomImg(factor) {{
      scale = Math.max(0.5, Math.min(4, scale * factor));
      document.getElementById('lbImg').style.transform = `scale(${{scale}})`;
    }}
    function resetZoom() {{
      scale = 1;
      document.getElementById('lbImg').style.transform = 'scale(1)';
    }}
    document.addEventListener('keydown', e => {{ if (e.key === 'Escape') closeLightbox(); }});
  </script>
</body>
</html>
"""
    with open(INDEX_HTML, "w", encoding="utf-8") as f:
        f.write(page)
    with open(NOJEKYLL, "w", encoding="utf-8") as f:
        f.write("")


def git_push(commit_msg):
    cmds = [
        ["git", "add", "-A"],
        ["git", "commit", "-m", commit_msg],
        ["git", "push"],
    ]
    for cmd in cmds:
        res = subprocess.run(cmd, cwd=BASE_DIR, capture_output=True, text=True)
        print(f"$ {' '.join(cmd)}")
        if res.stdout:
            print(res.stdout.strip())
        if res.stderr:
            print(res.stderr.strip())
        if res.returncode != 0 and "nothing to commit" not in (res.stdout + res.stderr):
            raise SystemExit(res.returncode)


def main():
    parser = argparse.ArgumentParser(description="同步课设文件夹内容并生成静态下载站")
    parser.add_argument("--push", action="store_true", help="生成后自动 git commit 并 push 到 GitHub Pages")
    parser.add_argument("-m", "--message", default=None, help="Git 提交说明")
    args = parser.parse_args()

    collected, zip_size = sync_files()
    build_html(collected, zip_size)
    print(f"已同步 {len(collected)} 个文件，打包 ZIP ({zip_size})，并重新生成 {INDEX_HTML}")

    if args.push:
        msg = args.message or f"Sync course design files ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M')})"
        git_push(msg)


if __name__ == "__main__":
    main()
