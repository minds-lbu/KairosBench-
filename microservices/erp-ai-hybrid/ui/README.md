# Operations console

A React + TypeScript admin console over the ERP core, the material ledger and the AI layer.

```bash
make up                      # the ui service comes up with the stack
open http://localhost:3001

cd ui && npm install         # local development
npm run dev                  # Vite on :5173, proxying /api to localhost:8080
npm run build                # tsc -b && vite build
```

Sign in with the seed operator (`erp-admin` / `erp-admin-pw`). The console holds its JWT
in `sessionStorage` and calls everything through `/api`, so it is subject to exactly the
same gate as any other client — if a request works here it works for anyone.

## Panes

The console reaches every route in `api-gateway`'s table except four, and the exception is
the point rather than an omission: `POST /stock/{sku}/reserve`,
`POST /stock/reservations/{id}/release|commit` and `POST /customers/{id}/credit/charge|release`
are the saga's own steps. Placing an order takes a hold and charges a line; shipping commits
that hold; cancelling releases and refunds it. A console button that did any of those halves
directly could leave stock held against no order, or credit charged for one that was
compensated away — inconsistency the domain has no way to detect, because each call is
individually legal. So the console places, advances and cancels orders, and the holds are
readable but not writable.

**Operations**

| Pane | Reads / writes |
|---|---|
| Overview | Per-service reachability, the six counts, the request-class table |
| Orders | Place an order (Class A), advance, cancel, and the line/price breakdown per order |
| Stock | On-hand vs reserved vs available, setting a line, and inspecting a hold |
| Material ledger | Position, segments, movement history, posting, reversal, physical count |
| Cold chain | Create a batch, record probe readings, assess, release — cumulative exposure, not a threshold |

**Master data**

| Pane | Reads / writes |
|---|---|
| Customers | Register, tier and credit line, suspend/reactivate, and a standalone credit check |
| Products | Catalog upsert, category filter, and a line quote showing the volume ladder |

**AI layer**

| Pane | Reads / writes |
|---|---|
| Assist | Class B and Class A′, sync and async — the four combinations the study compares |

Three things the panes deliberately will not do:

- **Cancel is not offered on a shipped order, and Advance is not offered from a terminal
  state.** `OrderStatus` decides both; a console that offers a transition the aggregate
  refuses is teaching the operator to expect a 409.
- **Async is not offered for Class A′.** There is no queued order-lookup path, and a
  toggle that implied one would be describing a system that does not exist.
- **The AI layer is not probed for reachability.** Every call to it is a request of a
  measured class; a background health check would put console traffic in the traces the
  study reads. The ERP reads the Overview needs anyway are reused instead.

## Layout

```
src/
  api/          client.ts (transport, ApiError, 401 handling) + types.ts (wire shapes)
  auth/         AuthContext (session, link probe) + SignIn
  components/   AppShell, DataGrid (with expandable rows), ui.tsx (Button, Badge, Card,
                Field, MessageBar, Tile, Meter, Facts, Segmented, Icon)
  hooks/        useResource — the loading / error / loaded triple every pane shares
  lib/          format.ts — decimal, count, percent, timestamp, initials
  panes/        one file per pane
  styles/       tokens.css (design tokens) + app.css
```

`types.ts` tracks the Java records field for field. Where the two have drifted it has been
a real defect both times: the status union carried `PAID` and `PICKED`, which the
`OrderStatus` enum has never had, and was missing `PICKING` and `PACKED`, which it does —
so two of the five fulfilment states rendered as unstyled unknowns.

## Four decisions worth knowing

**It is served by its own nginx container that proxies `/api`, rather than enabling CORS
on the gateway.** api-gateway is the root of every trace in the study; adding response
filters there changes a service that is *under measurement* for the benefit of something
that is not. Proxying keeps the measured plane untouched — the console is a client, not a
participant.

**The build step is real, and so is the lockfile discipline.** The previous console was
vanilla HTML/CSS/JS specifically to keep a drifting lockfile out of a reproducible
artefact. That concern did not disappear with React, it got answered: every version in
`package.json` is exact, `package-lock.json` is committed, the image builds with
`npm ci` — which fails rather than silently resolves if the two disagree — and the
runtime image still contains no JavaScript toolchain, just nginx and static files.
Dependencies are React, React DOM and React Router. Server state is a 40-line
`useResource` hook rather than a query library, for the same reason.

**Fluent 2 / Dynamics 365, light.** The previous theme was dark "tactical telemetry" —
near-black substrate, hairline rules, 12px monospace throughout. It photographed well and
read badly. This one uses the D365 palette and density: `#f5f5f5` canvas, white surfaces,
one brand blue, 4px radii, 14px body text, and colour reserved for status. The lightest
text in use (`#616161`) still clears AA at body size.

**No font is shipped.** Dynamics 365 is set in Segoe UI, which is licensed to Windows and
cannot be redistributed with an application. The stack in `tokens.css` asks the operating
system for its own UI face instead — Segoe UI Variable on Windows, San Francisco on macOS,
the system default elsewhere — all already licensed to whoever is running the browser, and
close enough in metrics that the layout does not move. Icons are hand-drawn inline SVG for
the same reason: Fluent's icon set is not redistributable either.

