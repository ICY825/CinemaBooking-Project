"""Tạo báo cáo HTML từ kết quả Newman (reporter `json`), không cần cài thêm gói npm.

    npx -y newman@6 run postman/CinemaBooking.postman_collection.json \\
        --env-var baseUrl=http://localhost:8000 -r cli,json \\
        --reporter-json-export postman/reports/ket-qua.json
    python src/backend/scripts/newman_report.py postman/reports/ket-qua.json \\
        postman/reports/bao-cao-api.html

Báo cáo liệt kê từng request theo thư mục: method, URL, mã HTTP, thời gian, các kiểm tra
(đạt/trượt), body gửi và body nhận (token đăng nhập được che).
"""

from __future__ import annotations

import contextlib
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


_TOKEN = re.compile(r'("(?:access_token|refresh_token|token)"\s*:\s*")[^"]+(")')
_MAX_BODY = 4000


def _mask(text: str) -> str:
    return _TOKEN.sub(r"\1***\2", text)


def _pretty(text: str) -> str:
    with contextlib.suppress(ValueError, TypeError):
        text = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
    text = _mask(text)
    return text if len(text) <= _MAX_BODY else text[:_MAX_BODY] + "\n… (đã cắt bớt)"


def _url(request: dict[str, Any]) -> str:
    url = request["url"]
    host = ".".join(url.get("host") or [])
    port = f":{url['port']}" if url.get("port") else ""
    path = "/".join(url.get("path") or [])
    query = "&".join(
        f"{q['key']}={q.get('value', '')}" for q in url.get("query") or [] if not q.get("disabled")
    )
    return f"{url.get('protocol', 'http')}://{host}{port}/{path}" + (f"?{query}" if query else "")


def _response_body(response: dict[str, Any]) -> str:
    stream = response.get("stream") or {}
    data = bytes(stream.get("data") or [])
    return data.decode("utf-8", errors="replace")


