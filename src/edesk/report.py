from __future__ import annotations

import ast
import html
import json
import sqlite3
from datetime import datetime, timedelta, timezone as utc_timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from edesk.priority import is_info_106_record, is_temporary_use_record


TRANSACTION_LABELS = {
    "sale": "Prodej",
    "exchange": "Směna",
    "temporary_use": "Zábor / dočasné užití",
    "lease": "Pronájem",
    "intent": "Záměr",
    "transfer": "Převod",
    "easement": "Věcné břemeno",
}

REAL_ESTATE_LABELS = {
    "land": "Pozemek",
    "cadastral_area": "Katastrální území",
    "property": "Nemovitost / majetek",
    "unit": "Byt / nebytová jednotka",
    "building": "Stavba / budova",
}

CATEGORY_LABELS = {
    "information": "Poskytnutí informace",
}


def write_html_report(database_path: str | Path, output_path: str | Path, timezone: str = "Europe/Prague") -> None:
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        html_text = render_html_report(connection, timezone=timezone)
    finally:
        connection.close()

    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html_text, encoding="utf-8")


def render_html_report(connection: sqlite3.Connection, timezone: str = "Europe/Prague") -> str:
    user_timezone = _safe_timezone(timezone)
    latest_run = _one(
        connection,
        """
        select *
        from runs
        order by generated_at desc, run_id desc
        limit 1
        """,
    )
    latest_run_id = latest_run["run_id"] if latest_run else ""
    archive_cutoff_date = _archive_cutoff_date(latest_run, user_timezone)
    recent_runs = _all(
        connection,
        """
        select run_id, generated_at, notices_collected, changes_detected
        from runs
        order by generated_at desc, run_id desc
        limit 10
        """,
    )
    source_health = _all(
        connection,
        """
        select
          s.source_id,
          s.name,
          s.enabled,
          s.config_status,
          s.attachment_mode,
          s.disabled_reason,
          s.notes,
          coalesce(h.runtime_state, 'missing') as runtime_state,
          coalesce(h.notice_count, 0) as notice_count,
          h.error
        from sources s
        left join source_health h
          on h.source_id = s.source_id
         and h.run_id = ?
        order by s.source_id
        """,
        (latest_run_id,),
    )
    problem_sources = _problem_sources(source_health)
    latest_alerts = _all(
        connection,
        """
        select
          a.priority_level,
          a.source_id,
          a.notice_id,
          a.title,
          a.notice_url,
          a.published_at,
          a.valid_until,
          a.transaction_hits,
          a.real_estate_hits,
          a.document_urls,
          case when sa.alert_id is null then 0 else 1 end as sent
        from alerts a
        left join sent_alerts sa on sa.alert_id = a.alert_id
        where a.run_id = ?
        order by case a.priority_level when 'urgent' then 0 else 1 end, a.source_id, a.title
        limit 500
        """,
        (latest_run_id,),
    )
    p4_notices = _all(
        connection,
        """
        select
          n.notice_id,
          n.source_id,
          n.source_name,
          n.title,
          n.notice_url,
          n.published_at,
          n.valid_until,
          n.agenda,
          n.document_urls_json,
          coalesce(a.priority_level, '') as priority_level,
          coalesce(a.transaction_hits, '') as transaction_hits,
          coalesce(a.real_estate_hits, '') as real_estate_hits,
          case when a.alert_id is null then 0 else 1 end as is_alert
        from notices n
        left join alerts a
          on a.run_id = ?
         and a.notice_id = n.notice_id
        where n.last_run_id = ?
          and n.source_id = 'p4'
        order by coalesce(n.published_at, '') desc, n.title
        limit 300
        """,
        (latest_run_id, latest_run_id),
    )
    counts = _report_counts(connection, latest_run_id, len(problem_sources), archive_cutoff_date)
    recent_dates = _recent_local_dates(latest_run, user_timezone)
    interesting_alerts = [
        row
        for row in latest_alerts
        if _local_date_key(row["published_at"], user_timezone) in recent_dates
        and not _is_expired(row["valid_until"], user_timezone, archive_cutoff_date)
    ]

    return "\n".join(
        [
            "<!doctype html>",
            '<html lang="cs">',
            "<head>",
            '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            "<title>Úřední desky - lokální report</title>",
            _styles(),
            "</head>",
            "<body>",
            "<main>",
            "<h1>Úřední desky - lokální report</h1>",
            _summary_section(latest_run, counts, user_timezone),
            _filter_toolbar_section(recent_dates),
            _interesting_section(interesting_alerts, user_timezone, recent_dates, archive_cutoff_date),
            _problem_sources_section(problem_sources),
            _alerts_section(latest_alerts, user_timezone, recent_dates, archive_cutoff_date),
            _p4_section(p4_notices, user_timezone, recent_dates, archive_cutoff_date),
            _source_health_section(source_health),
            _recent_runs_section(recent_runs, user_timezone),
            "</main>",
            _scripts(),
            "</body>",
            "</html>",
        ]
    )