## What it does when the backend is not ready

The console is written against a system that is partly built, so absence is displayed
rather than thrown:

| Condition | What you see |
|---|---|
| `ERP_DEPTH=thin` | Position reads *"the segment model is disabled"*, not zeroes. Zeroes would say "no stock" when the truth is "not enabled". |
| Deployed build predates Phase 5 | Ledger and cold-chain panes say *"absent in the deployed build"* rather than showing an empty table. |
| AI layer down, `fail_open` | Assist answers are tagged *Degraded* instead of being passed off as normal answers. |
| AI layer down, `fail_closed` | The `503` is reported as a designed outcome — no answer was invented. |
| `502` from the proxy | *"Gateway unreachable"*. Only a JSON body is treated as something the API said. |
| `401` from the gateway | Straight back to the sign-in gate — a stale session should not render half a console of empty tables. |

## Verified

All eight panes were opened in Chrome against the live stack and read one by one.
`tsc -b` is clean under `strict` and `noUncheckedIndexedAccess`.

Against a Kubernetes deployment. Class A placed a two-line order for the GOLD account and
returned CONFIRMED at 240.94 — subtotal 247.88, tier discount −24.79, tax 17.85, with the
5 % volume discount applied to the twelve-unit line and not to the single-unit one;
advancing it three times reached SHIPPED, after which Cancel was correctly refused and
reservation 42 read back COMMITTED with its fifteen-minute window intact. Class B answered
in ~3.3 s sync and, on the queued path, acknowledged in 65 ms and delivered in 4.6 s. A
fifty-unit quote returned the 10 % step of the ladder.

The material ledger was then exercised at `ERP_DEPTH=full`: a 561 posted document
4900000001 and moved the position to 10.000, landing in segment `1000/0001/shelf-a1` as
UNRESTRICTED; reversing it produced 4900000002, returned the projection to zero, and left
**both** documents on the record with neither offering a further reversal. A recount
against a book of 10.000 EA with 7.000 counted booked a −3.000 variance as its own
difference document and moved the segment to 7.000. On the cold chain a batch was created,
a probe reading recorded against it, and the assessment reported
`NONE · 0.00 of 60.00 °C·min used` — the budget beside the verdict, not the verdict alone.

Worth noting what the run *before* that one showed, because it is the failure mode the
panes are written for: against images that predated Phase 5, the ledger and cold-chain
panes reported the endpoints as absent while the flat movement history — which predates
Phase 5 — still listed seventy movements for the same SKU. The two models fail
independently, and the console said which one was missing rather than showing an empty
table for both.

Nine defects were found by looking at it rather than by reasoning about it. First, the
four from the original pass:

- **nginx cached the gateway's container IP for the life of the worker**, so any
  `docker compose up -d api-gateway` left the console answering `502` until the UI was
  restarted too. It now re-resolves per request through Docker's DNS. Verified by moving
  the gateway from `.24` to `.27` without touching the UI container.
- **A `502` rendered nginx's HTML error page into the sign-in gate**, markup and all,
  because any non-JSON error body was used verbatim as the message.
- **A deep link or a reload signed the operator out.** Effects run child-before-parent,
  so panes fired their first request before the auth provider had handed the token to the
  transport; the `401` that came back triggered a sign-out. The token is now seeded
  synchronously in the state initialiser.
- **A password manager filling the credential left the Sign in button disabled**, because
  autofill does not always produce an event a controlled React input can see. Submission
  is now gated by `required` rather than by component state.

And five from the pass that added the remaining panes:

- **Every async assist request answered "Polling abandoned" before the worker could
  reply.** The poll loop is guarded by a ref set when the pane unmounts, so it stops
  asking once the operator has navigated away. StrictMode mounts, unmounts and remounts
  every component in development — the guard latched on that throwaway unmount and was
  never cleared, so Architecture B was dead on arrival in `npm run dev`. It is now
  cleared on mount as well as set on unmount. The submit had always worked; only the
  waiting was broken, which is why it looked like a backend fault.
- **The movement history was sorted into the opposite of what its own subtitle claimed.**
  inventory-service answers `findBySkuOrderByAtDesc` — already newest-first — and the
  pane reversed it again.
- **`Cancel` was offered on a shipped order.** `isCancellable()` refuses from SHIPPED
  onward; the console only disabled it at DELIVERED and CANCELLED, so the last button an
  operator could reach on a shipped order was one that could only fail. Advance now names
  its own destination (`Advance → PICKING`) for the same reason.
- **A SKU with hundreds of movements pushed the rest of the page off screen** and left a
  column of nothing beside a short grid. Long grids scroll their own body now, which also
  gives the sticky header something to stick to.
- **Collapsing the nav rail clipped the labels rather than hiding them**, which was
  survivable with six flat items and not with three group headings sliced down the middle.
