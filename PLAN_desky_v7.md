# Úřední desky v7: sběr přes GitHub, lokální SQLite a archiv příloh

> Syntéza v7 slučuje technickou robustnost v6 s redakčními a architektonickými připomínkami z review v5.
> Hlavní změny: oddělení rozhodovací vrstvy od technické přílohy, rozdělení `config_status` a `runtime_state`,
> opatrnější práce s prioritními přílohami v GitHubu a jasnější role lokální databáze.

## 1. Rozhodovací vrstva

### Účel dokumentu

Tento dokument navrhuje cílovou architekturu pro monitoring úředních desek v Praze. Cílem je nahradit stávající sadu 22+ Power Automate flow konfiguračně řízeným systémem, který bude sbírat aktuální záznamy, deduplikovat je, vyhodnocovat prioritní témata a upozorňovat na relevantní nálezy.

### Publikum

Dokument je určen pro zadavatele, implementátora a budoucí provozní správu. Hlavní část popisuje rozhodnutí a provozní důsledky. Technická příloha popisuje navržené datové struktury, skripty a testovací scénáře.

### Rozsah první etapy

- sběr aktuálních záznamů z 22+ úředních desek,
- konfigurovatelné zapínání a vypínání jednotlivých zdrojů,
- deduplikace záznamů a evidence již odeslaných alertů,
- alerty na majetkové a nemovitostní záznamy,
- lokální SQLite databáze pro práci s daty,
- lokální HTML report,
- lokální archiv příloh pro prioritní a vybrané záznamy,
- základní extrakce textu a OCR prioritních příloh.

### Mimo rozsah první etapy

- veřejné publikování dat,
- GitHub Pages,
- kompletní historický backfill všech příloh,
- plnohodnotný fulltextový vyhledávač nad všemi přílohami,
- robustní právní anonymizace obsahu příloh,
- databázový server typu PostgreSQL.

### Klíčová rozhodnutí

| Oblast | Rozhodnutí |
|---|---|
| Zdroj pravdy | Autoritativní stav pro deduplikaci a odeslané alerty je v gitu v `data/state/`. |
| Lokální databáze | SQLite je odvozený čtecí model pro analýzu a report. Lze ji znovu sestavit z delt, state souborů a lokálního archivu. |
| Přílohy | Plný archiv příloh je lokální a mimo git. GitHub může krátkodobě držet prioritní přílohy jako workflow artifacts, ne jako běžné binární commity. |
| Report | Výstup pro běžné čtení je lokální HTML soubor. |
| Notifikace | Výchozí režim je digest za běh, urgentní silné shody mohou dostat samostatný e-mail. |
| Spouštění | Externí cron spouští GitHub Action v pracovní dny ráno, v poledne a večer přes `repository_dispatch`. |

## 2. Cílová architektura

### Přehled toku

1. Externí cron spustí GitHub Actions workflow.
2. Workflow načte `config/sources.yaml` a stáhne aktivní zdroje.
3. Záznamy se normalizují, deduplikují a porovnají s autoritativním stavem v gitu.
4. Nové a změněné záznamy se zapíší jako delty do `data/deltas/`.
5. Stav deduplikace a alertů se aktualizuje v `data/state/`.
6. Alerty se odešlou přes transakční e-mailové API.
7. Prioritní přílohy se v GitHubu stáhnou jen jako krátkodobá pojistka přes workflow artifacts.
8. Lokální `sync.ps1` provede `git pull`, importuje delty do SQLite, stáhne přílohy do lokálního archivu, spustí OCR pro priority a přegeneruje HTML report.

### Role prostředí

| Prostředí | Role | Co drží | Co nedrží |
|---|---|---|---|
| GitHub repo | Sběrný a rozhodovací kanál | konfiguraci, delty, run logy, dedup state, alert ledger | plný archiv příloh, hlavní analytickou databázi |
| GitHub Actions | Automatický sběr a alerting | krátkodobé artifacts pro prioritní přílohy | dlouhodobý archiv dokumentů |
| Lokální počítač | Pracovní analytické prostředí | SQLite, HTML report, content-addressed archiv příloh | autoritativní alert ledger |
| Externí cron | Spouštěč | informaci o posledním triggeru | data z úředních desek |

## 3. Konfigurace zdrojů

`config/sources.yaml` je jediný řídicí soubor pro zapnutí, vypnutí a opravy zdrojů. Adresy se mění, zdroje dočasně nefungují a formáty se vyvíjejí; konfigurace musí umožnit rychlou provozní změnu bez zásahu do zbytku pipeline.

