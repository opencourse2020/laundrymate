# LaundryMate — Development Plan

## 1. Context

The attached application is a French-language pressing / laundry management
system ("Pressing Elegance") built as a React + Vite SPA on Supabase. It covers:

- walk-in and regular clients, with optional receipt-book numbers;
- a catalogue of articles, services and per-article/service prices;
- article variants, photos and a fixed palette of garment colours;
- order intake, production tracking, pickup and payment collection;
- cash-drawer sessions and expenses;
- a read-only dashboard, receipt-book management and public order tracking.

The rebuild must keep the useful operations from the current app, use Django and
PostgreSQL, use HTMX + Bootstrap on the front end, run locally in a Python
virtual environment (no Docker), and stay deliberately small.

## 2. Decisions taken

| Area | Decision |
| --- | --- |
| Backend | Django 5.2 LTS, server-rendered templates |
| Database | PostgreSQL, with an optional project-local cluster (port 55433) created by the setup script |
| Front end | Bootstrap 5.3 + HTMX 2, vendored locally (no CDN at runtime) |
| Icons | Bootstrap Icons font, vendored locally |
| Auth | Django session authentication, staff-only access to the application |
| Brand | Preserve "Pressing Elegance" logo, colours and French UI; app shell named LaundryMate |
| Runtime | Python virtual environment + Waitress for local production serving |
| Static files | WhiteNoise, plus local `media/` for uploaded article photos |
| Testing | Django test suite + smoke checks against the running local app |

No React, Node, Supabase, Docker or cloud service is required at runtime.

## 3. Product scope

The rebuild keeps the operations that make the business run, while folding
related screens together so there are six main navigation entries:

1. **Point de vente** (`/`) — the default landing page. Desktop layout fills one
   screen without page scrolling; the article grid and cart scroll internally.
   - **Dépôt** tab: client search / quick creation / walk-in, article photo grid,
     service selector, cart, urgent flag, pickup date, discount, notes and
     payment-at-deposit.
   - **Retrait** tab: search by order number, client or phone, verify items,
     collect the balance and mark the order picked up.
2. **Tableau de bord** (`/dashboard/`) — one operational dashboard: daily
   revenue, deposits, active/ready/late/unpaid counts, production queue,
   ready-for-pickup list, seven-day payment chart, top services and quick
   actions. The alert cards link to the relevant filtered order list.
3. **Commandes** (`/orders/`) — searchable, filterable order list; detail page
   with ticket, items, payment history, status updates and pickup action.
   Production steps live on each order line so the dashboard can show real
   progress without a separate production module.
4. **Clients** (`/clients/`) — search, create/edit, order history and balances.
5. **Catalogue** (`/catalog/`) — one page with tabs for the price matrix,
   articles and services. Inline price editing, article photos, variants and
   CSV / print export.
6. **Caisse** (`/cash/`) — cash sessions, expenses, payment breakdown and
   receipt-book management in two tabs.

Secondary supporting screens:

- `/login/` — simple branded sign-in.
- `/suivi/<uuid>/` — public, read-only order progress page (minimal data, no
  client identity), reachable from the ticket QR code.
- `/django-admin/` — Django admin, kept available for maintenance.

## 4. Data model (PostgreSQL)

- `Client`: name, phone, email, address, type (`particulier`, `professionnel`,
  `passage`), notes, optional receipt number.
- `Article`: name, description, image path/URL, optional variant relation.
- `ArticleOption`: article variant (name, description, image).
- `Prestation`: service name and description.
- `Tarif`: unique article × service price.
- `Commande`: unique number, client, deposit/pickup dates, status, urgent flag,
  notes, discount, computed total, paid amount, tracking UUID.
- `CommandeLigne`: order, article, optional variant snapshot, service, unit
  price snapshot, quantity, reserves, colours, production status, timestamps.
- `Paiement`: order, amount, method, date, optional cash-session link.
- `CaisseSession`: opening float, operator, opening/closing dates, theoretical
  and counted totals, difference, status.