def _summary_section(latest_run: sqlite3.Row | None, counts: dict[str, int], user_timezone: ZoneInfo) -> str:
    if latest_run is None:
        return "<section><h2>Souhrn</h2><p>Zatím nejsou importovaná žádná data.</p></section>"

    cards = [
        ("Poslední běh", _time_html(_parse_run_id(latest_run["run_id"]), user_timezone), latest_run["run_id"], True),
        ("Vygenerováno", _time_html(latest_run["generated_at"], user_timezone), latest_run["generated_at"], True),
        ("Záznamy v běhu", latest_run["notices_collected"], None, False),
        ("Změny v běhu", latest_run["changes_detected"], None, False),
        ("Aktuální záznamy", counts["current_notices"], None, False),
        ("Unikátní záznamy", counts["notices_total"], None, False),
        ("Legacy PA reference", counts["legacy_notices_total"], None, False),
        ("Priority v běhu", counts["latest_alerts"], None, False),
        ("Aktivní priority", counts["active_latest_alerts"], None, False),
        ("Archivní priority", counts["archive_latest_alerts"], None, False),
        ("Urgentní v běhu", counts["latest_urgent_alerts"], None, False),
        ("P4 aktuálně", counts["p4_current_notices"], None, False),
        ("P4 priority", counts["p4_latest_alerts"], None, False),
        ("Zdroje k pozornosti", counts["problem_sources"], None, False),
        ("Odeslané alerty", counts["sent_alerts"], None, False),
        ("Záznamy s přílohami", counts["notices_with_documents"], None, False),
    ]
    return (
        "<section>"
        "<h2>Souhrn</h2>"
        '<div class="cards">'
        + "".join(_summary_card(label, value, title, html_value) for label, value, title, html_value in cards)
        + "</div>"
        "</section>"
    )


def _filter_toolbar_section(recent_dates: set[str]) -> str:
    filters = [
        ("active", "Aktivní"),
        ("all", "Vše"),
        ("archive", "Archivní"),
        ("recent", "Dnes/včera"),
        ("urgent", "Urgentní"),
        ("p4", "Praha 4"),
        ("unsent", "Neodeslané"),
        ("documents", "S přílohami"),
        ("failed", "Chybové zdroje"),
    ]
    buttons = "".join(
        f'<button type="button" class="filter-button{" active" if key == "active" else ""}" data-filter="{_attr(key)}">{_e(label)}</button>'
        for key, label in filters
    )
    return (
        '<section class="toolbar" aria-label="Rychlé filtry reportu">'
        '<div class="toolbar-main">'
        '<div class="search-box">'
        '<label for="report-search">Hledat</label>'
        '<input id="report-search" type="search" placeholder="název, zdroj, typ, příloha">'
        "</div>"
        f'<div class="filter-buttons">{buttons}</div>'
        '<div class="filter-count" id="filter-count"></div>'
        "</div>"
        '<div class="hit-filters">'
        f'{_date_filter_group("Vyvěšeno", "published", recent_dates)}'
        f'{_date_filter_group("Do", "valid-until", set())}'
        f'{_hit_filter_group("Kategorie", "category", CATEGORY_LABELS)}'
        f'{_hit_filter_group("Transakce", "transaction", TRANSACTION_LABELS)}'
        f'{_hit_filter_group("Nemovitost", "real-estate", REAL_ESTATE_LABELS)}'
        '<button type="button" class="clear-button" id="clear-hit-filters">Vyčistit typy</button>'
        '<button type="button" class="clear-button" id="clear-date-filters">Vyčistit data</button>'
        "</div>"
        "</section>"
    )


def _problem_sources_section(rows: list[sqlite3.Row]) -> str:
    if not rows:
        return (
            "<section>"
            "<h2>Problémové zdroje a výjimky</h2>"
            '<p class="muted">Poslední běh nemá zdroj ve stavu failed, suspect, missing ani skipped.</p>'
            "</section>"
        )

    body = []
    for row in rows:
        note = row["error"] or row["disabled_reason"] or row["notes"] or ""
        body.append(
            '<tr class="filter-row"'
            f' data-source="{_attr(row["source_id"])}"'
            f' data-state="{_attr(row["runtime_state"])}"'
            ' data-priority="" data-sent="" data-documents="0" data-transactions="" data-real-estate=""'
            ' data-categories="" data-published-date="" data-valid-until-date="" data-recent="" data-expired="0">'
            f"<td>{_e(row['source_id'])}</td>"
            f"<td>{_e(row['name'])}</td>"
            f"<td>{_status_badge(row['runtime_state'])}</td>"
            f"<td>{_enabled_badge(row['enabled'])}</td>"
            f"<td>{_e(row['config_status'])}</td>"
            f"<td>{_e(row['notice_count'])}</td>"
            f"<td>{_e(note)}</td>"
            "</tr>"
        )
    return (
        "<section>"
        "<h2>Problémové zdroje a výjimky</h2>"
        '<div class="table-wrap">'
        "<table>"
        "<thead><tr><th>ID</th><th>Zdroj</th><th>Stav</th><th>Aktivní</th><th>Konfigurace</th><th>Záznamů</th><th>Chyba / poznámka</th></tr></thead>"
        f"<tbody>{''.join(body)}</tbody>"
        "</table>"
        "</div>"
        "</section>"
    )


def _source_health_section(rows: list[sqlite3.Row]) -> str:
    body = []
    for row in rows:
        state = row["runtime_state"]
        note = row["error"] or row["disabled_reason"] or row["notes"] or ""
        body.append(
            '<tr class="filter-row"'
            f' data-source="{_attr(row["source_id"])}"'
            f' data-state="{_attr(state)}"'
            ' data-priority="" data-sent="" data-documents="0" data-transactions="" data-real-estate=""'
            ' data-categories="" data-published-date="" data-valid-until-date="" data-recent="" data-expired="0">'
            f"<td>{_e(row['source_id'])}</td>"
            f"<td>{_e(row['name'])}</td>"
            f"<td>{_status_badge(state)}</td>"
            f"<td>{_enabled_badge(row['enabled'])}</td>"
            f"<td>{_e(row['notice_count'])}</td>"
            f"<td>{_e(row['config_status'])}</td>"
            f"<td>{_e(row['attachment_mode'])}</td>"
            f"<td>{_e(note)}</td>"
            "</tr>"
        )
    return (
        "<section>"
        "<h2>Stav zdrojů</h2>"
        '<div class="table-wrap">'
        "<table>"
        "<thead><tr><th>ID</th><th>Zdroj</th><th>Stav</th><th>Aktivní</th><th>Záznamů</th><th>Konfigurace</th><th>Přílohy</th><th>Chyba / poznámka</th></tr></thead>"
        f"<tbody>{''.join(body)}</tbody>"
        "</table>"
        "</div>"
        "</section>"
    )


