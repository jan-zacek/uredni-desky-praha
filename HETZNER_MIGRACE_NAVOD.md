# Uredni desky - preklopeni aktualizaci na Hetzner VPS

Stav navodu: dokončeno 2026-06-27, produkční verze `v1.0.0`, podle migrace
RentgenP4.

## Cíl

Prepnout projekt `<owner>/<repo>` ze soucasneho modelu:

`cron-job.org -> GitHub Actions -> commit data do gitu`

na levnejsi a stabilnejsi model:

`Hetzner VPS cron -> raw collector vystupy na VPS -> denni lokalni sync do Windows`

Git ma po migraci drzet kod, konfiguraci, testy, runbooky a referencni vstupy.
Primarni provozni data, SQLite, reporty a notifikacni ledger zustavaji lokalne.
VPS drzi jen kratkodobe raw vystupy collectoru a logy, ne hlavni databazi.

## Proc to delat

Soucasny projekt uz ma v gitu stovky datovych souboru v `data/` a lokalni
`edesk.sqlite` ma stovky MB. Kazdy dalsi GitHub Actions refresh:

- spotrebovava Actions minuty,
- zvetsuje git historii,
- micha kod a runtime data,
- ztizi rollbacky,
- u notifikaci zvysuje riziko zmatku kolem `sent_alerts.csv`.

VPS model je vhodnejsi jako spolehlivy sberny bod. `data/state/sent_alerts.csv`
zustava provozni ledger notifikaci na lokalu; ma jeden zapisovy domov, jinak
hrozi duplicitni e-maily.

## Doporučená cílová architektura

| Vrstva | Stav po migraci |
|---|---|
| GitHub repo | kod, config, testy, dokumentace, `data/legacy/`, `.gitkeep` |
| VPS | collector-only: `collector/runs/*.jsonl`, `collector/runs/*.json`, logy |
| Windows lokál | primarni runtime `data/runs`, `data/deltas`, `data/state`, SQLite read model, HTML report |
| GitHub Actions | vypnuty nebo jen manualni dry-run fallback |
| cron-jobs.com / cron-job.org | vypnuty |
| e-mail notifikace | posila jen lokalni zpracovani, VPS neposila maily |

Pro izolaci od RentgenP4 doporucuji samostatneho linuxoveho uzivatele a cestu:

- uzivatel: `edesk`,
- home a SSH klice: `/var/lib/edesk`,
- repo na VPS: `/opt/uredni-desky`,
- env konfigurace: `/etc/edesk/edesk.env`,
- raw vystupy collectoru: `/opt/uredni-desky/collector/runs`,
- logy: `/var/log/edesk/cron.log`,
- zalohy: `/var/backups/edesk/`.

Na zacatek lze pouzit stejny Hetzner server jako RentgenP4. Zatez je nizka,
dulezite je oddelit uzivatele, adresare, logy, env soubor a cron.

## Co ponechat verzované

Ponechat v gitu:

- `.github/workflows/refresh.yml` jako manualni fallback,
- `config/sources.yaml`,
- `config/priority_rules.yaml`,
- `src/`,
- `tests/`,
- `scripts/`,
- `README.md`,
- `MEMORY.md`,
- `github_actions_navod.md` jako historicky navod,
- `data/legacy/powerautomate-baseline.jsonl`,
- `data/runs/.gitkeep`,
- `data/deltas/.gitkeep`,
- `data/state/.gitkeep`.

Vyrazit z gitu a ignorovat:

- `data/runs/*.json`,
- `data/runs/*.jsonl`,
- `data/runs/*-priority.csv`,
- `data/deltas/*.csv`,
- `data/state/*.csv`,
- `edesk.sqlite`,
- `site/`,
- `logs/`,
- `attachments/`,
- `.env`.

Navrhovany `.gitignore` doplnek:

```gitignore
# Local runtime data and VPS collector output are not stored in git.
data/runs/*
!data/runs/.gitkeep
data/deltas/*
!data/deltas/.gitkeep
data/state/*
!data/state/.gitkeep
collector/

edesk.sqlite
site/
logs/
attachments/
```

Pozor: `data/legacy/` neignorovat, je to referencni import z Power Automate.

## Fáze 0 - zmrazit starý provoz

1. Vypnout cron-job.org joby pro `uredni-desky`.
2. V GitHubu dočasně vypnout workflow `Refresh official boards`, nebo alespoň
   nepouštět `dry_run=false`.
3. Lokálně stáhnout poslední stav:

```powershell
git -C "C:\\path\\to\\uredni-desky" pull --ff-only origin main
```

4. Zálohovat lokální runtime data před změnou:

