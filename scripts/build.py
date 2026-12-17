import csv
import html
import json
import os
import re
import shutil
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import markdown

# ==========================================
# デバッグログ設定（完成後は DEBUG = False で一括無効化可能）
# ==========================================
DEBUG = True
JST = timezone(timedelta(hours=9))
ROOT_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT_DIR / "log"
LOG_FILE = None

if DEBUG:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(JST).strftime("%Y%m%d_%H%M%S")
    LOG_FILE = LOG_DIR / f"debug_log_{ts}.txt"


def log_debug(message: str) -> None:
    """デバッグログをファイルと標準出力へ記録"""
    now_str = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{now_str}] {message}"
    print(line)
    if DEBUG and LOG_FILE:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")


# ==========================================
# 定数・設定
# ==========================================
INBOX_DIR = ROOT_DIR / "inbox"
ITEMS_DIR = ROOT_DIR / "items"
VIEWS_DIR = ROOT_DIR / "views"
ITEMS_JSON = ROOT_DIR / "items.json"

AUTO_GEN_MARKER = "<!-- AUTO-GENERATED-BY-PORTAL -->"

# セキュリティ上、公開をブロックする拡張子
BLOCKED_EXTS = {".eml"}

# 拡張子カテゴリ定義
HTML_EXTS = {".html", ".htm"}
MD_EXTS = {".md", ".markdown"}
DATA_TEXT_EXTS = {".txt", ".log", ".csv", ".tsv", ".json", ".yaml", ".yml"}
CODE_EXTS = {".py", ".js", ".css", ".sql", ".ps1", ".bat", ".ahk"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif"}
MEDIA_EXTS = {".pdf"} | IMAGE_EXTS

DATE_PREFIX_RE = re.compile(r"^(\d{8})_")


# ==========================================
# ユーティリティ関数
# ==========================================
def read_text_safely(path: Path) -> str:
    """UTF-8 / UTF-8(BOM) / CP932(Shift_JIS) の順で安全に読み込む"""
    for enc in ("utf-8-sig", "utf-8", "cp932", "latin-1"):
        try:
            return path.read_text(encoding=enc)
        except Exception:
            continue
    return ""


def encode_rel_path(path_str: str) -> str:
    """日本語やスペースを含む相対パスをURLエンコード"""
    return "/".join(quote(part) for part in path_str.split("/"))


def get_unique_dest(dest_dir: Path, base_name: str, is_dir: bool) -> Path:
    """同日・同名衝突時に _2, _3 の連番を付与して一意なパスを返す"""
    candidate = dest_dir / base_name
    if not candidate.exists():
        return candidate

    counter = 2
    if is_dir:
        while True:
            cand = dest_dir / f"{base_name}_{counter}"
            if not cand.exists():
                return cand
            counter += 1
    else:
        stem = Path(base_name).stem
        suffix = Path(base_name).suffix
        while True:
            cand = dest_dir / f"{stem}_{counter}{suffix}"
            if not cand.exists():
                return cand
            counter += 1


def extract_html_title(path: Path) -> str:
    """HTMLファイルから <title> を抽出"""
    text = read_text_safely(path)
    m = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
    if m:
        title = re.sub(r"\s+", " ", html.unescape(m.group(1))).strip()
        if title:
            return title
    return ""


def extract_md_title(text: str) -> str:
    """Markdownの先頭 # 見出しからタイトルを抽出"""
    for line in text.splitlines():
        m = re.match(r"^\s*#\s+(.+)$", line)
        if m:
            return m.group(1).strip()
    return ""


def strip_date_prefix(name: str) -> str:
    """先頭の YYYYMMDD_ を除いた表示用ファイル名を返す"""
    return DATE_PREFIX_RE.sub("", name, count=1)


def extract_date_str(name: str, path: Path) -> str:
    """ファイル名先頭の YYYYMMDD_ から YYYY-MM-DD を取得"""
    m = DATE_PREFIX_RE.match(name)
    if m:
        raw = m.group(1)
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=JST)
    return mtime.strftime("%Y-%m-%d")