def _interesting_section(
    rows: list[sqlite3.Row],
    user_timezone: ZoneInfo,
    recent_dates: set[str],
    archive_cutoff_date: Any,
) -> str:
    if not rows:
        return (
            "<section>"
            "<h2>Nejzajímavější dnes a včera</h2>"
            '<p class="muted">V posledním běhu není prioritní záznam vyvěšený dnes nebo včera.</p>'
            "</section>"
        )

    body = [_alert_row(row, user_timezone, recent_dates, archive_cutoff_date) for row in rows[:50]]
    return (
        "<section>"
        "<h2>Nejzajímavější dnes a včera</h2>"
        '<p class="muted">Prioritní záznamy podle data vyvěšení, ne podle historických archivních odpovědí.</p>'
        '<div class="table-wrap">'
        "<table>"
        f"{_priority_table_header()}"
        f"<tbody>{''.join(body)}</tbody>"
        "</table>"
        "</div>"
        "</section>"
    )


def _alerts_section(
    rows: list[sqlite3.Row],
    user_timezone: ZoneInfo,
    recent_dates: set[str],
    archive_cutoff_date: Any,
) -> str:
    if not rows:
        return "<section><h2>Priority posledního běhu</h2><p>Poslední běh nemá prioritní záznamy.</p></section>"

    body = [_alert_row(row, user_timezone, recent_dates, archive_cutoff_date) for row in rows]
    return (
        "<section>"
        "<h2>Priority posledního běhu</h2>"
        '<p class="muted">Zobrazuje až 500 prioritních záznamů z posledního běhu, urgentní jsou nahoře.</p>'
        '<div class="table-wrap">'
        "<table>"
        f"{_priority_table_header()}"
        f"<tbody>{''.join(body)}</tbody>"
        "</table>"
        "</div>"
        "</section>"
    )


def _priority_table_header() -> str:
    return (
        "<thead><tr>"
        "<th>Úroveň</th><th>Zdroj</th><th>Kategorie</th><th>Záznam</th>"
        '<th><button type="button" class="sort-button" data-sort="publishedTs">Vyvěšeno</button></th>'
        '<th><button type="button" class="sort-button" data-sort="validUntilTs">Do</button></th>'
        "<th>Transakce</th><th>Nemovitost</th><th>Přílohy</th><th>Alert</th>"
        "</tr></thead>"
    )


def _alert_row(row: sqlite3.Row, user_timezone: ZoneInfo, recent_dates: set[str], archive_cutoff_date: Any) -> str:
    document_count = _document_count(row["document_urls"])
    transaction_keys = _transaction_keys(row)
    real_estate_keys = _hit_keys(row["real_estate_hits"])
    category_keys = _category_keys(row)
    published_attrs = _date_attrs(row["published_at"], user_timezone, "published")
    valid_until_attrs = _date_attrs(row["valid_until"], user_timezone, "valid-until")
    published_date = _local_date_key(row["published_at"], user_timezone)
    is_recent = "1" if published_date in recent_dates else "0"
    is_expired = _is_expired(row["valid_until"], user_timezone, archive_cutoff_date)
    row_class = "filter-row is-archive" if is_expired else "filter-row"
    return (
        f'<tr class="{row_class}"'
        f' data-source="{_attr(row["source_id"])}"'
        f' data-priority="{_attr(row["priority_level"])}"'
        f' data-sent="{_attr(row["sent"])}"'
        f' data-documents="{document_count}"'
        f' data-transactions="{_attr(_hit_attr(transaction_keys))}"'
        f' data-real-estate="{_attr(_hit_attr(real_estate_keys))}"'
        f' data-categories="{_attr(_hit_attr(category_keys))}"'
        f' data-recent="{is_recent}"'
        f' data-expired="{1 if is_expired else 0}"'
        f" {published_attrs} {valid_until_attrs}"
        ' data-state="">'
        f"<td>{_status_badge(row['priority_level'])}</td>"
        f"<td>{_e(row['source_id'])}</td>"
        f"<td>{_category_cell(category_keys)}</td>"
        f'<td><a href="{_attr(row["notice_url"])}">{_e(row["title"])}</a></td>'
        f"<td>{_time_html(row['published_at'], user_timezone, omit_midnight=True)}</td>"
        f"<td>{_time_html(row['valid_until'], user_timezone, omit_midnight=True)}{_archive_badge(is_expired)}</td>"
        f"<td>{_hits_cell(transaction_keys, TRANSACTION_LABELS, 'transaction')}</td>"
        f"<td>{_hits_cell(real_estate_keys, REAL_ESTATE_LABELS, 'real-estate')}</td>"
        f"<td>{_documents_cell(row['document_urls'])}</td>"
        f"<td>{'ano' if row['sent'] else 'ne'}</td>"
        "</tr>"
    )