```powershell
$repo = "C:\\path\\to\\uredni-desky"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$backup = "C:\\Users\\<user>\\uredni-desky-backup-$stamp"
New-Item -ItemType Directory -Force -Path $backup | Out-Null
Copy-Item "$repo\data" "$backup\data" -Recurse
Copy-Item "$repo\edesk.sqlite" "$backup\" -ErrorAction SilentlyContinue
Copy-Item "$repo\site" "$backup\site" -Recurse -ErrorAction SilentlyContinue
```

5. Zaznamenat radky v notifikacnim ledgeru:

```powershell
(Get-Content "$repo\data\state\sent_alerts.csv" | Measure-Object).Count
```

Toto cislo je kontrola, ze pri migraci nevznikl novy prazdny ledger.

## Fáze 1 - připravit repo na code-only režim

1. Pridat runtime pravidla do `.gitignore`.
2. Vyjmout runtime data z indexu, ale nechat je fyzicky na disku:

```powershell
git rm --cached data/runs/* data/deltas/* data/state/*
git add data/runs/.gitkeep data/deltas/.gitkeep data/state/.gitkeep
git add .gitignore
git status --short
```

3. Upravit `.github/workflows/refresh.yml`:

- `permissions.contents` zmenit z `write` na `read`,
- odstranit nebo deaktivovat krok `Commit updated state`,
- idealne ponechat jen manualni `dry_run=true` validaci.

4. Upravit `github_actions_navod.md`:

- oznacit jako historicky fallback,
- doplnit, ze produkce bezi na VPS.

5. Commit:

```powershell
git commit -m "deploy(edesk): keep runtime data local"
git push origin main
```

## Fáze 2 - připravit VPS

SSH ucet a klice nastav podle `deploy/hetzner/SSH_UCET_A_KLIC_NAVOD.md`.
Postup je sjednoceny s RentgenP4: OpenSSH z PowerShellu, zadne heredocy ve web
konzoli a read-only GitHub deploy key pro systemoveho uzivatele `edesk`.

Na VPS jako `root`:

```bash
apt-get update
apt-get install -y ca-certificates cron git openssh-client python3 python3-pip python3-venv rsync
timedatectl set-timezone Europe/Prague

useradd --system --create-home --home-dir /var/lib/edesk --shell /usr/sbin/nologin edesk
mkdir -p /opt/uredni-desky /etc/edesk /var/log/edesk /var/backups/edesk /var/lib/edesk/.ssh /opt/uredni-desky/collector/runs
chown -R edesk:edesk /opt/uredni-desky /var/log/edesk /var/backups/edesk /var/lib/edesk
chmod 700 /var/lib/edesk/.ssh
```

GitHub deploy key:

```bash
sudo -u edesk ssh-keygen -t ed25519 \
  -f /var/lib/edesk/.ssh/id_ed25519 \
  -C "uredni-desky-hetzner" \
  -N ""

cat >/var/lib/edesk/.ssh/config <<'EOF'
Host github.com
  HostName github.com
  User git
  IdentityFile /var/lib/edesk/.ssh/id_ed25519
  IdentitiesOnly yes
EOF
chown edesk:edesk /var/lib/edesk/.ssh/config
chmod 600 /var/lib/edesk/.ssh/config

cat /var/lib/edesk/.ssh/id_ed25519.pub
```

Public key vlozit do GitHub repo `<owner>/<repo>`:

`Settings -> Deploy keys -> Add deploy key`

Doporuceni: read-only deploy key. VPS ma z gitu jen tahat kod; runtime data
nema pushovat zpet.

Repo a Python:

```bash
sudo -u edesk git clone git@github.com:<owner>/<repo>.git /opt/uredni-desky
sudo -u edesk python3 -m venv /opt/uredni-desky/.venv
sudo -u edesk /opt/uredni-desky/.venv/bin/python -m pip install --upgrade pip
sudo -u edesk /opt/uredni-desky/.venv/bin/python -m pip install -e "/opt/uredni-desky[dev]"
```

Alternativne po naklonovani repa spustit instalator po vzoru RentgenP4:

```bash
bash /opt/uredni-desky/deploy/hetzner/install.sh
```

Collector konfigurace mimo repo:

```bash
nano /etc/edesk/edesk.env
chmod 640 /etc/edesk/edesk.env
chown root:edesk /etc/edesk/edesk.env
```

Obsah nema obsahovat SMTP ani databazove udaje; VPS jen sbira raw JSONL:

```bash
EDESK_BRANCH=main
EDESK_REMOTE=origin
EDESK_HOME=/opt/uredni-desky
EDESK_USER_HOME=/var/lib/edesk
EDESK_COLLECTOR_DIR=/opt/uredni-desky/collector/runs
EDESK_LOCK_FILE=/tmp/edesk.lock
EDESK_LOCK_WAIT_SECONDS=1800
```

E-mailove notifikace zustavaji lokalni. Na VPS se nemaji nastavovat SMTP
hesla ani `SEND_EMAIL=true`.