# ==========================================
# 閲覧用HTMLテンプレート生成
# ==========================================
VIEWER_HTML_TEMPLATE = f"""{AUTO_GEN_MARKER}
<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>__TITLE__</title>
  <style>
    :root {{
      --bg: #f8fafc;
      --card: #ffffff;
      --text: #1e293b;
      --muted: #64748b;
      --border: #e2e8f0;
      --accent: #2563eb;
      --accent-hover: #1d4ed8;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 16px;
      font-family: "BIZ UDPGothic", "Noto Sans JP", system-ui, -apple-system, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.7;
    }}
    .container {{
      max-width: 960px;
      margin: 0 auto;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 20px 24px;
      box-shadow: 0 1px 3px rgba(0,0,0,0.05);
    }}
    .toolbar {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
      justify-content: space-between;
      padding-bottom: 14px;
      margin-bottom: 20px;
      border-bottom: 1px solid var(--border);
    }}
    .btn-group {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 8px 14px;
      font-size: 14px;
      font-weight: 600;
      border-radius: 8px;
      text-decoration: none;
      cursor: pointer;
      border: 1px solid var(--border);
      background: #fff;
      color: var(--text);
      transition: background 0.15s;
    }}
    .btn:hover {{ background: #f1f5f9; }}
    .btn-primary {{
      background: var(--accent);
      color: #fff;
      border-color: var(--accent);
    }}
    .btn-primary:hover {{ background: var(--accent-hover); }}
    .meta {{
      font-size: 13px;
      color: var(--muted);
    }}
    /* Markdown・コンテンツ装飾 */
    .content h1, .content h2, .content h3 {{
      margin-top: 1.5em;
      margin-bottom: 0.6em;
      line-height: 1.35;
    }}
    .content h1 {{ font-size: 1.7em; border-bottom: 2px solid var(--border); padding-bottom: 6px; }}
    .content h2 {{ font-size: 1.35em; border-bottom: 1px solid var(--border); padding-bottom: 4px; }}
    .content img {{ max-width: 100%; height: auto; border-radius: 6px; }}
    .content blockquote {{
      margin: 1em 0;
      padding: 8px 16px;
      border-left: 4px solid var(--accent);
      background: #f1f5f9;
      color: #334155;
    }}
    .content pre {{
      background: #0f172a;
      color: #f8fafc;
      padding: 16px;
      border-radius: 8px;
      overflow-x: auto;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 13.5px;
      line-height: 1.55;
    }}
    .content pre.wrap {{
      white-space: pre-wrap;
      word-break: break-word;
      background: #f8fafc;
      color: var(--text);
      border: 1px solid var(--border);
    }}
    .content code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      background: #f1f5f9;
      padding: 2px 5px;
      border-radius: 4px;
      font-size: 0.92em;
    }}
    .content pre code {{
      background: transparent;
      padding: 0;
      color: inherit;
    }}
    .table-wrap {{
      overflow-x: auto;
      margin: 16px 0;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 14px;
    }}
    th, td {{
      border: 1px solid var(--border);
      padding: 8px 12px;
      text-align: left;
    }}
    th {{
      background: #f1f5f9;
      font-weight: 700;
    }}
    tr:nth-child(even) td {{ background: #fafafa; }}
    .file-list {{
      list-style: none;
      padding: 0;
      margin: 0;
    }}
    .file-list li {{
      border-bottom: 1px solid var(--border);
    }}
    .file-list a {{
      display: block;
      padding: 12px 8px;
      color: var(--accent);
      text-decoration: none;
      font-weight: 500;
    }}
    .file-list a:hover {{ background: #f8fafc; }}
    @media (max-width: 600px) {{
      body {{ padding: 8px; }}
      .container {{ padding: 14px; }}
    }}
  </style>
</head>
<body>
  <div class="container">
    <div class="toolbar">
      <div class="btn-group">
        <a class="btn" href="__HOME_URL__">← 一覧へ戻る</a>
        __DOWNLOAD_BTN__
        __COPY_BTN__
      </div>
      <div class="meta">__META__</div>
    </div>
    <main class="content">
      __BODY__
    </main>
  </div>
  __EXTRA_SCRIPT__
</body>
</html>
"""