def _p4_section(
    rows: list[sqlite3.Row],
    user_timezone: ZoneInfo,
    recent_dates: set[str],
    archive_cutoff_date: Any,
) -> str:
    if not rows:
        return "<section><h2>Praha 4 - aktuální deska</h2><p>V posledním běhu nejsou načtené záznamy P4.</p></section>"

    body = []
    for row in rows:
        priority = row["priority_level"] or "běžné"
        document_count = _document_count(row["document_urls_json"])
        transaction_keys = _transaction_keys(row)
        real_estate_keys = _hit_keys(row["real_estate_hits"])
        category_keys = _category_keys(row)
        published_attrs = _date_attrs(row["published_at"], user_timezone, "published")
        valid_until_attrs = _date_attrs(row["valid_until"], user_timezone, "valid-until")
        published_date = _local_date_key(row["published_at"], user_timezone)
        is_recent = "1" if published_date in recent_dates else "0"
        is_expired = _is_expired(row["valid_until"], user_timezone, archive_cutoff_date)
        row_class = "filter-row is-archive" if is_expired else "filter-row"
        body.append(
            f'<tr class="{row_class}"'
            ' data-source="p4"'
            f' data-priority="{_attr(row["priority_level"])}"'
            f' data-documents="{document_count}"'
            f' data-transactions="{_attr(_hit_attr(transaction_keys))}"'
            f' data-real-estate="{_attr(_hit_attr(real_estate_keys))}"'
            f' data-categories="{_attr(_hit_attr(category_keys))}"'
            f' data-recent="{is_recent}"'
            f' data-expired="{1 if is_expired else 0}"'
            f" {published_attrs} {valid_until_attrs}"
            ' data-sent="" data-state="">'
            f"<td>{_status_badge(priority)}</td>"
            f"<td>{_category_cell(category_keys)}</td>"
            f'<td><a href="{_attr(row["notice_url"])}">{_e(row["title"])}</a></td>'
            f"<td>{_time_html(row['published_at'], user_timezone, omit_midnight=True)}</td>"
            f"<td>{_time_html(row['valid_until'], user_timezone, omit_midnight=True)}{_archive_badge(is_expired)}</td>"
            f"<td>{_e(row['agenda'] or '')}</td>"
            f"<td>{_documents_cell(row['document_urls_json'])}</td>"
            f"<td>{_hits_cell(transaction_keys, TRANSACTION_LABELS, 'transaction')}</td>"
            f"<td>{_hits_cell(real_estate_keys, REAL_ESTATE_LABELS, 'real-estate')}</td>"
            "</tr>"
        )
    return (
        "<section>"
        "<h2>Praha 4 - aktuální deska</h2>"
        '<p class="muted">P4 je v konfiguraci vedená pro kompletní archiv příloh; tato tabulka ukazuje aktuální záznamy z posledního běhu.</p>'
        '<div class="table-wrap">'
        "<table>"
        "<thead><tr><th>Priorita</th><th>Kategorie</th><th>Záznam</th>"
        '<th><button type="button" class="sort-button" data-sort="publishedTs">Vyvěšeno</button></th>'
        '<th><button type="button" class="sort-button" data-sort="validUntilTs">Do</button></th>'
        "<th>Agenda</th><th>Přílohy</th><th>Transakce</th><th>Nemovitost</th></tr></thead>"
        f"<tbody>{''.join(body)}</tbody>"
        "</table>"
        "</div>"
        "</section>"
    )


def _recent_runs_section(rows: list[sqlite3.Row], user_timezone: ZoneInfo) -> str:
    body = [
        "<tr>"
        f"<td>{_e(row['run_id'])}</td>"
        f"<td>{_time_html(row['generated_at'], user_timezone)}</td>"
        f"<td>{_e(row['notices_collected'])}</td>"
        f"<td>{_e(row['changes_detected'])}</td>"
        "</tr>"
        for row in rows
    ]
    return (
        "<section>"
        "<h2>Poslední běhy</h2>"
        '<div class="table-wrap">'
        "<table>"
        "<thead><tr><th>Run ID</th><th>Čas</th><th>Záznamů</th><th>Změn</th></tr></thead>"
        f"<tbody>{''.join(body)}</tbody>"
        "</table>"
        "</div>"
        "</section>"
    )


def _report_counts(
    connection: sqlite3.Connection,
    latest_run_id: str,
    problem_source_count: int,
    archive_cutoff_date: Any,
) -> dict[str, int]:
    notices_total = _scalar(connection, "select count(*) from notices")
    legacy_notices_total = _scalar(connection, "select count(*) from legacy_notices")
    sent_alerts = _scalar(connection, "select count(*) from sent_alerts")
    current_notices = _scalar(connection, "select count(*) from notices where last_run_id = ?", (latest_run_id,))
    latest_alerts = _scalar(connection, "select count(*) from alerts where run_id = ?", (latest_run_id,))
    archive_latest_alerts = _scalar(
        connection,
        """
        select count(*)
        from alerts
        where run_id = ?
          and valid_until is not null
          and substr(valid_until, 1, 10) < ?
        """,
        (latest_run_id, archive_cutoff_date.isoformat()),
    )
    latest_urgent_alerts = _scalar(
        connection,
        "select count(*) from alerts where run_id = ? and priority_level = 'urgent'",
        (latest_run_id,),
    )
    p4_current_notices = _scalar(
        connection,
        "select count(*) from notices where last_run_id = ? and source_id = 'p4'",
        (latest_run_id,),
    )
    p4_latest_alerts = _scalar(
        connection,
        "select count(*) from alerts where run_id = ? and source_id = 'p4'",
        (latest_run_id,),
    )
    notices_with_documents = _scalar(
        connection,
        "select count(*) from notices where document_urls_json not in ('[]', '') and document_urls_json is not null",
    )
    return {
        "notices_total": notices_total,
        "legacy_notices_total": legacy_notices_total,
        "sent_alerts": sent_alerts,
        "current_notices": current_notices,
        "latest_alerts": latest_alerts,
        "active_latest_alerts": latest_alerts - archive_latest_alerts,
        "archive_latest_alerts": archive_latest_alerts,
        "latest_urgent_alerts": latest_urgent_alerts,
        "p4_current_notices": p4_current_notices,
        "p4_latest_alerts": p4_latest_alerts,
        "problem_sources": problem_source_count,
        "notices_with_documents": notices_with_documents,
    }


