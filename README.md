# LaundryMate — Pressing Elegance

A small, self-hosted laundry / pressing management application rebuilt with
**Django + PostgreSQL + HTMX + Bootstrap**. The interface is in French to match
the original Pressing Elegance app. No Docker, Node build or cloud service is
needed at runtime.

The application defaults to the **Point de vente** screen. On a desktop POS
terminal (tested at 1366 × 768) the whole page stays inside one screen; the
article grid and cart scroll internally. The second main screen is a single
operations dashboard.

## Quick start (Windows)

Requirements:

- Python 3.10+ (tested with Python 3.13)
- PostgreSQL 14+ installed locally (tested with 14.5)

From the project folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run.ps1
```

Or simply double-click **`setup.cmd`**, then **`run.cmd`**.

Open <http://127.0.0.1:8000>.

`setup.ps1` creates:

- `.venv` and installs the pinned Python packages;
- a **project-local PostgreSQL cluster** in `.pgdata` on port `55433`
  (unless `.env` points to an existing database);
- the schema, the default catalogue (20 articles, 6 services, 36 prices) and
  an initial receipt book `0001 → 0100`;
- the owner account. If no password is supplied, it is generated and printed
  once by the setup command.

By default the owner account is `admin`. If you do not pass `-AdminPassword` to
the setup script, a strong password is generated and printed once. You can also
choose it explicitly:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -AdminPassword "YourStrongPassword"
```

Change the password after the first login from the user menu **Changer le mot
de passe**.

Runtime data, secrets and local PostgreSQL files are intentionally git-ignored:
`.env`, `.venv/`, `.pgdata/`, `staticfiles/` and `media/`.

## Quick start (Ubuntu / Linux VPS, direct test server)

The PowerShell scripts are for Windows. On Ubuntu 22.04/24.04 use the system
PostgreSQL service and these commands. They assume the repository is in
`~/laundrymate` and Python 3.10 or newer is available (`python3 --version`).
Replace `VPS_IP` with the server's public IP.

```bash
export VPS_IP="203.0.113.10"
read -rsp "Choose an admin password: " ADMIN_PASSWORD; echo
DB_PASSWORD="$(openssl rand -hex 24)"

sudo apt update
sudo apt install -y python3 python3-venv python3-pip postgresql
sudo systemctl enable --now postgresql

sudo -u postgres psql -c "CREATE USER laundrymate WITH PASSWORD '$DB_PASSWORD';"
sudo -u postgres psql -c "CREATE DATABASE laundrymate OWNER laundrymate;"

cd ~/laundrymate
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cat > .env <<EOF
DJANGO_SECRET_KEY=$(openssl rand -hex 48)
DJANGO_DEBUG=False
ALLOWED_HOSTS=127.0.0.1,localhost,$VPS_IP
CSRF_TRUSTED_ORIGINS=http://127.0.0.1:8000,http://$VPS_IP:8000
DATABASE_URL=postgresql://laundrymate:$DB_PASSWORD@127.0.0.1:5432/laundrymate
SITE_NAME=Pressing Elegance
SITE_TAGLINE=Gestion de pressing
APP_NAME=LaundryMate
SITE_BASE_URL=http://$VPS_IP:8000
DJANGO_TIME_ZONE=Africa/Casablanca
EOF

python manage.py migrate
python manage.py seed_catalog
python manage.py collectstatic --noinput
OWNER_PASSWORD="$ADMIN_PASSWORD" python manage.py create_owner --username admin
```

Open port 8000 in UFW **and** in the VPS provider's firewall/security group:

```bash
sudo ufw allow 8000/tcp
```

Start the test server (foreground first, to see errors):

```bash
.venv/bin/waitress-serve --listen=0.0.0.0:8000 config.wsgi:application
```

Then open `http://$VPS_IP:8000` and sign in as `admin` with the password you
chose. For a server that keeps running after closing SSH:

