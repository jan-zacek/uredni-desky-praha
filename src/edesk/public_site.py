"""Veřejná statická stránka pro GitHub Pages.

Na rozdíl od lokálního provozního reportu (`edesk.report`) je tahle stránka určená
běžným lidem: jednoduché vyhledávání v aktuálních vyvěšených záznamech napříč
pražskými úředními deskami, bez interních údajů o bězích a alertech.
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from dateutil import parser as date_parser

from edesk.config import load_sources
from edesk.models import SourceConfig
from edesk.priority import classify_record
from edesk.report import REAL_ESTATE_LABELS, TRANSACTION_LABELS


DEFAULT_TIMEZONE = "Europe/Prague"
REPO_URL = "https://github.com/jan-zacek/uredni-desky-praha"
PRIORITY_LEVELS = {"none": 0, "priority": 1, "urgent": 2}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sestavení veřejné stránky pro GitHub Pages")
    parser.add_argument("--config", default="config/sources.yaml", help="Cesta ke konfiguraci zdrojů")
    parser.add_argument("--input", required=True, help="JSONL výstup z edesk.collect")
    parser.add_argument("--run-log", default=None, help="JSON run log z edesk.collect (stav zdrojů)")
    parser.add_argument("--output-dir", default="public", help="Cílový adresář statické stránky")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    summary = build_public_site(args.config, args.input, args.run_log, args.output_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["notices"] == 0:
        print("Žádné záznamy - stránku nepublikuji, aby nepřepsala poslední funkční verzi.")
        return 1
    return 0


def build_public_site(
    config_path: str | Path,
    input_path: str | Path,
    run_log_path: str | Path | None,
    output_dir: str | Path,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    sources = load_sources(config_path)
    timezone = ZoneInfo(sources[0].timezone if sources else DEFAULT_TIMEZONE)
    records = list(_read_jsonl(Path(input_path)))
    run_log = json.loads(Path(run_log_path).read_text(encoding="utf-8")) if run_log_path else {}
    generated = generated_at or _parse_datetime(run_log.get("generated_at")) or datetime.now(UTC)

    notices = sorted(
        (_public_notice(record, timezone) for record in records if record.get("title") and record.get("notice_url")),
        key=lambda item: (item["p"] or "", item["t"]),
        reverse=True,
    )
    payload = {
        "generated_at": generated.astimezone(timezone).isoformat(),
        "sources": _public_sources(sources, run_log, notices),
        "labels": {**TRANSACTION_LABELS, **REAL_ESTATE_LABELS},
        "notices": notices,
    }

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "notices.json").write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    _write_csv(out / "notices.csv", notices, {source["id"]: source["name"] for source in payload["sources"]})
    (out / "index.html").write_text(render_index_html(), encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")

    return {
        "output_dir": str(out),
        "notices": len(notices),
        "property_notices": sum(1 for notice in notices if notice["k"] > 0),
        "sources_ok": sum(1 for source in payload["sources"] if source["status"] == "ok"),
        "sources_total": len(payload["sources"]),
    }


def _public_notice(record: dict[str, Any], timezone: ZoneInfo) -> dict[str, Any]:
    decision = classify_record(record)
    tags = list(decision.transaction_hits) + list(decision.real_estate_hits) if decision.is_priority else []
    return {
        "s": str(record.get("source_id") or ""),
        "t": str(record.get("title") or "").strip(),
        "u": str(record.get("notice_url") or ""),
        "p": _local_date(record.get("published_at"), timezone),
        "v": _local_date(record.get("valid_until"), timezone),
        "a": str(record.get("agenda") or "").strip(),
        "d": [str(url) for url in record.get("document_urls") or [] if url],
        "k": PRIORITY_LEVELS[decision.priority_level],
        "x": tags,
    }


def _public_sources(
    sources: list[SourceConfig], run_log: dict[str, Any], notices: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    results = {str(result.get("source_id")): result for result in run_log.get("source_results") or []}
    counts: dict[str, int] = {}
    for notice in notices:
        counts[notice["s"]] = counts.get(notice["s"], 0) + 1

    public = []
    for source in sources:
        count = counts.get(source.source_id, 0)
        result = results.get(source.source_id)
        if not source.enabled:
            status = "skipped"
        elif result is not None:
            state = str(result.get("runtime_state") or "")
            status = "ok" if state in ("success", "suspect") else state or "failed"
        else:
            status = "ok" if count else "skipped"
        public.append(
            {
                "id": source.source_id,
                "name": source.name,
                "url": source.landing_url,
                "status": status,
                "count": count,
            }
        )
    return public


def _write_csv(path: Path, notices: list[dict[str, Any]], source_names: dict[str, str]) -> None:
    # UTF-8 s BOM, aby soubor správně otevřel i Excel.
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Úřad", "Název", "Vyvěšeno", "Visí do", "Agenda", "Majetek", "Odkaz", "Dokumenty"])
        for notice in notices:
            writer.writerow(
                [
                    source_names.get(notice["s"], notice["s"]),
                    notice["t"],
                    notice["p"] or "",
                    notice["v"] or "",
                    notice["a"],
                    "ano" if notice["k"] else "",
                    notice["u"],
                    " ".join(notice["d"]),
                ]
            )


def _local_date(value: Any, timezone: ZoneInfo) -> str | None:
    parsed = _parse_datetime(value)
    if parsed is None:
        return None
    return parsed.astimezone(timezone).date().isoformat()


def _parse_datetime(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        parsed = date_parser.isoparse(str(value))
    except (ValueError, OverflowError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def render_index_html() -> str:
    return INDEX_HTML.replace("__REPO_URL__", REPO_URL)


INDEX_HTML = r"""<!doctype html>
<html lang="cs">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Úřední desky Prahy</title>
<meta name="description" content="Vyhledávání ve vyvěšených oznámeních na úředních deskách Prahy a městských částí na jednom místě.">
<style>
:root {
  --bg: #f7f7f4;
  --surface: #ffffff;
  --text: #1c1c1a;
  --muted: #5d5d57;
  --border: #d9d9d2;
  --accent: #0b5cad;
  --accent-text: #ffffff;
  --tag-bg: #e8f0fa;
  --tag-text: #0b4a8a;
  --hot-bg: #fdecea;
  --hot-text: #9b1c12;
  --focus: #f0a500;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #161616;
    --surface: #202020;
    --text: #ececea;
    --muted: #a8a8a2;
    --border: #3a3a37;
    --accent: #6fb0f5;
    --accent-text: #0d1b2a;
    --tag-bg: #1d3047;
    --tag-text: #b9d8fa;
    --hot-bg: #4a1f1b;
    --hot-text: #ffc9c2;
    --focus: #f0a500;
  }
}
* { box-sizing: border-box; }
html { font-size: 112.5%; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif;
  line-height: 1.5;
}
a { color: var(--accent); }
a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible, summary:focus-visible {
  outline: 3px solid var(--focus);
  outline-offset: 2px;
}
.wrap { max-width: 960px; margin: 0 auto; padding: 0 16px; }
header { padding: 32px 0 8px; }
h1 { font-size: 2rem; line-height: 1.2; margin: 0 0 8px; }
.lead { font-size: 1.05rem; color: var(--muted); margin: 0 0 16px; max-width: 46em; }
.updated { font-size: .9rem; color: var(--muted); margin: 0; }
details.about {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px 16px;
  margin: 16px 0;
}
details.about summary { cursor: pointer; font-weight: 600; }
details.about p, details.about ul { margin: 8px 0; }
form.filters {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 16px;
  display: grid;
  gap: 12px;
  grid-template-columns: minmax(0, 1fr);
  margin: 16px 0;
}
@media (min-width: 720px) {
  form.filters { grid-template-columns: minmax(0, 2fr) minmax(0, 1fr) minmax(0, 1fr); align-items: end; }
  form.filters .check { grid-column: 1 / -1; }
}
.field { min-width: 0; }
.field label { display: block; font-weight: 600; margin-bottom: 4px; }
input[type="search"], select {
  width: 100%;
  font: inherit;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--bg);
  color: var(--text);
}
.check { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.check label { display: inline-flex; gap: 8px; align-items: center; margin-right: 16px; cursor: pointer; }
.check input { width: 20px; height: 20px; flex: none; }
.status { font-weight: 600; margin: 8px 0 12px; }
ul.results { list-style: none; padding: 0; margin: 0; display: grid; gap: 12px; }
.notice {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px 16px;
}
.notice h2 { font-size: 1.05rem; margin: 0 0 6px; line-height: 1.35; overflow-wrap: anywhere; }
.meta { color: var(--muted); font-size: .9rem; display: flex; flex-wrap: wrap; gap: 4px 16px; margin: 0; }
.meta .office { color: var(--text); font-weight: 600; }
.tags { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0 0; padding: 0; list-style: none; }
.tag { background: var(--tag-bg); color: var(--tag-text); border-radius: 999px; padding: 2px 10px; font-size: .82rem; }
.tag.hot { background: var(--hot-bg); color: var(--hot-text); font-weight: 600; }
.notice details { margin-top: 8px; font-size: .92rem; }
.notice details summary { cursor: pointer; color: var(--accent); }
.notice details ul { margin: 6px 0 0; padding-left: 20px; }
.notice details li { overflow-wrap: anywhere; }
.expired { opacity: .75; }
.more { margin: 20px 0; text-align: center; }
button {
  font: inherit;
  padding: 10px 20px;
  border-radius: 6px;
  border: 1px solid var(--accent);
  background: var(--accent);
  color: var(--accent-text);
  cursor: pointer;
}
button.secondary { background: transparent; color: var(--accent); }
.sources { columns: 2 220px; padding-left: 20px; }
.sources .off { color: var(--muted); }
footer { color: var(--muted); font-size: .9rem; padding: 24px 0 40px; border-top: 1px solid var(--border); margin-top: 32px; }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
</style>
</head>
<body>
<div class="wrap">
<header>
  <h1>Úřední desky Prahy</h1>
  <p class="lead">Co obce a městské části právě vyvěsily na své úřední desky – prodeje a pronájmy obecního majetku,
  stavební řízení, vyhlášky a další oznámení. Na jednom místě a s vyhledáváním.</p>
  <p class="updated" id="updated">Načítám data…</p>
</header>

<details class="about">
  <summary>Co je to úřední deska a jak stránku používat</summary>
  <p>Úřední deska je místo, kde úřad musí zveřejňovat rozhodnutí, oznámení a záměry – například když chce
  městská část prodat nebo pronajmout pozemek, byt či budovu. Na reakci je často jen 15–30 dní, a pak oznámení
  z desky zmizí. Každá městská část ho přitom vyvěšuje jinde a jinak.</p>
  <ul>
    <li>Do pole <strong>Hledat</strong> napište ulici, katastrální území, číslo parcely nebo cokoli z názvu
      (háčky a čárky psát nemusíte).</li>
    <li>V nabídce <strong>Úřad</strong> si vyberte svou městskou část.</li>
    <li>Volba <strong>Jen nakládání s majetkem</strong> ukáže prodeje, směny, pronájmy a další záměry s pozemky,
      byty a budovami – typicky věci, ke kterým se mohou občané vyjádřit.</li>
    <li>Kliknutím na název otevřete originál oznámení na webu úřadu.</li>
  </ul>
  <p>Stránka je neoficiální přehled. Závazné je vždy znění na úřední desce daného úřadu.</p>
</details>

<form class="filters" id="filters" role="search" onsubmit="return false">
  <div class="field">
    <label for="q">Hledat</label>
    <input id="q" name="q" type="search" autocomplete="off" placeholder="např. Nuselská, Michle, prodej bytu">
  </div>
  <div class="field">
    <label for="office">Úřad</label>
    <select id="office" name="urad"><option value="">Všechny úřady</option></select>
  </div>
  <div class="field">
    <label for="sort">Řadit</label>
    <select id="sort" name="razeni">
      <option value="new">Nejnovější</option>
      <option value="ending">Brzy zmizí z desky</option>
    </select>
  </div>
  <div class="check">
    <label><input type="checkbox" id="property" name="majetek"> Jen nakládání s majetkem (prodej, pronájem, směna…)</label>
    <label><input type="checkbox" id="expired" name="prosle"> Zobrazit i oznámení po termínu</label>
    <button type="button" class="secondary" id="reset">Zrušit filtry</button>
  </div>
</form>

<p class="status" id="status" role="status" aria-live="polite"></p>
<ul class="results" id="results"></ul>
<div class="more"><button type="button" id="more" hidden>Zobrazit další</button></div>

<section aria-labelledby="sources-title">
  <h2 id="sources-title">Které úřady sledujeme</h2>
  <p>Data se stahují automaticky několikrát denně z otevřených dat úředních desek. Úřady šedou barvou se zatím
  načíst nepodařilo nebo pro ně ještě nemáme převodník.</p>
  <ul class="sources" id="sources"></ul>
</section>

<footer>
  <p>Data ke stažení: <a href="notices.csv">CSV (otevře Excel)</a> · <a href="notices.json">JSON</a></p>
  <p>Open-source projekt <a href="__REPO_URL__">uredni-desky-praha</a> (licence MIT).
  Chybu nebo chybějící úřad můžete nahlásit přes <a href="__REPO_URL__/issues">GitHub Issues</a>.</p>
</footer>
</div>

<noscript><p class="wrap">Pro vyhledávání je potřeba zapnutý JavaScript. Data si můžete stáhnout jako
<a href="notices.csv">CSV</a>.</p></noscript>

<script>
(function () {
  "use strict";
  var PAGE = 50;
  var els = {
    q: document.getElementById("q"),
    office: document.getElementById("office"),
    sort: document.getElementById("sort"),
    property: document.getElementById("property"),
    expired: document.getElementById("expired"),
    reset: document.getElementById("reset"),
    status: document.getElementById("status"),
    results: document.getElementById("results"),
    more: document.getElementById("more"),
    updated: document.getElementById("updated"),
    sources: document.getElementById("sources")
  };
  var data = null, names = {}, matches = [], shown = 0, today = "";
  var HOT = { sale: 1, exchange: 1 };

  function fold(text) {
    return (text || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  }
  function czDate(iso) {
    if (!iso) return "";
    var p = iso.split("-");
    return Number(p[2]) + ". " + Number(p[1]) + ". " + p[0];
  }
  function localToday() {
    var d = new Date();
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  }
  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    if (attrs) for (var k in attrs) node.setAttribute(k, attrs[k]);
    if (text != null) node.textContent = text;
    return node;
  }
  function fileName(url) {
    var last = url.split("?")[0].split("/").pop() || url;
    try { last = decodeURIComponent(last); } catch (e) {}
    return last.split("#").pop() || url;
  }

  function readUrl() {
    var params = new URLSearchParams(location.search);
    els.q.value = params.get("q") || "";
    els.office.value = params.get("urad") || "";
    els.sort.value = params.get("razeni") === "ending" ? "ending" : "new";
    els.property.checked = params.get("majetek") === "1";
    els.expired.checked = params.get("prosle") === "1";
  }
  function writeUrl() {
    var params = new URLSearchParams();
    if (els.q.value.trim()) params.set("q", els.q.value.trim());
    if (els.office.value) params.set("urad", els.office.value);
    if (els.sort.value !== "new") params.set("razeni", els.sort.value);
    if (els.property.checked) params.set("majetek", "1");
    if (els.expired.checked) params.set("prosle", "1");
    var qs = params.toString();
    history.replaceState(null, "", qs ? "?" + qs : location.pathname);
  }

  function apply() {
    var words = fold(els.q.value).split(/\s+/).filter(Boolean);
    var office = els.office.value;
    var onlyProperty = els.property.checked;
    var withExpired = els.expired.checked;
    matches = data.notices.filter(function (n) {
      if (office && n.s !== office) return false;
      if (onlyProperty && !n.k) return false;
      if (!withExpired && n.v && n.v < today) return false;
      for (var i = 0; i < words.length; i++) if (n._f.indexOf(words[i]) === -1) return false;
      return true;
    });
    if (els.sort.value === "ending") {
      matches.sort(function (a, b) { return (a.v || "9999") < (b.v || "9999") ? -1 : (a.v || "9999") > (b.v || "9999") ? 1 : 0; });
    }
    els.results.textContent = "";
    shown = 0;
    renderMore();
    var n = matches.length;
    els.status.textContent = n === 0
      ? "Nic jsme nenašli. Zkuste jiné slovo nebo zrušte filtry."
      : "Nalezeno " + n.toLocaleString("cs-CZ") + " oznámení.";
    writeUrl();
  }

  function renderMore() {
    var frag = document.createDocumentFragment();
    var end = Math.min(shown + PAGE, matches.length);
    for (var i = shown; i < end; i++) frag.appendChild(card(matches[i]));
    els.results.appendChild(frag);
    shown = end;
    var left = matches.length - shown;
    els.more.hidden = left <= 0;
    els.more.textContent = "Zobrazit další (" + Math.min(PAGE, left) + " z " + left.toLocaleString("cs-CZ") + ")";
  }

  function card(n) {
    var li = el("li", { "class": "notice" + (n.v && n.v < today ? " expired" : "") });
    var h = el("h2");
    var a = el("a", { href: n.u, rel: "noopener" }, n.t);
    h.appendChild(a);
    li.appendChild(h);
    var meta = el("p", { "class": "meta" });
    meta.appendChild(el("span", { "class": "office" }, names[n.s] || n.s));
    if (n.p) meta.appendChild(el("span", null, "Vyvěšeno " + czDate(n.p)));
    if (n.v) meta.appendChild(el("span", null, (n.v < today ? "Viselo do " : "Visí do ") + czDate(n.v)));
    if (n.a) meta.appendChild(el("span", null, n.a));
    li.appendChild(meta);
    if (n.x.length) {
      var tags = el("ul", { "class": "tags", "aria-label": "Typ" });
      n.x.forEach(function (key) {
        tags.appendChild(el("li", { "class": "tag" + (HOT[key] ? " hot" : "") }, data.labels[key] || key));
      });
      li.appendChild(tags);
    }
    if (n.d.length) {
      var det = el("details");
      det.appendChild(el("summary", null, "Dokumenty (" + n.d.length + ")"));
      var list = el("ul");
      n.d.forEach(function (url) {
        var item = el("li");
        item.appendChild(el("a", { href: url, rel: "noopener" }, fileName(url)));
        list.appendChild(item);
      });
      det.appendChild(list);
      li.appendChild(det);
    }
    return li;
  }

  function renderSources() {
    var ok = data.sources.filter(function (s) { return s.status === "ok" && s.count > 0; });
    ok.slice().sort(function (a, b) { return a.name.localeCompare(b.name, "cs", { numeric: true }); }).forEach(function (s) {
      els.office.appendChild(el("option", { value: s.id }, s.name + " (" + s.count + ")"));
    });
    data.sources.forEach(function (s) {
      var li = el("li", s.status === "ok" ? null : { "class": "off" });
      var a = el("a", { href: s.url, rel: "noopener" }, s.name);
      li.appendChild(a);
      if (s.status !== "ok") li.appendChild(document.createTextNode(" – zatím nenačteno"));
      els.sources.appendChild(li);
    });
  }

  function start(payload) {
    data = payload;
    today = localToday();
    data.sources.forEach(function (s) { names[s.id] = s.name; });
    data.notices.forEach(function (n) { n._f = fold(n.t + " " + n.a + " " + (names[n.s] || "")); });
    var when = new Date(data.generated_at);
    els.updated.textContent = "Aktualizováno " + when.toLocaleString("cs-CZ", { dateStyle: "long", timeStyle: "short" }) +
      " · " + data.notices.length.toLocaleString("cs-CZ") + " oznámení z " +
      data.sources.filter(function (s) { return s.status === "ok"; }).length + " úředních desek";
    renderSources();
    readUrl();
    var timer;
    els.q.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(apply, 200); });
    [els.office, els.sort, els.property, els.expired].forEach(function (e) { e.addEventListener("change", apply); });
    els.reset.addEventListener("click", function () {
      els.q.value = ""; els.office.value = ""; els.sort.value = "new";
      els.property.checked = false; els.expired.checked = false;
      apply();
      els.q.focus();
    });
    els.more.addEventListener("click", renderMore);
    apply();
  }

  fetch("notices.json", { cache: "no-cache" })
    .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(start)
    .catch(function () {
      els.updated.textContent = "";
      els.status.textContent = "Data se nepodařilo načíst. Zkuste stránku obnovit, nebo stáhněte CSV níže.";
    });
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