def _problem_sources(rows: list[sqlite3.Row]) -> list[sqlite3.Row]:
    priority = {"failed": 0, "suspect": 1, "missing": 2, "skipped": 3}
    selected = [
        row
        for row in rows
        if str(row["runtime_state"]).casefold() != "success"
        or not bool(row["enabled"])
        or str(row["config_status"]).casefold() != "active"
    ]
    return sorted(
        selected,
        key=lambda row: (
            priority.get(str(row["runtime_state"]).casefold(), 9),
            0 if row["enabled"] else 1,
            str(row["source_id"]),
        ),
    )


def _summary_card(label: str, value: Any, title: Any = None, html_value: bool = False) -> str:
    title_attr = f' title="{_attr(title)}"' if title else ""
    rendered_value = str(value) if html_value else _e(value)
    return f'<div class="card"{title_attr}><b>{_e(label)}</b><span>{rendered_value}</span></div>'


def _date_filter_group(title: str, field: str, recent_dates: set[str]) -> str:
    recent_buttons = ""
    if recent_dates:
        sorted_dates = sorted(recent_dates)
        recent_buttons = (
            '<button type="button" class="date-chip"'
            f' data-date-range="{_attr(field)}"'
            f' data-from="{_attr(sorted_dates[0])}" data-to="{_attr(sorted_dates[-1])}">'
            "Dnes/včera"
            "</button>"
        )
    return (
        '<fieldset class="hit-filter date-filter">'
        f"<legend>{_e(title)}</legend>"
        '<div class="date-inputs">'
        f'<label>Od <input type="date" data-date-filter="{_attr(field)}" data-bound="from"></label>'
        f'<label>Do <input type="date" data-date-filter="{_attr(field)}" data-bound="to"></label>'
        f"{recent_buttons}"
        "</div>"
        "</fieldset>"
    )


def _hit_filter_group(title: str, kind: str, labels: dict[str, str]) -> str:
    options = []
    for key, label in labels.items():
        options.append(
            '<label class="checkbox-chip">'
            f'<input type="checkbox" data-hit-filter="{_attr(kind)}" value="{_attr(key)}">'
            f"<span>{_e(label)}</span>"
            "</label>"
        )
    return (
        '<fieldset class="hit-filter">'
        f"<legend>{_e(title)}</legend>"
        f'<div class="hit-options">{"".join(options)}</div>'
        "</fieldset>"
    )


def _hits_cell(keys: list[str], labels: dict[str, str], kind: str) -> str:
    if not keys:
        return '<span class="muted">-</span>'
    chips = [
        f'<span class="chip {kind}" title="{_attr(key)}">{_e(labels.get(key, key))}</span>'
        for key in keys
    ]
    return '<div class="chips">' + "".join(chips) + "</div>"


def _category_cell(keys: list[str]) -> str:
    return _hits_cell(keys, CATEGORY_LABELS, "category")


def _category_keys(row: sqlite3.Row) -> list[str]:
    record = {
        "title": row["title"],
        "agenda": row["agenda"] if "agenda" in row.keys() else "",
        "notice_url": row["notice_url"],
        "document_urls": row["document_urls"] if "document_urls" in row.keys() else row["document_urls_json"],
    }
    return ["information"] if is_info_106_record(record) else []


def _transaction_keys(row: sqlite3.Row) -> list[str]:
    keys = _hit_keys(row["transaction_hits"])
    record = {
        "title": row["title"],
        "agenda": row["agenda"] if "agenda" in row.keys() else "",
        "notice_url": row["notice_url"],
        "document_urls": row["document_urls"] if "document_urls" in row.keys() else row["document_urls_json"],
    }
    if is_temporary_use_record(record):
        keys = [key for key in keys if key != "lease"]
        if "temporary_use" not in keys:
            keys.insert(0, "temporary_use")
    return keys


def _hit_attr(keys: list[str]) -> str:
    return " ".join(keys)


def _hit_keys(value: Any) -> list[str]:
    text = str(value or "").strip()
    if not text:
        return []
    keys: list[str] = []
    for part in text.replace(",", "|").replace(";", "|").split("|"):
        key = part.strip()
        if key and key not in keys:
            keys.append(key)
    return keys


def _documents_cell(value: Any) -> str:
    urls = _document_urls(value)
    if not urls:
        return '<span class="muted">bez příloh</span>'
    links = [
        f'<a href="{_attr(url)}">Příloha {index}</a>'
        for index, url in enumerate(urls[:5], start=1)
    ]
    if len(urls) > 5:
        links.append(f'<span class="muted">+{len(urls) - 5}</span>')
    return '<div class="links">' + "".join(links) + "</div>"


def _archive_badge(is_expired: bool) -> str:
    if not is_expired:
        return ""
    return '<span class="chip archive" title="Záznam je po datu Do">Archiv</span>'


def _document_count(value: Any) -> int:
    return len(_document_urls(value))


def _document_urls(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if str(item).strip()]

    text = str(value).strip()
    if not text or text in {"[]", "()"}:
        return []

    for parser in (json.loads, ast.literal_eval):
        try:
            parsed = parser(text)
        except (SyntaxError, ValueError, TypeError, json.JSONDecodeError):
            continue
        if isinstance(parsed, (list, tuple)):
            return [str(item) for item in parsed if str(item).strip()]
        if isinstance(parsed, str) and parsed.strip():
            return [parsed.strip()]

    for separator in ("\n", "|", ";"):
        if separator in text:
            return [part.strip() for part in text.split(separator) if part.strip()]
    return [text] if text.startswith(("http://", "https://")) else []


