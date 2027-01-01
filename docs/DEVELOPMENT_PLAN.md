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

1. **Point de vente** (`/`) — the default landing page. Desktop layout uses a
   centred two-column grid (article picker 70%, client/cart column 30%, 75% of
   the remaining width); the page itself does not scroll.
   - **Dépôt** tab: collapsible client/context card above the cart on desktop
     (above the article picker below 1032 px), six-per-row centred article photo
     grid with 140px desktop / 100px mobile-small-tablet thumbnails (fluid 4:3
     on the 992–1031.98px band), prestation buttons, cart, urgent flag, pickup
     date, notes, selectable catalogue discounts, payment-at-deposit, genre/age
     picture buttons and one-row colour palette with an **Autres couleurs**
     control.
   - **Retrait** tab: search by order number, display number, client or phone,
     verify items, collect full or partial payment and mark ready articles as
     picked up. The order stays partially open until every line is delivered;
     remaining client balances can be recovered from the order page.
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
   articles, services, colours and percentage discounts. Inline price editing,
   editable prestations, discounts and article variants, article photos and
   CSV / print export.
6. **Caisse** (`/cash/`) — cash sessions, expenses, payment breakdown and
   receipt-book management in two tabs.

Secondary supporting screens:

- `/login/` — simple branded sign-in.
- `/suivi/<uuid>/` — public, read-only order progress page (minimal data, no
  client identity), reachable from the ticket QR code. A signed-in staff browser
  is redirected to the corresponding pickup detail; other visitors can follow
  an **Accès personnel au retrait** link after signing in.
- `/django-admin/` — Django admin, kept available for maintenance.

## 4. Data model (PostgreSQL)

- `Client`: name, phone, email, address, type (`particulier`, `professionnel`,
  `passage`), notes, optional receipt number.
- `Article`: name, description, image path/URL, optional variant relation.
- `ArticleOption`: article variant (name, description, image).
- `Prestation`: service name and description.
- `Tarif`: unique article × service price.
- `Remise`: catalogue percentage discount with name, description and percentage.
- `Commande`: unique number, reusable 4-digit display number, client,
  deposit/pickup dates, status, urgent flag, notes, selected `Remise`, its
  name/percentage/amount snapshots, `Extra-Remise` amount, pickup adjustment
  amount, computed total, paid amount, tracking UUID.
- `AjustementRetrait`: order, discount amount, staff user and username snapshot,
  timestamp.
- `CommandeLigne`: order, article, optional variant snapshot, genre/age, service,
  unit price snapshot, quantity, reserves, colours, production status,
  timestamps.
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

- Fixed application shell on desktop: a 72 px icon rail (expanding to 224 px on
  hover/focus), 56 px top bar and the remaining height for the POS workspace.
- Two visible columns on desktop: article picker and the right-hand client/cart
  column. The grid is width 75%, with 70/30 columns and equal side margins. The
  client card stacks above the cart and is collapsible; on desktop it tucks
  away automatically once the cart contains an item so the basket has room.
  Below 1032 px it moves above the article picker and the page may scroll.
- Clicking an article opens the option modal. It lists article variants,
  required genre/age picture buttons, priced prestation buttons and colours in
  that order. Cart rows expose quantity, service, price, genre/age, colour
  palette, reserves and remove controls.
- The standard palette fits a single row on large screens; **Autres couleurs**
  reveals the custom colours configured in Catalogue. Colour counts are still
  capped by quantity.
- Catalogue percentage discounts appear as selectable basket buttons below the
  subtotal. The chosen percentage is the **Remise** and applies before the
  fixed **Extra-Remise** amount: `Total = (sous-total × (1 − Remise %)) −
  Extra-Remise`.
- Each active order receives the lowest free 4-digit display number inside the
  order transaction. A PostgreSQL advisory lock serialises allocation and a
  partial unique constraint protects active orders; pickup/cancellation frees
  the number for reuse.
- Payment is a compact Bootstrap modal with "au retrait", 50% deposit, full
  payment and custom amount options.
- On successful deposit the POS shows a centred confirmation modal with the
  display number in very large type, a short order summary, and "Imprimer",
  "Voir la commande" and "Nouveau dépôt". The draft is cleared server-side.
- On screens below 1200 px the workspace stacks naturally and the page may
  scroll; the one-screen guarantee targets desktop POS terminals.
- On phones and tablets the fixed bottom navigation is offset by body padding,
  so the final basket and pickup actions remain fully tappable.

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
- All routes are usable at 1366 × 768; the desktop POS does not scroll as a page.
- Django tests cover auth, catalogue pricing and discounts, order creation,
  display-number allocation/release, payments, partial pickup, pickup
  adjustments, cash totals and receipt numbering.
- `python manage.py check`, migrations and the test suite pass.
- A smoke run confirms login, dashboard, POS checkout, pickup and public
  tracking against PostgreSQL.
