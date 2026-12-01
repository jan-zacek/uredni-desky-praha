# Hetzner Cloud - nastaveni uctu a SSH klicu pro Uredni desky

Stav navodu: 2026-06-27, sjednoceno s funkcnim postupem z RentgenP4.

## Cil

Bezpecne pripravit pristup na Hetzner Cloud VPS pro projekt `uredni-desky`.
Server slouzi pouze jako collector. Hlavni data, SQLite, reporty a notifikacni
ledger zustavaji lokalne na Windows.

Rozlisuj dva typy SSH klicu:

| Klic | Ucel | Typicke umisteni |
|---|---|---|
| Windows -> VPS | sprava serveru z Windows | `C:\\Users\\<user>\\.ssh\edesk_vps_ed25519` |
| VPS `edesk` -> GitHub | read-only deploy key pro `<owner>/<repo>` | `/var/lib/edesk/.ssh/id_ed25519` |

Privatni klice nikdy nekopirovat do repozitare, chatu ani dokumentace.

## Kdyz SSH po vytvoreni serveru nefunguje

Pouzit Hetzner web console, prihlasit se jako `root` heslem ze serveroveho
e-mailu a rucne zapsat public key.

Vyhnout se `cat <<EOF` heredocu ve web konzoli. Pri spatnem vlozeni shell
zustane v rezimu `>` a ceka na ukonceni. Zrusit lze `Ctrl+C`, ale je lepsi
heredoc vubec nepouzivat.

Bezpecny root postup v konzoli:

```bash
mkdir -p /root/.ssh
chmod 700 /root/.ssh
printf '%s\n' 'ssh-ed25519 AAAA... edesk-vps' > /root/.ssh/authorized_keys
chmod 600 /root/.ssh/authorized_keys
chown -R root:root /root/.ssh
sshd -t
systemctl restart ssh
```

Do `printf` patri cely public key jako jeden radek: typ klice, base64 cast a
volitelny komentar. Nepouzivat zkraceny priklad `AAAA...`.

Kontrola na serveru:

```bash
wc -l /root/.ssh/authorized_keys
cat -A /root/.ssh/authorized_keys
ssh-keygen -lf /root/.ssh/authorized_keys
```

Spravne je jeden radek na jeden klic. `cat -A` ma ukazat jeden radek koncici
`$`. `ssh-keygen -lf` musi vypsat fingerprint bez chyby.

## Volitelny ne-root uzivatel pro interaktivni spravu

Pokud je potreba uzivatel `admin`:

```bash
adduser --disabled-password --gecos "" admin
usermod -aG sudo admin
mkdir -p /home/admin/.ssh
chmod 700 /home/admin/.ssh
printf '%s\n' 'ssh-ed25519 AAAA... edesk-vps' > /home/admin/.ssh/authorized_keys
chmod 600 /home/admin/.ssh/authorized_keys
chown -R admin:admin /home/admin/.ssh
sshd -t
systemctl restart ssh
```

Pokud se omylem vytvoril adresar `/home/admin/.ssh/authorized_keys`, oprava:

```bash
rmdir /home/admin/.ssh/authorized_keys
printf '%s\n' 'ssh-ed25519 AAAA... edesk-vps' > /home/admin/.ssh/authorized_keys
chmod 600 /home/admin/.ssh/authorized_keys
chown -R admin:admin /home/admin/.ssh
```

`rmdir` projde jen pro prazdny adresar, proto je bezpecnejsi nez `rm -rf`.

## Systemovy uzivatel pro collector

Collector bezi pod samostatnym systemovym uctem `edesk`, bez interaktivniho
shellu a bez sudo prav. To je jine nez volitelny ucet `admin`.

```bash
useradd --system --create-home --home-dir /var/lib/edesk --shell /usr/sbin/nologin edesk
mkdir -p /var/lib/edesk/.ssh
chmod 700 /var/lib/edesk/.ssh
chown -R edesk:edesk /var/lib/edesk
```

## GitHub deploy key pro uzivatele edesk

VPS ma z GitHubu jen tahat kod. Staci read-only deploy key.

Na serveru:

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

Verejny klic vlozit do GitHub repo `<owner>/<repo>`:

`Settings -> Deploy keys -> Add deploy key`

Nezaskrtavat write access.

Test GitHub pripojeni:

```bash
sudo -u edesk ssh -T git@github.com
```

GitHub muze vratit hlasku, ze shell access neni podporovan. Dulezite je, aby
rozpoznal deploy key a nehlasil `Permission denied`.

## Test SSH z Windows

PowerShell:

```powershell
ssh-keygen -R <VPS_IP>
ssh -i "$env:USERPROFILE\.ssh\edesk_vps_ed25519" `
  -o IdentitiesOnly=yes `
  -o BatchMode=yes `
  -o StrictHostKeyChecking=accept-new `
  <user>@<VPS_IP> "hostname; whoami"
```

Kdyz se server smaze a znovu vytvori na stejne IP, pouzit `ssh-keygen -R <IP>`
kvuli staremu host key zaznamu.

## Typicke chyby z migrace

- KonsoleH/Managed dokumentace o zakazanem root pristupu se netyka Hetzner
  Cloud VPS.
- Public key v Hetzner UI nemusi ukazovat komentar; neni to duvod chyby.
- `cat <<EOF` ve web konzoli je nachylne na rozbiti a prepnuti do `>` rezimu.
- `authorized_keys is not a public key file` znamena typicky rozbity obsah,
  vice radku, garbage v souboru, nebo to, ze `authorized_keys` je adresar.
- Znak `|` na anglicke klavesnici je obvykle `Shift+\`, ale v konzoli je lepsi
  pripravit prikazy bez pipe.
- Pro Codex/skripty pouzivat OpenSSH z PowerShellu, ne PuTTY. PuTTY je potreba
  jen pro rucni interaktivni praci a ma vlastni format klicu.

## Minimalni finalni check

Na serveru:

```bash
sshd -t
systemctl status ssh --no-pager
```

Z Windows:

```powershell
ssh -i "$env:USERPROFILE\.ssh\edesk_vps_ed25519" `
  -o BatchMode=yes `
  <user>@<VPS_IP> "echo ok"
```

Kdyz to vrati `ok`, SSH cast je hotova.