### Oddělení konfiguračního a runtime stavu

| Vrstva | Pole | Hodnoty | Význam |
|---|---|---|---|
| Konfigurace | `config_status` | `active`, `paused`, `experimental`, `retired`, `broken` | Dlouhodobé administrativní rozhodnutí, jak se zdrojem zacházet. |
| Běh | `runtime_state` | `success`, `failed`, `suspect`, `skipped` | Výsledek konkrétního běhu. Nepíše se do `sources.yaml`, ale do run logu a health reportu. |

### Minimální schema zdroje

```yaml
sources:
  - source_id: p4
    name: Praha 4
    enabled: true
    config_status: active
    adapter: ofn_jsonld
    landing_url: "https://cztedeskaext.praha4.cz/eDeska/"
    data_url: "https://cztedeskaext.praha4.cz/eDeska/opendata"
    encoding: utf-8
    timezone: Europe/Prague
    timeout_seconds: 30
    ssl_verify: true
    min_expected_notices: 3
    notes: ""
```

Praha 16 bude ve výchozí konfiguraci:

```yaml
  - source_id: p16
    name: Praha 16
    enabled: false
    config_status: broken
    adapter: html
    landing_url: "https://www.praha16.eu/appo/urd/45160"
    data_url: null
    encoding: utf-8
    timezone: Europe/Prague
    timeout_seconds: 30
    ssl_verify: true
    min_expected_notices: 1
    disabled_reason: "Původní URL vrací 404, nutné ověřit aktuální zdroj."
    notes: ""
```

### Strategie adaptérů

Priorita adaptérů je:

1. OFN JSON-LD,
2. RSS,
3. HTML scraping.

HTML scraping je poslední možnost. Každý HTML zdroj musí mít uložený fixture vzorek pro regresní testy. Pokud se web změní, preferuje se oprava `sources.yaml` nebo konkrétního adaptéru, ne zásah do celé pipeline.

## 4. Datový model a deduplikace

### Kanonická pole záznamu

| Pole | Význam |
|---|---|
| `notice_id` | Stabilní ID záznamu. |
| `source_id` | ID zdroje podle `sources.yaml`. |
| `source_name` | Čitelný název zdroje. |
| `notice_url` | URL detailu záznamu. |
| `canonical_notice_url` | Kanonizovaná URL pro deduplikaci. |
| `title` | Původní název záznamu. |
| `normalized_title` | Normalizovaný název pro fallback dedup a alerty. |
| `agenda` | Agenda/odbor, pokud je dostupný. |
| `document_urls` | Seznam příloh nebo dokumentů. |
| `published_at` | Datum vyvěšení. |
| `valid_until` | Datum sejmutí/relevance. |
| `first_seen_at` | První zachycení systémem. |
| `last_seen_at` | Poslední zachycení systémem. |
| `raw_hash` | Hash normalizované surové reprezentace. |

### Deduplikace záznamů

Před hashováním se kanonizuje URL:

- odstranění tracking a session parametrů (`utm_*`, `sid`, `jsessionid`),
- normalizace hostu,
- normalizace trailing slash,
- dekódování percent-encoding,
- per-source override pro nestabilní query stringy.

Primární ID:

```text
hash(source_id + canonical_notice_url)
```

Fallback ID:

```text
hash(source_id + normalized_title + published_at + canonical_document_url)
```

Nová verze záznamu vzniká jen při změně sledovaných polí: `title`, množina dokumentů, lhůty, `published_at`. Kosmetické změny nevytvářejí novou verzi.

### Autoritativní stav v gitu

| Soubor | Role | Retence |
|---|---|---|
| `data/state/seen_notices.csv` | Deduplikační index již viděných záznamů. | Dlouhodobá, ne 90 dní. |
| `data/state/sent_alerts.csv` | Ledger odeslaných alertů. | Dlouhodobá. |
| `data/deltas/YYYY-MM-DDTHHMMSSZ.csv` | Nové a změněné záznamy z běhu. | 90 dní v gitu, starší jen lokálně/archivně. |
| `data/runs/YYYY-MM-DDTHHMMSSZ.json` | Souhrn běhu a runtime stav zdrojů. | 90 dní v gitu, agregace v SQLite. |

Dedup state a alert ledger se nesmí prořezávat agresivně podle 90denní retence. Jinak hrozí, že starší záznamy budou po opětovném výskytu chybně považovány za nové.