def _date_attrs(value: Any, user_timezone: ZoneInfo, prefix: str) -> str:
    parsed = _parse_datetime(value)
    if parsed is None:
        return f'data-{prefix}-date="" data-{_dataset_key(prefix)}-ts=""'
    local = parsed.astimezone(user_timezone)
    timestamp = int(local.timestamp())
    return (
        f'data-{prefix}-date="{_attr(local.date().isoformat())}" '
        f'data-{_dataset_key(prefix)}-ts="{timestamp}"'
    )


def _dataset_key(value: str) -> str:
    parts = value.split("-")
    return parts[0] + "".join(part.capitalize() for part in parts[1:])


def _time_html(value: Any, user_timezone: ZoneInfo, omit_midnight: bool = False) -> str:
    parsed = _parse_datetime(value)
    if parsed is None:
        return _e(value)
    local = parsed.astimezone(user_timezone)
    date_only = omit_midnight and local.hour == 0 and local.minute == 0 and local.second == 0
    fallback = _format_datetime(parsed, user_timezone, omit_midnight=omit_midnight)
    format_attr = "date" if date_only else "datetime"
    return (
        f'<time datetime="{_attr(parsed.isoformat())}"'
        f' data-iso="{_attr(parsed.isoformat())}"'
        f' data-format="{format_attr}"'
        f' data-timezone="{_attr(user_timezone.key)}">'
        f"{_e(fallback)}</time>"
    )


def _safe_timezone(timezone: str) -> ZoneInfo:
    try:
        return ZoneInfo(timezone)
    except ZoneInfoNotFoundError:
        return ZoneInfo("Europe/Prague")


def _parse_run_id(value: Any) -> datetime | None:
    text = str(value or "")
    try:
        return datetime.strptime(text, "%Y%m%dT%H%M%SZ").replace(tzinfo=utc_timezone.utc)
    except ValueError:
        return None


def _recent_local_dates(latest_run: sqlite3.Row | None, user_timezone: ZoneInfo) -> set[str]:
    parsed = _parse_run_id(latest_run["run_id"]) if latest_run else None
    if parsed is None and latest_run:
        parsed = _parse_datetime(latest_run["generated_at"])
    base = (parsed or datetime.now(utc_timezone.utc)).astimezone(user_timezone).date()
    return {base.isoformat(), (base - timedelta(days=1)).isoformat()}


def _archive_cutoff_date(latest_run: sqlite3.Row | None, user_timezone: ZoneInfo) -> Any:
    parsed = _parse_datetime(latest_run["generated_at"]) if latest_run else None
    if parsed is None and latest_run:
        parsed = _parse_run_id(latest_run["run_id"])
    return (parsed or datetime.now(utc_timezone.utc)).astimezone(user_timezone).date()


def _is_expired(value: Any, user_timezone: ZoneInfo, archive_cutoff_date: Any) -> bool:
    parsed = _parse_datetime(value)
    if parsed is None:
        return False
    return parsed.astimezone(user_timezone).date() < archive_cutoff_date


def _local_date_key(value: Any, user_timezone: ZoneInfo) -> str:
    parsed = _parse_datetime(value)
    if parsed is None:
        return ""
    return parsed.astimezone(user_timezone).date().isoformat()


def _format_datetime(value: Any, user_timezone: ZoneInfo, omit_midnight: bool = False) -> str:
    parsed = _parse_datetime(value)
    if parsed is None:
        return "" if value is None else str(value)
    local = parsed.astimezone(user_timezone)
    if omit_midnight and local.hour == 0 and local.minute == 0 and local.second == 0:
        return f"{local.day}. {local.month}. {local.year}"
    return f"{local.day}. {local.month}. {local.year} {local:%H:%M}"


def _parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value or "").strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=utc_timezone.utc)
    return parsed