## Fáze 3 - ponechat aktuální runtime data lokálně

Soucasna data se na VPS neprenaseji. Na serveru ma vznikat jen novy raw vystup
collectoru v `collector/runs`. Lokalni `data/`, `edesk.sqlite`, `site/` a
notifikacni ledger zustavaji na Windows.

Kontrola lokalniho stavu:

```powershell
$repo = "C:\\path\\to\\uredni-desky"
(Get-ChildItem "$repo\data\runs" -File | Measure-Object).Count
(Get-ChildItem "$repo\data\deltas" -File | Measure-Object).Count
(Get-Content "$repo\data\state\sent_alerts.csv" | Measure-Object).Count
```

Kontrola VPS pred prvnim behem:

```bash
test ! -f /opt/uredni-desky/edesk.sqlite
test ! -d /opt/uredni-desky/data/runs
mkdir -p /opt/uredni-desky/collector/runs
chown -R edesk:edesk /opt/uredni-desky/collector
```

Po prvnim sberu ma na VPS vzniknout jen:

```bash
ls -lh /opt/uredni-desky/collector/runs
```

## Fáze 4 - vytvořit VPS job wrapper

Doporuceny soubor: `/opt/uredni-desky/deploy/hetzner/edesk-job.sh`.

Skeleton:

```bash
#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="${EDESK_ENV_FILE:-/etc/edesk/edesk.env}"

if [ -f "$ENV_FILE" ]; then
  set -a
  source "$ENV_FILE"
  set +a
fi

REPO="${EDESK_HOME:-/opt/uredni-desky}"
LOCK_FILE="${EDESK_LOCK_FILE:-/tmp/edesk.lock}"
BRANCH="${EDESK_BRANCH:-main}"
REMOTE="${EDESK_REMOTE:-origin}"
PYTHON="$REPO/.venv/bin/python"
COLLECTOR_DIR="${EDESK_COLLECTOR_DIR:-$REPO/collector/runs}"

exec 9>"$LOCK_FILE"
flock -w 1800 9

cd "$REPO"

if [ ! -x "$PYTHON" ]; then
  echo "Missing Python runtime: $PYTHON" >&2
  exit 65
fi

mkdir -p "$COLLECTOR_DIR" logs

git fetch "$REMOTE" "$BRANCH"
git reset --hard "$REMOTE/$BRANCH"

RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)"

"$PYTHON" -m edesk.collect \
  --config config/sources.yaml \
  --output "${COLLECTOR_DIR}/${RUN_ID}.jsonl" \
  --run-log "${COLLECTOR_DIR}/${RUN_ID}.json" \
  --run-id "$RUN_ID"

find "$COLLECTOR_DIR" -type f -name '20*.json' -mtime +30 -delete
find "$COLLECTOR_DIR" -type f -name '20*.jsonl' -mtime +30 -delete

if [ -n "$(git status --short --untracked-files=no)" ]; then
  echo "Tracked changes remain after edesk job; runtime data should be ignored." >&2
  git status --short --untracked-files=no >&2
  exit 70
fi

echo "Edesk collector finished: ${RUN_ID}"
```

Nastavit prava:

```bash
chmod +x /opt/uredni-desky/deploy/hetzner/edesk-job.sh
chown edesk:edesk /opt/uredni-desky/deploy/hetzner/edesk-job.sh
```

Poznamka: VPS nesmi vytvaret `data/state`, `data/deltas`, `edesk.sqlite`,
`site/index.html` ani posilat notifikace. `git clean -fdx` nespoustet, smazalo
by i ignorovane collector vystupy.

## Fáze 5 - cron na VPS

Doporuceny soubor: `/etc/cron.d/edesk`.

Varianta s tremi dennimi kontrolami:

```cron
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
TZ=Europe/Prague
MAILTO=""

20 5,12,19 * * * edesk /opt/uredni-desky/deploy/hetzner/edesk-job.sh >> /var/log/edesk/cron.log 2>&1
```

Pokud chceme zachovat puvodni presny cas z `cron-job.org`, prepis cron na stejny
rozvrh. Uredni desky nepotrebuji frekvenci typu Rentgen; denne az nekolikrat
denne je typicky dost.

Aktivace:

```bash
install -o root -g root -m 0644 /opt/uredni-desky/deploy/hetzner/edesk.cron /etc/cron.d/edesk
systemctl restart cron
systemctl is-active cron
```

## Fáze 6 - lokální sync z VPS

`scripts/sync.ps1` ma po migraci:

1. aktualizovat kod z `origin/main` jen pri cistem trackovanem stromu,
2. stahnout jen raw collector soubory z `/opt/uredni-desky/collector/runs`,
3. zkopirovat do lokalniho `data/runs` pouze soubory, ktere jeste chybi,
4. lokalne spustit `edesk.ingest` pro dopocet `data/state`, `data/deltas` a
   `*-priority.csv`,