## 5. Lokální SQLite

Lokální SQLite je pracovní a analytická databáze. Není zdrojem pravdy pro odeslané alerty, ale je hlavním místem pro dotazování, report a práci s přílohami.

Navržené tabulky:

| Tabulka | Role |
|---|---|
| `sources` | Snapshot konfigurace zdrojů. |
| `runs` | Historie běhů. |
| `source_health` | Stav zdrojů v jednotlivých bězích. |
| `notices` | Aktuální unikátní záznamy. |
| `notice_versions` | Verze sledovaných polí. |
| `alerts` | Lokální kopie alertů a jejich skóre. |
| `attachments` | Metadata fyzických blobů. |
| `notice_attachments` | Vazby mezi záznamy a přílohami. |

SQLite lze kdykoli obnovit z:

- historického seedu,
- `data/deltas/`,
- `data/state/`,
- lokálního archivu příloh.

## 6. Přílohy a archiv dokumentů

### Cíl

Stávající Power Automate řešení ukládá metadata záznamů, ale nezajišťuje přílohy. Nový systém má tento nedostatek napravit alespoň u prioritních a alertových záznamů a částečně i u ostatních.

### Politika stahování

| Třída | Co sem patří | Kdy se stahuje | Retence |
|---|---|---|---|
| `permanent` | Alerty a prioritní záznamy podle `priority_rules.yaml`. | Ihned jako GitHub artifact pojistka, definitivně lokálně při syncu. | Trvale. |
| `retention_90d` | Ostatní přílohy, pokud jsou dostupné. | Lokálně při syncu. | 90 dní od stažení, pokud nejsou povýšeny. |
| `metadata_only` | Záznamy bez stahování příloh. | Nikdy automaticky. | Jen metadata v SQLite. |

### Dvoufázové stahování

Fáze 1 v GitHub Actions:

- stáhnout jen alertové a prioritní přílohy,
- uložit je jako workflow artifact s definovanou retencí,
- necommitovat binární přílohy do repa jako výchozí režim,
- do run logu zapsat `artifact_name`, `run_id`, `sha256`, velikost a výsledek stažení.

Nouzový commit malých prioritních příloh do `data/priority_attachments/` je možný pouze jako explicitní ruční režim, ne jako default.

Fáze 2 v lokálním syncu:

- stáhnout nové delty,
- stáhnout GitHub artifacts pro prioritní přílohy přes GitHub CLI/API,
- uložit přílohy do lokálního content-addressed archivu,
- stáhnout neprioritní přílohy přímo ze zdroje, pokud jsou ještě dostupné,
- označit nedostupné přílohy jako `missing`.

### Content-addressed blob store

Fyzické soubory:

```text
attachments/blobs/{sha256_prefix}/{sha256}
attachments/text/{sha256}.txt
attachments/ocr/{sha256}.txt
```

Retenční třída není v cestě k souboru. Je uložena ve vazbě `notice_attachments`, aby šla příloha později povýšit bez přesunu souboru.

### Metadata příloh

`attachments`:

| Pole | Význam |
|---|---|
| `sha256` | Hash obsahu a primární identifikátor blobu. |
| `content_type` | MIME typ. |
| `bytes` | Velikost souboru. |
| `downloaded_at` | Čas stažení. |
| `availability` | `ok`, `missing`, `failed`. |
| `text_status` | `none`, `extracted`, `needs_ocr`, `failed`. |
| `ocr_status` | `not_needed`, `queued`, `done`, `failed`. |

`notice_attachments`:

| Pole | Význam |
|---|---|
| `notice_id` | Vazba na záznam. |
| `sha256` | Vazba na blob. |
| `source_id` | Zdroj. |
| `document_url` | Původní URL. |
| `canonical_document_url` | Kanonizovaná URL. |
| `retention_class` | `permanent`, `retention_90d`, `metadata_only`. |

### Retence a promoce

Efektivní retence blobu je nejsilnější retenční třída všech referencí. Blob se smaže pouze tehdy, když:

- na něj neukazuje žádná permanentní reference,
- všechny jeho 90denní reference jsou po retenční době,
- soubor není evidován jako aktivní priorita.

Promoce `retention_90d` na `permanent` mění jen hodnotu reference v `notice_attachments`; fyzický soubor se nepřesouvá.

### Text a OCR