def render_viewer_html(
    title: str,
    body_html: str,
    home_url: str,
    download_url: str = "",
    download_label: str = "元ファイルをダウンロード",
    meta_text: str = "",
    enable_copy: bool = False,
) -> str:
    dl_btn = ""
    if download_url:
        dl_btn = f'<a class="btn btn-primary" href="{download_url}" download>⬇ {html.escape(download_label)}</a>'

    copy_btn = ""
    extra_script = ""
    if enable_copy:
        copy_btn = '<button type="button" class="btn" id="copyCodeBtn">📋 コードをコピー</button>'
        extra_script = """
  <script>
    document.getElementById('copyCodeBtn')?.addEventListener('click', async () => {
      const codeEl = document.getElementById('rawCodeBlock');
      if (!codeEl) return;
      try {
        await navigator.clipboard.writeText(codeEl.textContent);
        const btn = document.getElementById('copyCodeBtn');
        const orig = btn.textContent;
        btn.textContent = '✅ コピーしました';
        setTimeout(() => btn.textContent = orig, 1800);
      } catch (e) {
        alert('コピーに失敗しました');
      }
    });
  </script>"""

    return (
        VIEWER_HTML_TEMPLATE.replace("__TITLE__", html.escape(title))
        .replace("__HOME_URL__", home_url)
        .replace("__DOWNLOAD_BTN__", dl_btn)
        .replace("__COPY_BTN__", copy_btn)
        .replace("__META__", html.escape(meta_text))
        .replace("__BODY__", body_html)
        .replace("__EXTRA_SCRIPT__", extra_script)
    )


def convert_md_to_html_body(md_text: str) -> str:
    """MarkdownをHTML本文へ変換"""
    return markdown.markdown(
        md_text,
        extensions=["tables", "fenced_code", "nl2br", "sane_lists"],
    )


