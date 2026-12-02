# Úřední desky – Prague official notice boards monitor

**🔎 Prohlížet úřední desky Prahy online: [jan-zacek.github.io/uredni-desky-praha](https://jan-zacek.github.io/uredni-desky-praha/)**
– vyhledávání v aktuálních oznámeních všech sledovaných desek na jednom místě, bez instalace.

**English summary** · [Česká dokumentace níže](#úřední-desky-1)

Open-source collector and monitor for Prague's official notice boards (*úřední desky*).
Every Czech municipal authority must publish decisions, property transactions and public
notices on its board. In Prague, that means 57 districts plus City Hall, each with its own
board and format, and notices usually disappear after 15–30 days. This project brings
them into one searchable, deduplicated history and flags the notices that matter most for
public oversight: sales, swaps and leases of municipal land and buildings.

**What it does**

- Collects from 26 boards using four adapters: the Czech national open-data standard for
  notice boards (OFN JSON-LD), RSS, and HTML scrapers for authorities without open data.
- Deduplicates notices, tracks changes and keeps a full history (SQLite read model).
- Scores notices with configurable priority rules (`config/priority_rules.yaml`) and sends
  email alerts for property-related decisions.
- Includes a reference archive of 49,419 historical notices (`data/legacy/`).
- Publishes a simple public search page on
  [GitHub Pages](https://jan-zacek.github.io/uredni-desky-praha/), rebuilt from live data
  three times a day.

**Status:** in production since June 2026 (v1.0.0), running on a small VPS via cron.
52 automated tests. Documentation is currently in Czech; English docs are planned.

**Quick start**

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
.venv/bin/python -m edesk.collect --config config/sources.yaml --dry-run
```

**Roadmap:** cover all 57 Prague districts, extract text from PDF attachments, and publish
a public search interface and open data export.

License: [MIT](LICENSE)

---

# Úřední desky

Lokální analytický projekt pro sběr, deduplikaci a monitoring pražských úředních desek.

Aktuální produkční verze: `1.0.0` (`v1.0.0`).
Cutover na Hetzner collector-only provoz dokončen 2026-06-27.

Architektura vychází z návrhu [PLAN_desky_v7.md](PLAN_desky_v7.md):

- Produkční sběr běží přes Hetzner VPS cron. VPS slouží jen jako collector:
  ukládá raw výstupy do `collector/runs`.
- Lokál drží primární runtime data, delty, ledger odeslaných notifikací,
  SQLite databázi a HTML report.
- GitHub drží kód, konfiguraci, testy, runbooky a referenční legacy import.
  GitHub Actions zůstává jen jako manuální dry-run validace.
- Lokální SQLite je odvozený read model pro analýzu a report.
- Přílohy se archivují lokálně mimo git.
- Zdroje jsou řízené přes `config/sources.yaml`.

## Veřejná stránka (GitHub Pages)

Pro běžné uživatele je na adrese
**[jan-zacek.github.io/uredni-desky-praha](https://jan-zacek.github.io/uredni-desky-praha/)**
jednoduchá stránka s vyhledáváním v aktuálně vyvěšených oznámeních: filtr podle úřadu,
přepínač „jen nakládání s majetkem“ (prodej, pronájem, směna…) a odkazy na originály
a přílohy. Data jsou ke stažení i jako CSV a JSON.

Stránku sestavuje workflow `.github/workflows/pages.yml` třikrát denně (a po změně kódu
nebo konfigurace): stáhne aktuální stav desek, spustí `edesk.public_site` a výsledek
nasadí na GitHub Pages. Do gitu nic necommituje a produkční collector na VPS neovlivňuje.
Pokud se nepodaří načíst žádný záznam, nasazení se přeskočí a zůstane poslední funkční verze.

### Jak GitHub Pages zapnout (jednorázově)

1. V repozitáři na GitHubu otevři **Settings → Pages**.
2. V části **Build and deployment** nastav **Source** na **GitHub Actions** (nic dalšího
   se nevyplňuje, branch ani složka se nevybírá).
3. Otevři **Actions → Publish public site (GitHub Pages) → Run workflow** a spusť ho
   na větvi `main`. Další běhy už pojedou samy podle rozvrhu.
4. Po dokončení (cca 3 minuty) je stránka na `https://<uživatel>.github.io/uredni-desky-praha/`;
   adresu ukazuje i **Settings → Pages**.

Pozor: ze serverů GitHubu (mimo ČR) některé úřady neodpovídají. Při testech trvale
selhávaly Praha 5, Praha 12 a Praha 15 (timeout / nepřeložená adresa) – pravděpodobně
blokují zahraniční nebo cloudové IP adresy. Hl. m. Praha vypadávala jen občas; na to
pomáhá opakování požadavku (sběr zkouší každý zdroj až 3×). Nedostupné úřady stránka
uvede jako „zatím nenačteno“. Úplná data by šlo dodávat z produkčního VPS collectoru v ČR.

Lokální náhled:

```powershell
.\.venv\Scripts\python -m edesk.collect --config config/sources.yaml --output build/notices.jsonl --run-log build/run.json
.\.venv\Scripts\python -m edesk.public_site --input build/notices.jsonl --run-log build/run.json --output-dir public
.\.venv\Scripts\python -m http.server --directory public 8000
```

## Rychlý start

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python -m edesk.collect --config config/sources.yaml --dry-run
```

## První sběr Prahy 4

Metadata z OFN JSON-LD feedu:

```powershell
.\.venv\Scripts\python -m edesk.collect --config config/sources.yaml --source-id p4 --output outputs/p4-notices.jsonl
```

Metadata včetně příloh z detailu prvních tří záznamů:

```powershell
.\.venv\Scripts\python -m edesk.collect --config config/sources.yaml --source-id p4 --limit 3 --enrich-details --output outputs/p4-enriched.jsonl
```

State/delta běh:

```powershell
.\.venv\Scripts\python -m edesk.collect --config config/sources.yaml --source-id p4 --limit 3 --enrich-details --state-dir outputs/state --delta-dir outputs/deltas --write-state
```

Identifikace prioritních záznamů:

```powershell
.\.venv\Scripts\python -m edesk.priority --input outputs/p4-notices.jsonl --output outputs/p4-priority.csv
```

Dry-run e-mailové notifikace:

```powershell
.\.venv\Scripts\python -m edesk.notify --priority-csv outputs/p4-priority.csv --ledger outputs/sent_alerts.csv --dry-run
```

Lokální testovací wrapper:

```powershell
.\scripts\test-notify.ps1
```

## Lokální databáze a report

Po migraci na VPS stáhne lokální sync nové raw výstupy collectoru, lokálně je
zařadí do `data/runs`, dopočítá state/delty/priority a obnoví analytickou
databázi a HTML report:

```powershell
.\scripts\sync.ps1
```

Denní lokální přenos je nastavený jako Codex cron automatizace
`Úřední desky lokální sync` v 19:45 Europe/Prague. Server data neposílá
aktivně; lokál si je stahuje z `collector/runs`. Starší Windows Task Scheduler
úloha `UredniDeskySync` zůstává vypnutá jako ruční záloha, aby neběžely dva
importy současně proti stejné SQLite databázi.

Výstupy:

- `edesk.sqlite` - lokální SQLite read model,
- `site/index.html` - lokální HTML report.

Soubory `data/runs`, `data/deltas`, `data/state`, `edesk.sqlite`, `site`,
`logs` a `attachments` jsou runtime výstupy a nejsou commitované do gitu.

## Hetzner VPS provoz

Repo obsahuje připravené provozní soubory v `deploy/hetzner/`:

- `install.sh` - instalátor čerstvého VPS po vzoru RentgenP4,
- `edesk-job.sh` - produkční collector job pro VPS cron,
- `edesk.cron` - návrh `/etc/cron.d/edesk`,
- `edesk.env.example` - vzor `/etc/edesk/edesk.env`,
- `SSH_UCET_A_KLIC_NAVOD.md` - postup pro SSH účet a deploy key.

Migrační postup je popsaný v [HETZNER_MIGRACE_NAVOD.md](HETZNER_MIGRACE_NAVOD.md).
VPS neposílá e-maily a negeneruje SQLite. Notifikační ledger zůstává lokální.

## Legacy seed z Power Automate

Poslední deduplikovaný Excel z původního Power Automate řešení lze převést do
referenční vrstvy a doplnit do deduplikační evidence:

```powershell
.\.venv\Scripts\python -m edesk.seed `
  --excel "C:\\path\\to\\2026-0614 eDeska archiv.xlsx"
```

Výstup `data/legacy/powerautomate-baseline.jsonl` se při `scripts/sync.ps1`
načítá do SQLite jako historická reference. Seed import neposílá e-maily.

Ostrý lokální test odeslání vyžaduje proměnné `POSTMARK_API_TOKEN`, `ALERT_EMAIL_FROM`
a `ALERT_EMAIL_TO`. Tyto hodnoty nepatří do gitu; lokální `.env` soubory jsou ignorované.
Wrapper `scripts/test-notify.ps1` načte lokální `.env`, pokud existuje.

Poznámka k Postmarku: dokud je účet v režimu pending approval, může odmítat odeslání
na adresáty mimo doménu odesílatele. V takovém případě použij pro test adresáta na
stejné doméně, nebo počkej na schválení účtu.

Alternativně lze posílat přes SMTP:

```powershell
EMAIL_PROVIDER=smtp
ALERT_EMAIL_FROM=alerts@example.com
ALERT_EMAIL_TO=you@example.com
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_SECURITY=starttls
```

Podporované hodnoty `SMTP_SECURITY` jsou `starttls`, `ssl` a `none`. Pokud SMTP server
vyžaduje přihlášení, nastav `SMTP_USERNAME` a `SMTP_PASSWORD` společně.

## Stav

Verze `1.0.0` je production-ready: VPS cron běží jako collector, původní
cron-jobs.com/cron-job.org dispatchery jsou vypnuté, lokální denní sync je
nastavený přes Codex cron automatizaci a GitHub drží jen
kód/config/testy/runbooky.

První produkční verze obsahuje konfiguraci zdrojů, VPS collector, lokální
deduplikační state, delta soubory, prioritizaci, e-mailové notifikace, lokální
SQLite import a základní HTML report. Další hlavní práce je archiv příloh, OCR
a doplnění RSS/HTML adaptérů.
U příloh platí výchozí režim `priority`; zdroj Praha 4 má výjimku `all`, tedy
kompletní archivaci dostupných příloh.