- PDF/DOCX s textovou vrstvou se vytěží do UTF-8 `.txt`.
- Prioritní přílohy bez textové vrstvy projdou OCR.
- OCR se ve v1 spouští jen pro priority.
- Neprioritní skeny dostanou `ocr_status = needs_ocr`.

OCR vyžaduje lokálně nainstalovaný Tesseract s českým jazykovým balíkem `ces`. Pokud není dostupný, systém přílohu neblokuje, ale označí OCR stav jako `queued` nebo `failed` podle konfigurace.

## 7. Alerty a notifikace

### Vysokocitlivostní pravidla v1

Transakční výrazy:

- prodej,
- směna,
- pronájem,
- pacht,
- výpůjčka,
- převod,
- záměr,
- majetkoprávní.

Nemovitostní výrazy:

- pozemek,
- parc. č.,
- k. ú.,
- nemovitost,
- byt,
- nebytový prostor,
- budova,
- stavba,
- jednotka.

Alert vzniká při kombinaci transakčního a nemovitostního signálu. Urgentní alert vzniká při silné shodě typu explicitní `prodej` nebo `směna` plus nemovitostní výraz v názvu.

### Notifikační politika

| Typ | Chování |
|---|---|
| Běžné alerty | Jeden digest za běh. |
| Urgentní alerty | Digest plus samostatný e-mail. |
| Re-run stejného běhu | Neodesílat duplicitní e-mail. |
| Seed import | Nikdy neposílat e-maily. |

Transport:

- výchozí služba: Postmark,
- secrets: `POSTMARK_API_TOKEN`, `ALERT_EMAIL_FROM`, `ALERT_EMAIL_TO`,
- nutné ověřené odesílání a doména/sender signature.

## 8. Monitoring a provozní kontrola

### Health logika

| Situace | Runtime stav | Akce |
|---|---|---|
| Zdroj vrátí validní záznamy | `success` | Zapsat počet záznamů a pokračovat. |
| Zdroj je vypnutý | `skipped` | Zapsat do run logu a reportu. |
| Zdroj spadne technickou chybou | `failed` | Pokračovat dalšími zdroji, upozornit v reportu. |
| Zdroj vrátí 0 nebo podezřele málo záznamů | `suspect` | Neoznačit jako úspěch, zobrazit a upozornit. |

### Signalizace nečinnosti

Dead-man kontrola musí být nezávislá na samotné GitHub Action:

- externí cron/monitor hlídá stáří posledního úspěšného běhu,
- lokální `sync.ps1` také kontroluje stáří posledního běhu v `data/runs/`,
- lokální HTML report zobrazuje stáří posledního celkového běhu i poslední úspěšný běh každého zdroje.

### Ohleduplnost vůči zdrojům

- rozumný `User-Agent`,
- timeouty per-source,
- retry s limitem,
- malé zpoždění mezi požadavky,
- žádné paralelní zatěžování jednoho webu,
- respekt k technickým limitům zdrojů.

## 9. Lokální HTML report

Report je lokální soubor, ne veřejný web. Musí být použitelný i bez vývojářského prostředí.

Minimální obsah:

- přehled posledních běhů,
- nové záznamy,
- alerty,
- prioritní záznamy,
- stav zdrojů,
- vypnuté a rozbité zdroje,
- suspect zdroje,
- přílohy a jejich dostupnost,
- odkazy na původní záznamy a lokální kopie příloh.

Přístupnost:

- stav nesmí být vyjádřen pouze barvou,
- link text musí být popisný,
- tabulky musí mít jasné hlavičky,
- text a stavové štítky musí mít dostatečný kontrast,
- report musí být čitelný při zvětšení.

## 10. Testovací plán

### Unit testy

- validace `sources.yaml`,
- validace `priority_rules.yaml`,
- Praha 16 je vypnutá a přeskočená,
- aktivní zdroje se sbírají, vypnuté se přeskočí,
- OFN JSON-LD, RSS a HTML fixture se normalizují do společného schematu,
- UTF-8 normalizace zachová českou diakritiku,
- kanonizace URL drží stabilní `notice_id`,
- opakovaný běh nad stejnými daty vytvoří 0 delt a 0 alertů,
- změna sledovaného pole vytvoří verzi,
- kosmetická změna verzi nevytvoří,
- alerty zachytí prodej/směnu/pronájem nemovitostí,
- seed import neposílá e-maily,
- 0 záznamů u aktivního zdroje vytvoří `suspect`,
- identický obsah z různých URL vytvoří jeden blob,
- změna obsahu na stejné URL vytvoří nový blob,
- 404 příloha nastaví `availability = missing`,
- prioritní příloha dostane `permanent`,
- neprioritní příloha dostane `retention_90d`,
- promoce `retention_90d` na `permanent` nepřesune soubor,
- retence nesmaže blob s permanentní referencí,
- PDF s textovou vrstvou se vytěží do `.txt`,
- prioritní sken projde OCR, pokud je OCR dostupné.