```bash
nohup .venv/bin/waitress-serve --listen=0.0.0.0:8000 config.wsgi:application > ~/laundrymate.log 2>&1 &
tail -f ~/laundrymate.log
```

For a safer test without opening port 8000, keep the Waitress listener on
`127.0.0.1:8000` (and do not add the UFW rule), optionally set `SITE_BASE_URL=`
empty in `.env`, and create an SSH tunnel from your own computer:

```bash
ssh -L 8000:127.0.0.1:8000 youruser@VPS_IP
# Then open http://127.0.0.1:8000 locally.
```

This is an HTTP test server. Before using the app for real customers, put it
behind HTTPS (for example Nginx + Let's Encrypt) and use strong unique
passwords. `DEBUG` is already disabled.

## Everyday commands

```powershell
# Start (also starts the local Postgres cluster, runs migrations and collects static files)
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run.ps1

# Same, on a different port
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run.ps1 -Port 9000

# Allow phones/tablets on the local network (see "Order tracking" below)
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run.ps1 -Bind 0.0.0.0

# Tests
.\.venv\Scripts\python.exe manage.py test
```

`run.ps1` keeps running in the terminal; press `Ctrl+C` to stop it. If it
started the local PostgreSQL instance itself, it stops it on exit.

## Using the application

### Point de vente (home page)

- The navigation sidebar stays as an icon rail and expands over the page when
  hovered (or focused with the keyboard).
- On desktop the POS uses a centred two-column grid (75% of the remaining width):
  the article picker takes 70% and the right column takes 30%, with the
  collapsible client card stacked above the cart. Once the cart contains an item
  on desktop, the client card tucks itself away so the basket has room; expand
  it from its header to edit the pickup date/time, urgency or notes. Below
  1032 px the client card moves above the article picker and the workspace
  stacks for tablets/phones.
- Article tiles use a centred six-column layout on tablets and desktops.
  Thumbnail height is 140px in desktop mode (from 1032px wide) and 100px on
  phones and small tablets (up to 991.98px); the 992–1031.98px tablet band
  keeps the fluid 4:3 fallback. Phones step down to four and then three columns
  so the images stay readable and easy to tap.
- **Dépôt**: select a regular client or create a walk-in client (`Passage`).
  Prestations are shown as selectable buttons. Clicking an article opens a
  modal with its variants, required genre/age picture buttons, priced
  prestations and one-row colour palette, in that order, before adding it to
  the cart. The colour palette has an **Autres couleurs** button for the custom
  colours configured in Catalogue. The selected client name remains visible
  while the card is collapsed. The cart is stored in the Django session, so the
  browser can be refreshed without losing the ticket.
- Each cart row supports service, quantity, colours, genre/age, article variant
  and reserves. Colours are capped at one per item, like the original app.
- Every active order receives a reusable **4-digit display number** (`0000` to
  `9999`) when it is confirmed. All articles in the order share it, it is
  released when the order is picked up or cancelled, and it is shown in the
  confirmation dialog, at pickup and on the printed ticket.
- Pickup date/time, urgency and notes live in the client card. Click
  **Valider le dépôt** to choose an optional deposit and confirm the order.
  Prices always come from the tariff matrix on the server; the browser cannot
  override them.
- Catalogue **Remises** are selectable as buttons below the subtotal. The chosen
  percentage is the **Remise** and applies first; the amount field is the
  **Extra-Remise** and applies after. For example: subtotal 20 DH, Remise 10%,
  Extra-Remise 4 DH → total 14 DH. The applied discount snapshots its name,
  percentage and amount on the order.
- The final ticket is printable in 80 mm format, contains a tracking QR code
  and prints each line's option, genre/age and colour values without the
  “Option”/“Couleur” labels, plus the display number and any pickup adjustment.
- On phones and tablets, matching bottom padding keeps the final **Valider le
  dépôt** and **Passer au retrait** actions fully above the fixed navigation.
- **Retrait** tab: search by order number, display number, client name, phone or
  receipt number. Verify the items, collect any balance and validate the
  pickup.
- At pickup, only articles marked **Prêt** can be selected; an order can be
  delivered in several visits. The order stays open as **Partiellement retiré**
  and keeps its display number until every article has been delivered.
- Partial payment at pickup is allowed for **Particulier** and **Professionnel**
  clients; the remaining balance stays attached to the order and their client
  account. **Passage** clients must settle the full balance at pickup.
- The Payments section of the order page includes an **Ajustement au retrait**
  form. Each adjustment is recorded with the staff username and timestamp,
  reduces the total and the balance, and is capped at the remaining balance so
  already-collected payments are never refunded automatically.

### Tableau de bord

One operational dashboard shows today's collections and deposits, active,
ready, late, urgent and unpaid orders, the production queue, ready-for-pickup
orders, the last seven days of payments, top services and the latest orders.
Alert tiles link directly to the relevant filtered order list.

### Commandes

Search and filter orders. The detail page handles:

- line-by-line production steps (`Reçu → Lavage → Repassage → Prêt`);
- marking all items ready;
- partial payments, pickup adjustments with actor/timestamp history and
  outstanding balances;
- cancellation of unpaid orders that still have no delivered articles;
- the printable ticket and a direct link to pickup.

### Clients

Search, create and edit client records, including walk-in receipt numbers.
The detail page shows contact details, lifetime paid amount, outstanding
balance and complete order history.

### Catalogue & tarifs

The original price matrix is preserved as an inline-editable grid. Click a
cell, type a price and press Enter; clear the field to remove a price. The
same page manages article photos, variants, services, custom colours,
percentage discounts (name, description, percentage), CSV export and a
print/PDF-ready price list. Existing prestations, discounts and article
variants can be edited from their cards or option rows without deleting them;
an article variant's photo can be kept, replaced or removed.

### Caisse & reçus

Open/close cash sessions, record expenses, see live theoretical cash, the
payment breakdown and session history. Receipt books of 100 four-digit numbers
are managed in the second tab.

### Public order tracking

Every ticket contains a QR code pointing to `/suivi/<uuid>/`. That page shows
only the order number, progress status, pickup date and urgency; it never shows
the client identity. It is the only business route that does not require a
login.

When a staff member who is already signed in scans a receipt QR code, that same
tracking URL redirects directly to the pickup page with the order selected and
its display number highlighted. On a phone the page scrolls to the selected
order. If the browser is not signed in, the public tracking page shows an
**Accès personnel au retrait** link that signs in and then returns to that
pickup.

By default the app listens on `127.0.0.1`, so only the machine itself can reach
it. For phone tracking on the same Wi-Fi:

1. Run `run.ps1 -Bind 0.0.0.0`.
2. Open the app from the POS PC using the **network** URL printed by the script
   (for example `http://192.168.1.20:8000`) when printing tickets, so the QR
   code points to an address the phone can reach.
3. Optionally set `SITE_BASE_URL=http://192.168.1.20:8000` in `.env` to force a
   fixed base for QR codes.

Only the authenticated owner account can access business screens. If the app
is exposed beyond the local network, put it behind HTTPS and a reverse proxy.

## Database choices

### Local project cluster (default)

`setup.ps1` uses the installed PostgreSQL binaries to create `.pgdata` with:

- user `laundrymate`;
- database `laundrymate`;
- port `55433`;
- a generated password stored in `.env`.

This avoids depending on the password of an existing system PostgreSQL service
and is the easiest option for a single Windows POS machine.

### Existing PostgreSQL server

Create `.env` from `.env.example` and set `DATABASE_URL` before the first setup
run, for example:

```text
DATABASE_URL=postgresql://myuser:mypassword@127.0.0.1:5432/laundrymate
```

`setup.ps1` respects an existing `.env` and skips the project-local cluster.
Alternatively pass `-DatabaseUrl` to a first setup run.

### Time zone and currency

- Currency is **DH**.
- Default time zone is `Africa/Casablanca` (set `DJANGO_TIME_ZONE` in `.env` to
  change it).

## Development

```powershell
.\.venv\Scripts\python.exe manage.py runserver
.\.venv\Scripts\python.exe manage.py test
.\.venv\Scripts\python.exe manage.py makemigrations
.\.venv\Scripts\python.exe manage.py migrate
```

For development with auto-reload and uncollected static files, set
`DJANGO_DEBUG=True` in `.env` and use `runserver`. The normal `run.ps1` path
uses Waitress + WhiteNoise with `DEBUG=False`.

The project uses:

- `django` 5.2 LTS, `psycopg` 3, WhiteNoise, Waitress, qrcode and Pillow;
- vendored Bootstrap 5.3, Bootstrap Icons and HTMX 2 in `static/vendor/`;
- no JavaScript build step.

The development plan and scope decisions are in
[`docs/DEVELOPMENT_PLAN.md`](docs/DEVELOPMENT_PLAN.md).

## Project layout

```text
config/                 Django settings and root URLs
core/                   Models, services, forms, views, tests, management commands
templates/              Server-rendered pages and HTMX fragments
static/                 Vendored CSS/JS and catalogue photos
scripts/setup.ps1       First-time environment + database setup
scripts/run.ps1         Migrate, collect static, start Postgres (if needed) and Waitress
scripts/fetch_assets.py Maintainer-only asset downloader
docs/                   Development plan, screenshots
```

## Main decisions / improvements over the original

- The POS is the home screen, not the dashboard; it fits one desktop screen.
- Orders and production tracking are merged into one **Commandes** module to
  reduce navigation and duplicate status updates.
- Retail totals and line prices are recalculated server-side; the browser
  cannot alter them. Discounts are validated against the subtotal.
- Order numbers are generated transactionally; payments can be attached to an
  explicit cash session.
- Display numbers are allocated under a PostgreSQL advisory lock as the lowest
  free 4-digit number for active orders. A partial unique constraint prevents
  duplicate active numbers, while retired/cancelled orders release their number
  for reuse. This supports the 10,000-number pool and the expected peak of under
  2,000 active orders.
- Walk-in clients are not blocked when no receipt book is active; the receipt
  number is simply omitted.
- Catalogue prices can be edited inline, articles can have photos and variants,
  and the tariff list can be exported as CSV or printed as a PDF.
- The public tracking page never exposes client data.
- Authentication, password change and a staff-only access gate are included.

## Screenshots

The `docs/screenshots/` folder contains captures of the local running
application. They use a small sample ticket for illustration; the delivered
database itself starts with a clean catalogue and no fake orders.

![Point de vente](docs/screenshots/02-pos-empty.png)

![Article options, genre/age, prestation and colors](docs/screenshots/19-article-modal.png)

![Additional colors](docs/screenshots/20-article-modal-colors.png)

![Display number confirmation](docs/screenshots/05-pos-done.png)

![Basket with a catalogue Remise and an Extra-Remise](docs/screenshots/03-pos-cart.png)

![Client card expanded to enter pickup details](docs/screenshots/21-client-expanded.png)

![Pickup with highlighted display number](docs/screenshots/14-pickup-detail.png)

![Phone QR scan opening the pickup page](docs/screenshots/23-mobile-scan.png)

![Tableau de bord](docs/screenshots/06-dashboard.png)

![Catalogue](docs/screenshots/08-catalog.png)

![Catalogue percentage discounts](docs/screenshots/24-catalog-remises.png)

![Mobile basket with the validation button above the bottom navigation](docs/screenshots/25-mobile-cart-bottom.png)

![Sidebar expanded on hover](docs/screenshots/18-sidebar-hover.png)