def build(result: dict[str, Any]) -> str:
    run = result["run"]
    folder_of = {it["id"]: f["name"] for f in result["collection"]["item"] for it in f["item"]}
    folders: dict[str, list[dict[str, Any]]] = {f["name"]: [] for f in result["collection"]["item"]}
    for ex in run["executions"]:
        folders.setdefault(folder_of.get(ex["item"]["id"], "Khác"), []).append(ex)

    stats = run["stats"]
    timings = run["timings"]
    started = datetime.fromtimestamp(timings["started"] / 1000).strftime("%d/%m/%Y %H:%M:%S")
    duration = (timings["completed"] - timings["started"]) / 1000
    failed = stats["assertions"]["failed"] + stats["requests"]["failed"]

    sections = []
    for name, executions in folders.items():
        if not executions:
            continue
        rows = []
        folder_failed = 0
        for ex in executions:
            req, res = ex["request"], ex.get("response") or {}
            asserts = ex.get("assertions") or []
            bad = [a for a in asserts if a.get("error")]
            folder_failed += len(bad)
            checks = "".join(
                f'<li class="{"fail" if a.get("error") else "pass"}">'
                f"{'✗' if a.get('error') else '✓'} {html.escape(a['assertion'])}"
                + (
                    f'<div class="err">{html.escape(a["error"]["message"])}</div>'
                    if a.get("error")
                    else ""
                )
                + "</li>"
                for a in asserts
            )
            body = (req.get("body") or {}).get("raw") or ""
            code = res.get("code", "—")
            code_class = "ok" if isinstance(code, int) and code < 400 else "warn"
            rows.append(
                f"""
<details class="req{" has-fail" if bad else ""}">
  <summary>
    <span class="method m-{req["method"].lower()}">{req["method"]}</span>
    <span class="name">{html.escape(ex["item"]["name"])}</span>
    <span class="code {code_class}">{code}</span>
    <span class="time">{res.get("responseTime", 0)} ms</span>
    <span class="checks">{len(asserts) - len(bad)}/{len(asserts)}</span>
  </summary>
  <div class="detail">
    <div class="url">{html.escape(_url(req))}</div>
    <ul class="asserts">{checks}</ul>
    {"<h4>Body gửi đi</h4><pre>" + html.escape(_pretty(body)) + "</pre>" if body.strip() else ""}
    <h4>Body nhận về ({html.escape(str(res.get("status", "")))})</h4>
    <pre>{html.escape(_pretty(_response_body(res))) or "(rỗng)"}</pre>
  </div>
</details>"""
            )
        badge = f'<span class="badge {"bad" if folder_failed else "good"}">{"lỗi " + str(folder_failed) if folder_failed else "đạt"}</span>'
        sections.append(
            f'<section><h2>{html.escape(name)} {badge}<span class="count">{len(executions)} request</span></h2>{"".join(rows)}</section>'
        )

    verdict = "Tất cả đạt" if failed == 0 else f"{failed} lỗi"
    return f"""<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kết quả test API</title>
<style>
:root {{ --bg:#f7f7f5; --card:#fff; --text:#1d1d1b; --muted:#6b6b66; --line:#e3e2dd; --good:#1f7a4d; --bad:#b42318; --warn:#9a6700; --code:#f1f0ec; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#161615; --card:#1f1f1d; --text:#ecebe6; --muted:#a3a29b; --line:#33332f; --good:#4cc38a; --bad:#ff6b5e; --warn:#e3b341; --code:#2a2a27; }} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--text); font:15px/1.5 system-ui, "Segoe UI", sans-serif; }}
main {{ max-width:1000px; margin:0 auto; padding:24px 16px 64px; }}
h1 {{ font-size:24px; margin:0 0 4px; }}
.sub {{ color:var(--muted); margin:0 0 20px; }}
.summary {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; margin-bottom:28px; }}
.tile {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:12px 14px; }}
.tile b {{ display:block; font-size:22px; }}
.tile span {{ color:var(--muted); font-size:13px; }}
.verdict b {{ color:{"var(--good)" if failed == 0 else "var(--bad)"}; }}
section {{ margin-bottom:22px; }}
h2 {{ font-size:17px; display:flex; align-items:center; gap:10px; flex-wrap:wrap; }}
.count {{ color:var(--muted); font-weight:400; font-size:13px; }}
.badge {{ font-size:12px; padding:2px 8px; border-radius:99px; font-weight:600; }}
.badge.good {{ color:var(--good); border:1px solid var(--good); }}
.badge.bad {{ color:var(--bad); border:1px solid var(--bad); }}
details.req {{ background:var(--card); border:1px solid var(--line); border-radius:8px; margin:6px 0; }}
details.req.has-fail {{ border-color:var(--bad); }}
summary {{ display:flex; gap:10px; align-items:center; padding:9px 12px; cursor:pointer; flex-wrap:wrap; }}
.method {{ font:600 12px ui-monospace, monospace; min-width:54px; }}
.m-get {{ color:#2f6fdb; }} .m-post {{ color:var(--good); }} .m-patch, .m-put {{ color:var(--warn); }} .m-delete {{ color:var(--bad); }}
.name {{ flex:1; min-width:180px; }}
.code {{ font:600 13px ui-monospace, monospace; }} .code.ok {{ color:var(--good); }} .code.warn {{ color:var(--warn); }}
.time, .checks {{ color:var(--muted); font-size:13px; }}
.detail {{ padding:0 12px 12px; }}
.url {{ font:13px ui-monospace, monospace; color:var(--muted); word-break:break-all; margin-bottom:8px; }}
.asserts {{ list-style:none; padding:0; margin:0 0 8px; font-size:14px; }}
.asserts .pass {{ color:var(--good); }} .asserts .fail {{ color:var(--bad); }}
.err {{ font-size:13px; margin-left:18px; }}
h4 {{ margin:10px 0 4px; font-size:13px; color:var(--muted); font-weight:600; }}
pre {{ background:var(--code); border-radius:6px; padding:10px; overflow:auto; font:12.5px/1.45 ui-monospace, monospace; margin:0; max-height:360px; }}
</style></head>
<body><main>
<h1>Kết quả test API Cinema Booking</h1>
<p class="sub">Chạy Postman collection bằng Newman lúc {started}. Bấm vào từng request để xem chi tiết.</p>
<div class="summary">
  <div class="tile verdict"><b>{verdict}</b><span>kết luận</span></div>
  <div class="tile"><b>{stats["requests"]["total"]}</b><span>request</span></div>
  <div class="tile"><b>{stats["assertions"]["total"] - stats["assertions"]["failed"]}/{stats["assertions"]["total"]}</b><span>kiểm tra đạt</span></div>
  <div class="tile"><b>{round(timings["responseAverage"])} ms</b><span>thời gian phản hồi TB</span></div>
  <div class="tile"><b>{duration:.1f} s</b><span>tổng thời gian chạy</span></div>
</div>
{"".join(sections)}
</main></body></html>
"""


def main() -> None:
    source, target = Path(sys.argv[1]), Path(sys.argv[2])
    result = json.loads(source.read_text(encoding="utf-8"))
    target.write_text(build(result), encoding="utf-8")
    print(f"Đã tạo {target}")


if __name__ == "__main__":
    main()