### Integrační scénáře

- GitHub dry-run vytvoří run log bez commitu a bez e-mailu.
- Ostrý GitHub běh zapíše deltu, aktualizuje git state a pošle digest.
- Urgentní silná shoda pošle digest i samostatný e-mail.
- GitHub Action stáhne prioritní přílohu jako workflow artifact.
- Lokální `sync.ps1` stáhne delty, vyzvedne artifacts, importuje SQLite, uloží přílohy, spustí OCR pro priority a přegeneruje HTML.
- Výpadek jednoho zdroje nezastaví celý běh.
- Souběžné spuštění se serializuje přes `concurrency`.
- Simulace vypnutého PC přes víkend: prioritní příloha je dostupná z GitHub artifactu, i když původní URL mezitím zmizela.

## 11. Známá omezení a rizika

| Riziko | Dopad | Opatření |
|---|---|---|
| Backfill gap u notice | Záznam vyvěšený a sejmutý mezi běhy může být ztracen. | Častější běhy, health monitoring, akceptováno pro v1. |
| Změna HTML struktury | HTML adaptér přestane vracet data. | `suspect` detekce, fixture testy, preference OFN/RSS. |
| Příloha zmizí před lokálním syncem | Dokument není dostupný v lokálním archivu. | GitHub artifact pro prioritní přílohy. |
| Osobní údaje v přílohách | Citlivější lokální archiv a cloud artifacts. | Neveřejné repo, omezený artifact scope, lokální archiv mimo git, opatrnost při sdílení. |
| Růst lokálního archivu | Vyšší nároky na disk. | Content-addressed dedup, retence 90 dní pro neprioritní přílohy. |
| Růst git repa | Pomalejší práce s repem. | Dlouhodobě držet jen state, delty a run logy s retencí; binární přílohy necommitovat defaultně. |
| OCR dostupnost | Prioritní skeny nemusí být prohledatelné. | OCR status v reportu, lokální Tesseract jako volitelná závislost. |

## 12. Technická příloha

### Navržená struktura repozitáře

```text
config/
  sources.yaml
  priority_rules.yaml
data/
  deltas/
  runs/
  state/
    seen_notices.csv
    sent_alerts.csv
src/
  edesk/
    adapters/
    alerts.py
    collect.py
    dedupe.py
    health.py
    normalize.py
    notify.py
    report.py
    seed.py
    sync_local.py
scripts/
  sync.ps1
  rebuild_sqlite.ps1
site/
  index.html
tests/
  fixtures/
  test_*.py
.github/
  workflows/
    refresh.yml
```

### Lokální adresářová struktura mimo git

```text
edesk.sqlite
attachments/
  blobs/
    ab/
      abcd...
  text/
    abcd....txt
  ocr/
    abcd....txt
logs/
  sync-local.log
```

### GitHub artifact sync

Lokální `sync.ps1` musí umět stáhnout prioritní artifacts:

- preferovaně přes GitHub CLI `gh`,
- alternativně přes GitHub REST API,
- podle `run_id` a `artifact_name` z `data/runs/*.json`,
- s lokálním tokenem uloženým mimo repo,
- idempotentně: již stažený `sha256` se nestahuje znovu.

### Secrets

| Secret | Použití |
|---|---|
| `POSTMARK_API_TOKEN` | Odesílání e-mailů. |
| `ALERT_EMAIL_FROM` | Odesílatel. |
| `ALERT_EMAIL_TO` | Příjemce alertů. |
| `GH_PAT_FOR_CRON` | Token pro externí cron, uložený mimo repo. |

### Workflow pravidla

- `concurrency` group pro zákaz souběžných zápisů.
- Dry-run režim bez commitu, bez e-mailu a bez uploadu artifacts.
- Ostrý režim s commitem jen při změnách.
- Pokud není žádná delta, commit se přeskočí.
- Selhání jednoho zdroje neznamená selhání celého workflow, pokud pipeline doběhne a stav zdroje je zalogovaný.