def _styles() -> str:
    return """
<style>
:root { color-scheme: light; font-family: "Segoe UI", Arial, sans-serif; }
body { margin: 0; color: #1d252c; background: #f6f7f9; }
main { max-width: 1320px; margin: 0 auto; padding: 28px 20px 48px; }
h1 { font-size: 30px; margin: 0 0 24px; }
h2 { font-size: 20px; margin: 0 0 14px; }
section { margin: 0 0 24px; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; }
.card { background: #fff; border: 1px solid #dde3ea; border-radius: 8px; padding: 12px; }
.card b { display: block; color: #4c5a67; font-size: 13px; margin-bottom: 7px; }
.card span { font-size: 18px; font-weight: 650; }
.toolbar {
  position: sticky; top: 0; z-index: 2;
  background: rgba(246, 247, 249, 0.96); border-bottom: 1px solid #dde3ea; padding: 10px 0 12px;
}
.toolbar-main { display: grid; grid-template-columns: minmax(220px, 1fr) auto auto; gap: 12px; align-items: end; }
.search-box label { display: block; color: #4c5a67; font-size: 13px; font-weight: 650; margin-bottom: 5px; }
.search-box input {
  width: 100%; box-sizing: border-box; border: 1px solid #b7c2cc; border-radius: 6px;
  background: #fff; color: #1d252c; font-size: 14px; padding: 8px 10px;
}
.filter-buttons { display: flex; flex-wrap: wrap; gap: 6px; }
.filter-button, .clear-button {
  border: 1px solid #b7c2cc; border-radius: 6px; background: #fff; color: #24313c;
  cursor: pointer; font-size: 13px; font-weight: 650; padding: 8px 10px;
}
.filter-button.active { background: #0b5cab; border-color: #0b5cab; color: #fff; }
.filter-count { min-width: 90px; color: #65717c; font-size: 13px; text-align: right; }
.hit-filters { display: flex; flex-wrap: wrap; gap: 10px; align-items: end; margin-top: 10px; }
.hit-filter { border: 1px solid #dde3ea; border-radius: 8px; background: #fff; margin: 0; padding: 8px 10px 9px; }
.hit-filter legend { color: #4c5a67; font-size: 13px; font-weight: 650; padding: 0 4px; }
.hit-options { display: flex; flex-wrap: wrap; gap: 6px; }
.date-inputs { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.date-inputs label { color: #4c5a67; display: inline-flex; align-items: center; gap: 4px; font-size: 13px; font-weight: 650; }
.date-inputs input { border: 1px solid #b7c2cc; border-radius: 6px; color: #1d252c; padding: 4px 6px; }
.date-chip {
  border: 1px solid #d3dae1; border-radius: 999px; background: #fff; color: #33414d;
  cursor: pointer; font-size: 13px; padding: 5px 9px;
}
.checkbox-chip {
  display: inline-flex; align-items: center; gap: 4px; border: 1px solid #d3dae1;
  border-radius: 999px; color: #33414d; cursor: pointer; font-size: 13px; padding: 4px 8px 4px 6px;
}
.checkbox-chip input { margin: 0; accent-color: #0b5cab; }
.checkbox-chip:has(input:checked) { background: #e4f0fb; border-color: #8bb8e3; color: #0b4f91; }
.table-wrap { overflow-x: auto; background: #fff; border: 1px solid #dde3ea; border-radius: 8px; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th, td { padding: 9px 10px; text-align: left; border-bottom: 1px solid #e7ebf0; vertical-align: top; }
th { background: #eef2f6; font-weight: 650; color: #33414d; }
.sort-button {
  appearance: none; border: 0; background: transparent; color: inherit; cursor: pointer;
  font: inherit; padding: 0; text-align: left;
}
.sort-button::after { content: " ↕"; color: #65717c; font-weight: 400; }
.sort-button[aria-sort="ascending"]::after { content: " ↑"; color: #0b5cab; }
.sort-button[aria-sort="descending"]::after { content: " ↓"; color: #0b5cab; }
tr:last-child td { border-bottom: 0; }
tr[hidden] { display: none; }
tr.is-archive { color: #5d6872; }
tr.is-archive td { background: #faf7f2; }
tr.is-archive a { color: #576d84; }
a { color: #0b5cab; }
.links { display: flex; flex-wrap: wrap; gap: 6px; min-width: 110px; }
.links a { white-space: nowrap; }
.chips { display: flex; flex-wrap: wrap; gap: 5px; min-width: 120px; }
.chip {
  display: inline-block; border-radius: 999px; font-size: 12px; font-weight: 650;
  padding: 3px 8px; white-space: nowrap;
}
.chip.transaction { background: #e5f1fb; color: #0b4f91; }
.chip.real-estate { background: #e7f4e8; color: #205c2d; }
.chip.category { background: #f0e8ff; color: #49358a; }
.chip.archive { background: #f1e3d1; color: #68451f; margin-left: 6px; }
.badge { display: inline-block; min-width: 72px; padding: 3px 8px; border-radius: 999px; font-size: 12px; font-weight: 650; text-align: center; }
.success, .enabled, .běžné { background: #dff3e6; color: #145c2e; }
.failed, .urgent { background: #ffe2df; color: #8a1f17; }
.skipped, .priority, .disabled { background: #fff0c7; color: #735100; }
.suspect, .missing { background: #e8e2ff; color: #49358a; }
.muted { color: #65717c; }
@media (max-width: 780px) {
  main { padding: 18px 12px 36px; }
  .toolbar { position: static; }
  .toolbar-main { grid-template-columns: 1fr; }
  .filter-count { text-align: left; }
  th { position: static; }
}
</style>
"""