def convert_csv_to_html_body(text: str, delimiter: str) -> str:
    """CSV/TSVをHTMLテーブルへ変換"""
    rows = list(csv.reader(text.splitlines(), delimiter=delimiter))
    if not rows:
        return "<p>データが空です。</p>"

    parts = ['<div class="table-wrap"><table>']
    header = rows[0]
    parts.append("<thead><tr>" + "".join(f"<th>{html.escape(c)}</th>" for c in header) + "</tr></thead>")
    parts.append("<tbody>")
    for row in rows[1:]:
        parts.append("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in row) + "</tr>")
    parts.append("</tbody></table></div>")
    return "".join(parts)


# ==========================================
# メイン処理1: inbox/ -> items/ へ自動リネーム移動
# ==========================================
def process_inbox() -> None:
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    ITEMS_DIR.mkdir(parents=True, exist_ok=True)

    today_str = datetime.now(JST).strftime("%Y%m%d")
    entries = sorted(INBOX_DIR.iterdir(), key=lambda p: p.name)
    log_debug(f"inbox/ スキャン開始: {len(entries)} 件検出")

    for entry in entries:
        # 隠しファイル（.gitkeep等）はスキップ
        if entry.name.startswith("."):
            continue

        # 安全装置: 禁止拡張子（.eml等）は公開せず削除
        if entry.is_file() and entry.suffix.lower() in BLOCKED_EXTS:
            log_debug(f"[SECURITY BLOCK] 禁止拡張子のため除外・削除しました: {entry.name}")
            entry.unlink()
            continue

        # フォルダ内の禁止拡張子も事前に除去
        if entry.is_dir():
            for sub in list(entry.rglob("*")):
                if sub.is_file() and sub.suffix.lower() in BLOCKED_EXTS:
                    log_debug(f"[SECURITY BLOCK] フォルダ内の禁止拡張子を削除: {sub}")
                    sub.unlink()

        # 日付プレフィックス付与（すでに YYYYMMDD_ があれば二重付与しない）
        if DATE_PREFIX_RE.match(entry.name):
            new_name = entry.name
        else:
            new_name = f"{today_str}_{entry.name}"

        dest = get_unique_dest(ITEMS_DIR, new_name, is_dir=entry.is_dir())
        shutil.move(str(entry), str(dest))
        log_debug(f"移動完了: inbox/{entry.name} -> items/{dest.name}")


# ==========================================
# メイン処理2: items/ をスキャンして views/ と items.json を生成
# ==========================================
def build_portal() -> None:
    # views/ をクリーンアップして再作成
    if VIEWS_DIR.exists():
        shutil.rmtree(VIEWS_DIR)
    VIEWS_DIR.mkdir(parents=True, exist_ok=True)

    portal_items = []
    entries = sorted(ITEMS_DIR.iterdir(), key=lambda p: p.name, reverse=True)
    log_debug(f"items/ スキャン開始: {len(entries)} 件")

    for entry in entries:
        if entry.name.startswith("."):
            continue

        date_str = extract_date_str(entry.name, entry)
        clean_name = strip_date_prefix(entry.name)

        # ----- フォルダ単位の処理 -----
        if entry.is_dir():
            item = process_folder_item(entry, date_str, clean_name)
            if item:
                portal_items.append(item)
            continue

        # ----- 単体ファイルの処理 -----
        ext = entry.suffix.lower()
        if ext in BLOCKED_EXTS:
            log_debug(f"[SECURITY SKIP] items内の禁止拡張子をスキップ: {entry.name}")
            continue

        item = process_file_item(entry, ext, date_str, clean_name)
        if item:
            portal_items.append(item)

    # 日付降順 -> 名前降順でソート
    portal_items.sort(key=lambda x: (x["date"], x["filename"]), reverse=True)

    output_data = {
        "updated_at": datetime.now(JST).strftime("%Y-%m-%d %H:%M JST"),
        "count": len(portal_items),
        "items": portal_items,
    }
    ITEMS_JSON.write_text(json.dumps(output_data, ensure_ascii=False, indent=2), encoding="utf-8")
    log_debug(f"items.json 生成完了: {len(portal_items)} 件登録")


def process_folder_item(folder: Path, date_str: str, clean_name: str) -> dict:
    index_file = folder / "index.html"
    is_user_index = False
    if index_file.exists():
        content = read_text_safely(index_file)
        if AUTO_GEN_MARKER not in content:
            is_user_index = True

    folder_url = encode_rel_path(f"items/{folder.name}/")
    title = clean_name

    if is_user_index:
        extracted = extract_html_title(index_file)
        if extracted:
            title = extracted
        log_debug(f"フォルダ(既存index.html): {folder.name} -> {title}")
    else:
        # README.md またはフォルダ内唯一の .md を探す
        readme = None
        for f in folder.iterdir():
            if f.is_file() and f.name.lower() == "readme.md":
                readme = f
                break
        if not readme:
            mds = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in MD_EXTS]
            if len(mds) == 1:
                readme = mds[0]

        if readme:
            md_text = read_text_safely(readme)
            extracted = extract_md_title(md_text)
            if extracted:
                title = extracted
            body_html = convert_md_to_html_body(md_text)
            rendered = render_viewer_html(
                title=title,
                body_html=body_html,
                home_url="../../index.html",
                download_url=encode_rel_path(readme.name),
                download_label=f"元ファイル ({readme.name}) をダウンロード",
                meta_text=f"{date_str} | フォルダ",
            )
            index_file.write_text(rendered, encoding="utf-8")
            log_debug(f"フォルダ(MDからindex.html生成): {folder.name} -> {title}")
        else:
            # 入口がない場合はフォルダ内ファイル一覧の index.html を自動生成
            links = []
            for f in sorted(folder.rglob("*")):
                if f.is_file() and f.name != "index.html" and not f.name.startswith("."):
                    rel = f.relative_to(folder).as_posix()
                    links.append(f'<li><a href="{encode_rel_path(rel)}">{html.escape(rel)}</a></li>')
            body_html = f"<h1>📁 {html.escape(clean_name)}</h1>"
            if links:
                body_html += '<ul class="file-list">' + "".join(links) + "</ul>"
            else:
                body_html += "<p>表示できるファイルがありません。</p>"

            rendered = render_viewer_html(
                title=clean_name,
                body_html=body_html,
                home_url="../../index.html",
                meta_text=f"{date_str} | フォルダ一覧",
            )
            index_file.write_text(rendered, encoding="utf-8")
            log_debug(f"フォルダ(自動ファイル一覧生成): {folder.name}")

    return {
        "title": title,
        "filename": folder.name,
        "date": date_str,
        "category": "folder",
        "ext": "FOLDER",
        "url": folder_url,
        "download_url": "",
        "is_image": False,
        "is_download": False,
    }