5. lokalne spustit `edesk.sync_local` pro obnovu SQLite a HTML reportu,
6. nikdy neposilat e-maily z VPS.

Spusteni:

```powershell
.\scripts\sync.ps1
```

Po overeni zalozit denni Codex cron automatizaci `Úřední desky lokální sync`,
napr. v 19:45 Europe/Prague, tedy po vecernim sberu na VPS v 19:20.

Automatizace ma spoustet:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\sync.ps1
```

Pokud existuje starsi Windows Task Scheduler uloha `UredniDeskySync`, nechat ji
vypnutou jako rucni zalohu. Neprovozovat ji soucasne s Codex automatizaci,
jinak mohou dva importy soucasne zapisovat do stejne lokalni SQLite databaze.

Volitelne lze prepsat vzdaleny adresar:

```powershell
.\scripts\sync.ps1 -RemoteCollectorDir "/opt/uredni-desky/collector/runs"
```

Lepsi varianta je pouzit `rsync`, pokud bude na Windows dostupny. Pro zacatek
staci `scp -r`, jen bude pomalejsi.

## Fáze 7 - vypnout starou infrastrukturu

Po uspesnem VPS testu:

1. cron-job.org joby pro `uredni-desky` vypnout.
2. GitHub workflow vypnout:

```powershell
$env:GH_PROMPT_DISABLED = "1"
gh workflow disable refresh.yml --repo <owner>/<repo>
```

3. GitHub Actions secrets ponechat jen jako historicky fallback, nebo je
   odstranit po overeni noveho provozu.
4. Fine-grained token pro cron-job.org zrusit.

## Fáze 8 - validace

Pred zapnutim cronu:

```bash
sudo -u edesk /opt/uredni-desky/.venv/bin/python -m pytest
sudo -u edesk /opt/uredni-desky/deploy/hetzner/edesk-job.sh
tail -n 100 /var/log/edesk/cron.log
```

Kontroly:

- na VPS vznikl novy `collector/runs/<RUN_ID>.jsonl`,
- na VPS vznikl novy `collector/runs/<RUN_ID>.json`,
- na VPS nevznikl `edesk.sqlite`, `site/index.html` ani `data/state`,
- `git status --short` na VPS neukazuje runtime data jako trackovane zmeny,
- lokalni `scripts/sync.ps1` stahne raw vystupy,
- lokalne vznikne/pribude `data/runs/<RUN_ID>.jsonl`,
- lokalne vznikne/pribude `data/runs/<RUN_ID>-priority.csv`,
- lokalne vznikne delta soubor v `data/deltas/`,
- lokalni `data/state/sent_alerts.csv` se nezresetuje,
- lokalni `edesk.sqlite` a `site/index.html` se pregeneruji.

E-mailove notifikace se ovladaji jen lokalne. Pokud maji byt soucasti denniho
lokalniho zpracovani, musi se spoustet az po `edesk.ingest` nad lokalnim
`*-priority.csv` a s lokalnim ledgerem `data/state/sent_alerts.csv`.

VPS env nema obsahovat `SEND_EMAIL=true`.

## Rollback

Kdyz VPS varianta selze:

1. Vypnout `/etc/cron.d/edesk`.
2. Lokalni data zustavaji primarni; podle potreby obnovit jen lokalni zalohu z
   faze 0.
3. Znovu povolit GitHub Actions workflow a cron-job.org.
4. Vratit commit, ktery vyjmul `data/` z gitu, jen pokud opravdu chceme zpet
   datove commity v GitHubu.

Bezpecnejsi kratkodoby rollback je nechat code-only repo a spustit jednorazovy
lokalni collector/sync bez mailu, nez hned vracet datove commity.

## Doporučený pořádek implementace

1. Vytvorit v repu `deploy/hetzner/` soubory:
   - `install.sh`,
   - `edesk-job.sh`,
   - `edesk.cron`,
   - `edesk.env.example`,
   - `SSH_UCET_A_KLIC_NAVOD.md`,
   - upravit `scripts/sync.ps1`,
   - pridat lokalni `edesk.ingest`.
2. Commitnout code-only boundary a runtime `.gitignore`.
3. Nasadit repo na VPS bez SMTP secrets a bez prenosu databaze.
4. Spustit jeden manualni VPS collector beh.
5. Overit, ze na VPS vznikl jen `collector/runs`.
6. Spustit lokalni sync a otevrit `site/index.html`.
7. Vypnout cron-job.org a GitHub Actions produkcni workflow.
8. Zapnout VPS cron.
9. Nastavit denni lokalni synchronizaci z collectoru.
10. Maily resit pouze lokalne nad lokalnim ledgerem.
11. Doplnit `MEMORY.md` a `README.md` aktualnim stavem, podobne jako u
    RentgenP4.