def _scripts() -> str:
    return """
<script>
(() => {
  const search = document.querySelector("#report-search");
  const buttons = Array.from(document.querySelectorAll("[data-filter]"));
  const hitFilters = Array.from(document.querySelectorAll("[data-hit-filter]"));
  const dateFilters = Array.from(document.querySelectorAll("[data-date-filter]"));
  const dateRangeButtons = Array.from(document.querySelectorAll("[data-date-range]"));
  const clearHitFilters = document.querySelector("#clear-hit-filters");
  const clearDateFilters = document.querySelector("#clear-date-filters");
  const sortButtons = Array.from(document.querySelectorAll("[data-sort]"));
  const rows = Array.from(document.querySelectorAll(".filter-row"));
  const count = document.querySelector("#filter-count");
  let activeFilter = "active";
  let activeSort = { button: null, direction: "desc" };

  function localizeTimes() {
    const locale = navigator.languages?.[0] || navigator.language || "cs-CZ";
    for (const item of document.querySelectorAll("time[data-iso]")) {
      const date = new Date(item.dataset.iso);
      if (Number.isNaN(date.getTime())) continue;
      const options = item.dataset.format === "date"
        ? { dateStyle: "medium", timeZone: item.dataset.timezone || "Europe/Prague" }
        : { dateStyle: "medium", timeStyle: "short", timeZone: item.dataset.timezone || "Europe/Prague" };
      item.textContent = new Intl.DateTimeFormat(locale, options).format(date);
    }
  }

  function selectedHitValues(kind) {
    return hitFilters
      .filter((input) => input.dataset.hitFilter === kind && input.checked)
      .map((input) => input.value);
  }

  function dateBounds(field) {
    const from = dateFilters.find((input) => input.dataset.dateFilter === field && input.dataset.bound === "from")?.value || "";
    const to = dateFilters.find((input) => input.dataset.dateFilter === field && input.dataset.bound === "to")?.value || "";
    return { from, to };
  }

  function rowHasAny(rowValue, selectedValues) {
    if (selectedValues.length === 0) return true;
    const values = (rowValue || "").split(/\\s+/).filter(Boolean);
    return selectedValues.some((value) => values.includes(value));
  }

  function rowDateInRange(value, bounds) {
    if (!bounds.from && !bounds.to) return true;
    if (!value) return false;
    if (bounds.from && value < bounds.from) return false;
    if (bounds.to && value > bounds.to) return false;
    return true;
  }

  function rowMatchesFilter(row) {
    const data = row.dataset;
    if (activeFilter === "active") return data.expired !== "1";
    if (activeFilter === "all") return true;
    if (activeFilter === "archive") return data.expired === "1";
    if (activeFilter === "recent") return data.recent === "1" && data.expired !== "1";
    if (activeFilter === "urgent") return data.priority === "urgent";
    if (activeFilter === "p4") return data.source === "p4";
    if (activeFilter === "unsent") return data.sent === "0";
    if (activeFilter === "documents") return Number(data.documents || 0) > 0;
    if (activeFilter === "failed") return ["failed", "suspect", "missing"].includes(data.state);
    return true;
  }

  function applyFilters() {
    const query = (search?.value || "").trim().toLocaleLowerCase("cs-CZ");
    const selectedTransactions = selectedHitValues("transaction");
    const selectedRealEstate = selectedHitValues("real-estate");
    const selectedCategories = selectedHitValues("category");
    const publishedBounds = dateBounds("published");
    const validUntilBounds = dateBounds("valid-until");
    let visible = 0;
    for (const row of rows) {
      const text = row.textContent.toLocaleLowerCase("cs-CZ");
      const show = rowMatchesFilter(row)
        && rowHasAny(row.dataset.transactions, selectedTransactions)
        && rowHasAny(row.dataset.realEstate, selectedRealEstate)
        && rowHasAny(row.dataset.categories, selectedCategories)
        && rowDateInRange(row.dataset.publishedDate, publishedBounds)
        && rowDateInRange(row.dataset.validUntilDate, validUntilBounds)
        && (!query || text.includes(query));
      row.hidden = !show;
      if (show) visible += 1;
    }
    if (count) count.textContent = `${visible} řádků`;
  }

  for (const button of buttons) {
    button.addEventListener("click", () => {
      activeFilter = button.dataset.filter || "all";
      for (const item of buttons) item.classList.toggle("active", item === button);
      applyFilters();
    });
  }
  for (const input of hitFilters) input.addEventListener("change", applyFilters);
  for (const input of dateFilters) input.addEventListener("change", applyFilters);
  for (const button of dateRangeButtons) {
    button.addEventListener("click", () => {
      const field = button.dataset.dateRange;
      for (const input of dateFilters.filter((item) => item.dataset.dateFilter === field)) {
        input.value = input.dataset.bound === "from" ? button.dataset.from || "" : button.dataset.to || "";
      }
      applyFilters();
    });
  }
  clearHitFilters?.addEventListener("click", () => {
    for (const input of hitFilters) input.checked = false;
    applyFilters();
  });
  clearDateFilters?.addEventListener("click", () => {
    for (const input of dateFilters) input.value = "";
    applyFilters();
  });
  function sortTable(button, direction) {
      const table = button.closest("table");
      const tbody = table?.querySelector("tbody");
      if (!tbody) return;
      const key = button.dataset.sort;
      activeSort = { button, direction };
      const tableRows = Array.from(tbody.querySelectorAll("tr"));
      tableRows.sort((left, right) => {
        const leftValue = Number(left.dataset[key] || 0);
        const rightValue = Number(right.dataset[key] || 0);
        if (!leftValue && !rightValue) return 0;
        if (!leftValue) return 1;
        if (!rightValue) return -1;
        return direction === "asc" ? leftValue - rightValue : rightValue - leftValue;
      });
      for (const row of tableRows) tbody.appendChild(row);
      for (const item of sortButtons.filter((item) => item.closest("table") === table)) item.removeAttribute("aria-sort");
      button.setAttribute("aria-sort", direction === "asc" ? "ascending" : "descending");
  }

  function applyDefaultSort() {
    for (const table of Array.from(document.querySelectorAll("table"))) {
      const button = table.querySelector('[data-sort="publishedTs"]');
      if (button) sortTable(button, "desc");
    }
  }

  for (const button of sortButtons) {
    button.addEventListener("click", () => {
      const direction = button.getAttribute("aria-sort") === "descending" ? "asc" : "desc";
      sortTable(button, direction);
    });
  }
  search?.addEventListener("input", applyFilters);
  localizeTimes();
  applyDefaultSort();
  applyFilters();
})();
</script>
"""


def _status_badge(value: Any) -> str:
    text = str(value or "")
    css = text.casefold().replace("_", "-")
    return f'<span class="badge {html.escape(css)}">{_e(text)}</span>'


def _enabled_badge(value: Any) -> str:
    enabled = bool(value)
    text = "ano" if enabled else "ne"
    css = "enabled" if enabled else "disabled"
    return f'<span class="badge {css}">{text}</span>'


def _one(connection: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> sqlite3.Row | None:
    return connection.execute(query, params).fetchone()


def _all(connection: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    return list(connection.execute(query, params).fetchall())


def _scalar(connection: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> int:
    return int(connection.execute(query, params).fetchone()[0])


def _e(value: Any) -> str:
    if isinstance(value, (list, tuple, dict)):
        value = json.dumps(value, ensure_ascii=False)
    return html.escape("" if value is None else str(value))


def _attr(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)