def process_file_item(file_path: Path, ext: str, date_str: str, clean_name: str) -> dict:
    raw_rel_url = encode_rel_path(f"items/{file_path.name}")
    dl_from_view = encode_rel_path(f"../items/{file_path.name}")

    # 1. HTML
    if ext in HTML_EXTS:
        title = extract_html_title(file_path) or Path(clean_name).stem
        return {
            "title": title,
            "filename": file_path.name,
            "date": date_str,
            "category": "html",
            "ext": ext.lstrip(".").upper(),
            "url": raw_rel_url,
            "download_url": raw_rel_url,
            "is_image": False,
            "is_download": False,
        }

    # 2. Markdown
    if ext in MD_EXTS:
        md_text = read_text_safely(file_path)
        title = extract_md_title(md_text) or Path(clean_name).stem
        body_html = convert_md_to_html_body(md_text)
        view_name = f"{file_path.name}.html"
        rendered = render_viewer_html(
            title=title,
            body_html=body_html,
            home_url="../index.html",
            download_url=dl_from_view,
            download_label=f"元のMarkdown ({ext}) をダウンロード",
            meta_text=f"{date_str} | {file_path.name}",
        )
        (VIEWS_DIR / view_name).write_text(rendered, encoding="utf-8")
        return {
            "title": title,
            "filename": file_path.name,
            "date": date_str,
            "category": "md",
            "ext": "MD",
            "url": encode_rel_path(f"views/{view_name}"),
            "download_url": raw_rel_url,
            "is_image": False,
            "is_download": False,
        }

    # 3. テキスト・データ系
    if ext in DATA_TEXT_EXTS:
        raw_text = read_text_safely(file_path)
        title = Path(clean_name).stem
        if ext in {".csv", ".tsv"}:
            delim = "\t" if ext == ".tsv" else ","
            body_html = f"<h1>{html.escape(clean_name)}</h1>" + convert_csv_to_html_body(raw_text, delim)
        elif ext == ".json":
            try:
                formatted = json.dumps(json.loads(raw_text), ensure_ascii=False, indent=2)
            except Exception:
                formatted = raw_text
            body_html = f'<h1>{html.escape(clean_name)}</h1><pre id="rawCodeBlock"><code>{html.escape(formatted)}</code></pre>'
        else:
            body_html = f'<h1>{html.escape(clean_name)}</h1><pre class="wrap" id="rawCodeBlock">{html.escape(raw_text)}</pre>'

        view_name = f"{file_path.name}.html"
        rendered = render_viewer_html(
            title=title,
            body_html=body_html,
            home_url="../index.html",
            download_url=dl_from_view,
            download_label=f"元ファイル ({ext}) をダウンロード",
            meta_text=f"{date_str} | {file_path.name}",
            enable_copy=(ext in {".json", ".yaml", ".yml"}),
        )
        (VIEWS_DIR / view_name).write_text(rendered, encoding="utf-8")
        return {
            "title": title,
            "filename": file_path.name,
            "date": date_str,
            "category": "data",
            "ext": ext.lstrip(".").upper(),
            "url": encode_rel_path(f"views/{view_name}"),
            "download_url": raw_rel_url,
            "is_image": False,
            "is_download": False,
        }

    # 4. コード・スクリプト系
    if ext in CODE_EXTS:
        raw_text = read_text_safely(file_path)
        title = clean_name
        body_html = f'<h1>{html.escape(clean_name)}</h1><pre id="rawCodeBlock"><code>{html.escape(raw_text)}</code></pre>'
        view_name = f"{file_path.name}.html"
        rendered = render_viewer_html(
            title=title,
            body_html=body_html,
            home_url="../index.html",
            download_url=dl_from_view,
            download_label=f"元ファイル ({ext}) をダウンロード",
            meta_text=f"{date_str} | {file_path.name}",
            enable_copy=True,
        )
        (VIEWS_DIR / view_name).write_text(rendered, encoding="utf-8")
        return {
            "title": title,
            "filename": file_path.name,
            "date": date_str,
            "category": "code",
            "ext": ext.lstrip(".").upper(),
            "url": encode_rel_path(f"views/{view_name}"),
            "download_url": raw_rel_url,
            "is_image": False,
            "is_download": False,
        }

    # 5. 資料・画像（ブラウザ標準表示）
    if ext in MEDIA_EXTS:
        return {
            "title": Path(clean_name).stem,
            "filename": file_path.name,
            "date": date_str,
            "category": "media",
            "ext": ext.lstrip(".").upper(),
            "url": raw_rel_url,
            "download_url": raw_rel_url,
            "is_image": ext in IMAGE_EXTS,
            "is_download": False,
        }

    # 6. 万能枠（フォールバック：ダウンロード専用カード）
    return {
        "title": clean_name,
        "filename": file_path.name,
        "date": date_str,
        "category": "other",
        "ext": ext.lstrip(".").upper() if ext else "FILE",
        "url": raw_rel_url,
        "download_url": raw_rel_url,
        "is_image": False,
        "is_download": True,
    }


def main() -> None:
    log_debug("=== ポータルビルド開始 ===")
    try:
        process_inbox()
        build_portal()
        log_debug("=== ポータルビルド正常終了 ===")
    except Exception:
        log_debug("エラーが発生しました:\n" + traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