- `Depense`: cash session, amount, reason, date.
- `RecuCarnet`: start/end/next number, active flag.
- `CouleurPersonnalisee`: custom colour name and hex.
- `AuditLog`: action, target and JSON details for sensitive actions.

Prices and payer-side data are snapshotted on order lines so later catalogue
changes never rewrite past tickets. Totals are recalculated server-side.

## 5. One-screen POS

- Fixed application shell on desktop: 210 px sidebar, 56 px top bar, remaining
  height for the POS workspace.
- Three-column POS: left client/context card, centre article picker + cart,
  right totals/payment card. The article grid and cart scroll inside their
  panels; the page itself stays within the viewport.
- Clicking an article adds it immediately to the cart using the selected
  service. Cart rows expose quantity, service, price, colour palette, reserves
  and remove controls.
- Colour palette remains a 2 × 8 swatch grid, expanded inline in the cart row
  and limited by quantity, preserving the original visual behaviour.
- Payment is a compact Bootstrap modal with "au retrait", 50% deposit, full
  payment and custom amount options.
- On successful deposit the POS shows the printable ticket in a modal with
  "Imprimer" and "Nouveau dépôt". The draft is cleared server-side.
- On screens below 1200 px the workspace stacks naturally and the page may
  scroll; the one-screen guarantee targets desktop POS terminals.

## 6. Improvements over the current app

- One authoritative price/cart total recalculation on the server (the original
  allowed client-provided line prices to become order totals).
- Order numbers generated inside a database transaction.
- Payments and cash sessions reconciled by explicit foreign keys instead of
  date-window guesses.
- Server-rendered, permission-protected operations; no anonymous CRUD policies.
- Walk-in sale no longer blocks when no receipt carnet is available; the number
  is simply omitted with a warning.
- One-screen POS default route; dashboard is dedicated to operations.
- Merged order + production workflow to reduce navigation and duplicate status
  updates.
- No CDN, Node build or external image dependency at runtime.
- Vary/colour, receipt-book and photo features kept, but moved out of the
  critical checkout path.

## 7. Security

- All business views require an authenticated staff user.
- CSRF protection on every mutating request; POST-only logout.
- Object access through explicit querysets; public tracking uses an
  unguessable UUID and returns only progress data.
- Secrets come from `.env`; `.env`, database cluster and virtual environment are
  git-ignored.
- Uploaded article images are validated (JPEG/PNG/WebP, size limit) and stored
  under `media/`.
- Login rate limiting is delegated to the local reverse proxy if the app is
  exposed beyond localhost; production notes are included in the README.

## 8. Milestones

1. Project scaffold, settings and local runtime.
2. Models, migrations, seed command and admin.
3. Authentication and application shell matching the current design.
4. POS deposit / pickup, cart, colours, payment and ticket.
5. Dashboard and order management.
6. Clients, catalogue, cash and receipt books.
7. Public tracking, print styles, QR code.
8. Setup/run scripts, README, tests and visual verification.

## 9. Local runtime

- `scripts/setup.ps1`: creates `.venv`, initialises a project-local PostgreSQL
  cluster when needed, writes `.env`, runs migrations, seeds the catalogue and
  creates the owner account.
- `scripts/run.ps1`: starts the local PostgreSQL cluster if necessary, then
  serves Django with Waitress at `http://127.0.0.1:8000`.
- Manual Postgres configuration remains supported through `DATABASE_URL`.

## 10. Definition of done

- Fresh setup completes from an empty workspace with one command.
- All routes are usable at 1366 × 768; POS does not scroll as a page.
- Django tests cover auth, catalogue pricing, order creation, payments,
  pickup, cash totals and receipt numbering.
- `python manage.py check`, migrations and the test suite pass.
- A smoke run confirms login, dashboard, POS checkout, pickup and public
  tracking against PostgreSQL.
