# Mémoire de l'eau · ذاكرة الماء

AI that finds the **jessour** (ancestral dry-stone dikes) of Beni Khedache on satellite imagery, judges their condition
and ranks which ones to restore first. Hackathon Art4Earth 2026, Université de Tunis.

A jessr is a stone wall built across a desert wadi: it holds back rainwater and soil, and a small cultivated terrace
(olive, fig) grows behind it. Many are crumbling. We don't restore them ourselves: we give CRDAs, NGOs, funders and
farmers the map of where restoration pays off most.

**Contents**
[How it works](#how-it-works) ·
[Monorepo](#monorepo) ·
[Architecture](#architecture) ·
[Live analysis: the supervised flow](#live-analysis-the-supervised-flow) ·
[Security](#security) ·
[Accounts and sessions](#accounts-and-sessions) ·
[Services](#services) ·
[Kafka topics](#kafka-topics) ·
[HTTP API](#http-api) ·
[Batch pipelines](#batch-pipelines) ·
[Run](#run) ·
[Model quality](#model-quality-5-fold-cross-validation-43-tiles-159-dikes) ·
[Known limits](#known-limits) ·
[Data and licences](#data-and-licences)

## How it works

Two AI models, one watching the other:

| | Vision model | Supervisor ("signaux") |
|---|---|---|
| Question | *Where* are the dikes? | Is this zone, and each dike, *worth* it? |
| Method | YOLOv8n fine-tuned on 159 hand-checked dikes, run as ONNX | Rainfall series, water balance, vegetation trend, climate projections, abandonment-risk model, cost and gain |
| Input | Satellite image (Esri, ~0.5 m/pixel) | Position of a zone or a dike |
| Output | Boxes + confidence | Signals, a verdict (go / caution / no-go), a recommended action and its economics |
| Code | [vision-model/](vision-model/) (training) · [services/vision-service/](services/vision-service/) (runtime) | [signaux/](signaux/) (batch pipeline) · [services/signaux-service/](services/signaux-service/) (runtime) |

The detector alone is not reliable enough to act on: about **59 %** of its detections are real dikes (see the
[trust report](signaux/outputs/qc/trust_report.csv)). So the app never acts on a detection without a person in the loop:
the supervisor gives its signals, the client decides.

## Monorepo

```
vision-model/          detection model + data pipeline (YOLOv8, NDVI, DEM, scoring), see plan.md
signaux/               supervisor batch pipeline: water, rain trend, vegetation, risk, 2030 outlook, action, gain
                       (19 Python steps, run_all.sh, its own README.md and DECISIONS.md)
packages/contracts/    Kafka topics + event types shared by every service (single source of truth)
services/
  api-gateway/         NestJS  :4000  single entry point, rate limit, publishes analysis jobs
  jessour-service/     NestJS  :4001  catalogue in PostgreSQL: map, detail, stats, Top 10, circuit, review counters
  reports-service/     NestJS  :4002  field reports + live analyses (zone signals, detections, review) in MongoDB
  vision-service/      FastAPI :8000  YOLOv8n as ONNX (OpenCV DNN, no PyTorch), fetches zone imagery, Kafka worker
  signaux-service/     FastAPI :8001  supervisor: zone signals before detection, dike signals after (Kafka worker)
  auth-service/        NestJS  :4003  user accounts and sessions in PostgreSQL (scrypt, hashed session tokens)
frontend/              Next.js :3000  scroll story, map, Top 10, Mémoire, circuit, live analysis, method
infra/                 docker-compose, Kafka topics, Node runtime image, build script
```

## Architecture

```
                                         ┌──HTTP──► jessour-service :4001 ──► PostgreSQL   (catalogue)
browser ──► frontend :3000 ──(/api)──► api-gateway :4000 ──HTTP──► reports-service :4002 ──► MongoDB    (reports, analyses)
                                         ├──HTTP──► vision-service  :8000  (crops, art, model card)
                                         ├──HTTP──► signaux-service :8001  (zone signals, trust report)
                                         └──HTTP──► auth-service    :4003 ──► PostgreSQL   (users, sessions)

Kafka (event bus)
  jessour.analysis.requested   api-gateway      ──► vision-service (detect)        + reports-service (status)
  jessour.analysis.completed   vision-service   ──► signaux-service (score dikes)  + reports-service (store)
  jessour.signals.completed    signaux-service  ──► reports-service (store, status "scored")
  jessour.detection.reviewed   reports-service  ──► jessour-service (approved / rejected counters)
  jessour.report.created       reports-service  ──► jessour-service (field report counter)

Read-only data mounts
  vision-model/outputs/  ──► jessour-service (jessour_scored.geojson = the catalogue), vision-service (crops)
  signaux/               ──► signaux-service (scored dikes, rain series, outlook, trust report, config.yaml)
```

Design rules:

* **The browser only talks to the frontend.** `frontend/app/api/[...path]/route.ts` proxies an allow-list of paths to
  the gateway; internal URLs never reach the client.
* **HTTP when someone is waiting, Kafka for the rest.** Zone signals answer in milliseconds, so they are a direct call.
  Detection (image download + YOLO) and scoring are asynchronous; the frontend polls `GET /api/analyses/:id`.
* **One producer per topic.** Topic names and payloads live in [packages/contracts/src/index.ts](packages/contracts/src/index.ts);
  each NestJS service and the frontend copy it at build time (`prebuild` script).
* **Events are idempotent and order-safe.** reports-service only moves a job forward from the statuses it can come
  from, so a late or replayed event never moves it backwards.
* **Small footprint.** No PyTorch, no geo stack at runtime: the heavy work is done once by the batch pipelines.
  Every container has a hard memory limit (the whole stack fits in ~1 GB).

## Live analysis: the supervised flow

Page `/analyser`. The client chooses **where**; the supervisor says **whether it is worth it**; the client decides at
two gates: once for the zone, once for each dike.

```
 ① Pick a zone          client clicks the map or types latitude / longitude (one model tile ≈ 320 × 320 m),
                         optionally a restoration budget in Tunisian dinars (TND)
        │  POST /api/analyses {lat, lon, conf, budgetTnd?}
        ▼
 ② Zone signals         gateway ──HTTP──► signaux-service GET /zone
                         coverage · known dikes · rain + trend · water today · 2030 outlook ·
                         vegetation trend · terrain · detector reliability   ──►  verdict go / caution / no_go
                         stored by reports-service, status awaiting_approval
        │  GATE 1: client approves or refuses   POST /api/analyses/:id/decision
        │          (no_go cannot be approved: enforced server-side by reports-service)
        ▼
 ③ Detection            gateway ──Kafka analysis.requested──► vision-service
                         downloads the zone's Esri tiles, stitches one 640 × 640 image, runs YOLOv8n,
                         converts each pixel box to lat/lon + dike length       ──Kafka analysis.completed──►
        ▼
 ④ Dike signals         signaux-service: each detection is matched to the dike the batch pipeline already
                         scored (within 30 m): condition, water years out of 10 (today / 2030), abandonment risk,
                         recommended action, cost, yearly gain, payback.
                         A dike the pipeline never saw gets values estimated from up to 8 neighbours within
                         500 m, and is flagged as such.
                         With a budget: the plan = the set of works (repair / restore / rebuild) with the highest
                         total yearly gain that fits in it (exact 0/1 knapsack, costs rounded up so it never
                         exceeds the budget); each dike gets inBudget.               ──Kafka signals.completed──►
        │  GATE 2: client marks each dike "c'est une digue" / "pas une digue"   POST /api/analyses/:id/review
        ▼
 ⑤ Feedback             reports-service ──Kafka detection.reviewed──► jessour-service increments
                         client_approved / client_rejected on the catalogued dike at that position.
                         Rejected detections are labels for retraining YOLO.
```

**Analysis statuses** (MongoDB `analyses` collection):

```
awaiting_approval ──approve──► approved ──► queued ──► done ──► scored ──review──► reviewed
        └──refuse──► rejected                       └──► failed (imagery or model error)
```

**Zone verdict rules** ([services/signaux-service/app/signals.py](services/signaux-service/app/signals.py)):

| Verdict | When |
|---|---|
| `no_go` | zone outside the data coverage (Beni Khedache bbox 10.14–10.25° E, 33.20–33.29° N): no signal can be trusted |
| `caution` | no known dike in the zone, or the neighbours' water is reliable fewer than 4 years in 10 |
| `go` | otherwise |

Live detections line up with the catalogue: on three test zones, matched detections fell 0–5 m from their catalogued
dike, because the batch pipeline ran the same model on the same imagery.

## Security

Defence in depth: a request reaches data only by passing every layer.

| Layer | What | Where |
|---|---|---|
| 1. One door | Only the frontend publishes a port (**3000**). Gateway, services, Kafka, PostgreSQL and MongoDB have no host port | `infra/docker-compose.yml` |
| 2. Network segmentation | `edge` network: frontend + gateway. `backend` network: gateway + services + Kafka + databases. The frontend container cannot even resolve a database or a service name | `networks:` in compose |
| 3. Service-to-service token | Every internal HTTP call carries `x-internal-token` (`INTERNAL_TOKEN`, 48 random characters). Each service compares it in constant time and answers 401 otherwise; only `/health` is exempt (Docker healthchecks). Without a configured token a service refuses everything (fails closed) | `services/*/src/internal-auth.ts`, `internal_only` in the FastAPI services |
| 4. User sessions | Writing (analyses) requires a signed-in user: httpOnly session cookie checked by auth-service | [Accounts and sessions](#accounts-and-sessions) |
| 5. Database credentials | PostgreSQL: random password, `scram-sha-256` for every network connection. MongoDB: `--auth`, root user with a random password | `infra/.env` |

All secrets live in **`infra/.env`** (git-ignored, mode 600; template `infra/.env.example`). Compose refuses to start
when `INTERNAL_TOKEN`, `POSTGRES_PASSWORD`, `MONGO_USER` or `MONGO_PASSWORD` is missing. The token is read only by
server code (frontend route handler and server components, gateway, services), never shipped to the browser.

Debugging without published ports: `docker exec -it memoire-gateway sh`, `docker compose -f infra/docker-compose.yml logs -f <service>`,
or `docker exec -it memoire-postgres psql -U memoire` (inside the container, local connections are trusted by the image).

## Accounts and sessions

Reading is public (story, map, Top 10, circuit, method). **Launching, approving and reviewing an analysis requires a
signed-in user**, and the analysis records who created, approved and reviewed it (id and display name only).

```
browser ── POST /api/auth/login {email, password} ──► frontend proxy ──► api-gateway ──► auth-service
                                                                            │  scrypt check, new session
        ◄── Set-Cookie: memoire_session=<token>; HttpOnly; SameSite=Lax ────┘
later:  cookie ──► api-gateway ── GET /auth/session (x-session-token) ──► auth-service ──► user or 401
```

| Topic | Choice |
|---|---|
| Storage | PostgreSQL tables `users` (unique lower-case email, role `admin` / `analyst`) and `sessions` |
| Passwords | scrypt (N = 32768, r = 8, p = 1, 16-byte salt), Node `crypto`, no extra dependency; parameters stored with the hash |
| Sessions | 32 random bytes, sent only as an `httpOnly` cookie; the database keeps only its SHA-256; 7-day expiry; logout deletes it |
| Cookie | `HttpOnly` (page scripts cannot read it), `SameSite=Lax` (not sent on cross-site POSTs), `Secure` when `COOKIE_SECURE=true` (set it behind HTTPS) |
| Brute force | 5 failures per email or 30 per IP lock that key for 5 minutes (HTTP 429); unknown emails cost the same time as wrong passwords and get the same message |
| Sign-up | `/connexion` → "Créer un compte": name, email, password + confirmation. Always creates an `analyst` (a `role` sent by the client is ignored); the user is signed in right away. Password: 10–128 characters, letters and digits, must not contain the name or the email, no trivial sequences (checked on the server, mirrored live in the form). Same email in another case → 409. At most 5 sign-ups per IP per hour (429) |
| Admin account | Created at start-up from `infra/.env` (git-ignored, template in `infra/.env.example`), never overwritten afterwards; admins cannot be created from the web |

To create the first account on a new machine: `cp infra/.env.example infra/.env`, set `AUTH_SEED_EMAIL` and a
`AUTH_SEED_PASSWORD` of at least 12 characters, then `docker compose -f infra/docker-compose.yml up -d auth-service`.

## Services

| Service | Stack | Port (internal; only 3000 is published) | Owns | Reads | Memory limit |
|---|---|---|---|---|---|
| frontend | Next.js 16, React 19, Tailwind 4, Leaflet | 3000 | pages, `/api` proxy | gateway | 256 MB |
| api-gateway | NestJS 12, kafkajs | 4000 | rate limit (30 POST/min/IP), security headers, `analysis.requested` | all services | 192 MB |
| jessour-service | NestJS, PostgreSQL 16 | 4001 | catalogue table `jessour`, review counters | `vision-model/outputs/jessour_scored.geojson` | 256 MB |
| reports-service | NestJS, MongoDB 7 | 4002 | `reports`, `analyses` collections | Kafka | 192 MB |
| vision-service | FastAPI, OpenCV DNN (ONNX) | 8000 | detection, zone imagery | Esri tiles, `vision-model/outputs/crops` | 640 MB |
| signaux-service | FastAPI, pure Python | 8001 | zone and dike signals | `signaux/` outputs | 256 MB |
| auth-service | NestJS, PostgreSQL 16 | 4003 | `users`, `sessions` tables | `infra/.env` (seed account) | 192 MB |
| kafka · postgres · mongo | Apache Kafka 3.9 (KRaft) · Postgres 16 · Mongo 7 | 9092 · 5432 · 27017 | | | 512 · 192 · 384 MB |

The catalogue is loaded at start-up from `vision-model/outputs/jessour_scored.geojson` (mounted read-only) and reloaded
only when that file changes (SHA-256 kept in the `meta` table).

## Kafka topics

Created by `infra/kafka/create-topics.sh` (auto-creation is off), 3 partitions, 3-day retention, 2 MB max message.

| Topic | Producer | Consumers | Payload (`packages/contracts`) |
|---|---|---|---|
| `jessour.analysis.requested` | api-gateway | vision-service, reports-service | `AnalysisRequested` {jobId, zone, conf} |
| `jessour.analysis.completed` | vision-service | signaux-service, reports-service | `AnalysisCompleted` {detections with lat/lon, boxLonLat, lengthM} |
| `jessour.signals.completed` | signaux-service | reports-service | `SignalsCompleted` {dikes: `DikeSignals`[], summary} |
| `jessour.detection.reviewed` | reports-service | jessour-service | `DetectionReviewed` {items: index, decision, lat, lon} |
| `jessour.report.created` | reports-service | jessour-service | `ReportCreated` |

## HTTP API

Everything goes through `http://localhost:3000/api` (frontend proxy → gateway). The gateway itself is not published.

| Method | Path | What |
|---|---|---|
| GET | `/health` | status of every service + Kafka |
| GET | `/jessour?minConf&condition&bbox&limit` | map points |
| GET | `/jessour/:id` | one jessr (all fields, incl. `client_approved` / `client_rejected`) |
| GET | `/stats?minConf` · `/top` · `/circuit` | catalogue figures, Top 10, tourist circuit |
| GET · POST | `/reports` | field reports |
| GET | `/crops/:id` · `/art/:name` · `/model` | dike crop, NDVI art layer, model card |
| GET | `/trust` | supervisor trust report (green / orange / red per check) |
| POST | `/auth/register` `{name, email, password}` | create an analyst account and sign it in (cookie) |
| POST | `/auth/login` `{email, password}` | sign in: sets the session cookie |
| POST | `/auth/logout` | sign out: deletes the session |
| GET | `/auth/me` | `{user}` or `{user: null}` |
| POST | `/analyses` `{lat, lon, conf?, budgetTnd?}` 🔒 | **①②** create an analysis: zone signals + verdict (budget in Tunisian dinars, optional) |
| POST | `/analyses/:id/decision` `{decision: approve\|reject}` 🔒 | **gate 1**; approve publishes the detection job |
| GET | `/analyses/:id` · `/analyses?limit` | poll one analysis · recent analyses |
| POST | `/analyses/:id/review` `{decisions: [{index, decision}]}` 🔒 | **gate 2**: approve / reject each dike |

🔒 = requires the session cookie (401 otherwise).

Example (`-c` / `-b` keep the session cookie between calls):

```bash
curl -s -c jar -XPOST localhost:3000/api/auth/login -H 'content-type: application/json' -d '{"email":"admin@memoire.local","password":"…"}'
curl -s -b jar -XPOST localhost:3000/api/analyses -H 'content-type: application/json' -d '{"lat":33.2526,"lon":10.1953}' | jq '.zoneSignals.verdict, .id'
curl -s -b jar -XPOST localhost:3000/api/analyses/<id>/decision -H 'content-type: application/json' -d '{"decision":"approve"}'
curl -s localhost:3000/api/analyses/<id> | jq '.status, .summary'
```

## Batch pipelines

The runtime services only read what these produce. Rerun them when the data or the model change.

| Pipeline | Command | Output read by the app |
|---|---|---|
| Vision ([plan.md](plan.md)) | `vision-model/pipeline/*.py`, training on Kaggle (`vision-model/kaggle/`) | `vision-model/outputs/jessour_scored.geojson`, `crops/`, `best.onnx` (via `services/vision-service/tools/export_onnx.py`) |
| Signaux ([signaux/README.md](signaux/README.md)) | `cd signaux && ./run_all.sh` (Google Earth Engine or open-data fallbacks) | `signaux/outputs/jessour_scored.geojson`, `outlook_zone.csv`, `qc/trust_report.csv`, `data/processed/rain_*.csv` |

Signaux starts from the vision model's detections (`vision-model/outputs/detections.geojson`) and adds, per dike:
P50 / P80 runoff and reliability (years out of 10), rainfall trend since 1991, vegetation condition from Sentinel-2,
abandonment risk (random forest, spatial CV AUC 0.84), CMIP6 outlook to 2030, recommended action
(`repair_now`, `restore`, `maintain`, `rebuild`, `alternative`), cost (WOCAT, TND) and yearly gain in olive oil.
Every assumption is logged in [signaux/DECISIONS.md](signaux/DECISIONS.md).

## Run

```bash
bash infra/scripts/build.sh                        # host builds + images, one at a time (checks free RAM)
bash infra/scripts/build.sh signaux-service        # or rebuild a single service
cp infra/.env.example infra/.env                   # first time: fill in every secret (openssl rand -hex 24)
docker compose -f infra/docker-compose.yml up -d   # 11 containers, ~1.1 GB RAM in total
open http://localhost:3000
```

Images are built from host artifacts (npm and uv caches), so a build needs no registry download. The Node runtime
image is assembled from images already on the machine (`infra/docker/node-runtime.Dockerfile`). The build script
refuses to start a heavy step when less than 4 GB of RAM is available.

After adding a Kafka topic, rerun the topic job: `docker compose -f infra/docker-compose.yml up kafka-init`.

vision-service needs internet access at runtime: it downloads the zone's Esri tiles for each approved analysis.

Regenerable artifacts (git-ignored): `services/vision-service/model/*.onnx` (`tools/export_onnx.py`),
`static/art/*.png` (`tools/make_art.py`), `.deps/`, `dist/`, `.next/`.

## Model quality (5-fold cross-validation, 43 tiles, 159 dikes)

| Question | Precision | Recall |
|---|---|---|
| Does this 320 × 320 m tile contain jessour? | 100 % | 96 % |
| Dike found (box touches it, ±5 m), conf 0.08 | 61 % | 64 % |
| Dike found, conf 0.13 | 75 % | 42 % |

The ONNX/OpenCV runtime gives exactly the same boxes as PyTorch (100/100 on 6 test tiles).

## Known limits

* **Two catalogues.** The map, Top 10 and circuit still read the vision pipeline's scoring
  (`vision-model/outputs/jessour_scored.geojson`, 2,896 dikes). The supervisor reads the signaux scoring
  (`signaux/outputs/jessour_scored.geojson`, 2,869 dikes after de-duplication). Both number their dikes `J0001…`
  but **the ids do not refer to the same dikes**, so reviews are matched to the catalogue by position (30 m), never by id.
  Next step: make the signaux file the single catalogue.
* **Coverage.** Signals exist only for the Beni Khedache bbox. Outside it the supervisor answers `no_go`.
* **New dikes are estimates.** A detection with no catalogued dike within 30 m has no condition of its own (no
  Sentinel-2 extraction at runtime); water and gain come from its neighbours and are flagged.
* **Review counters reset** when the catalogue file changes (the table is reloaded), like the field-report counter.
* **Esri imagery** is for the non-commercial demo only.
* **Kafka has no authentication of its own** (PLAINTEXT listener). It is reachable only on the `backend` network,
  where every member is one of our containers; next step for a shared host: SASL/SCRAM listeners + ACLs per topic.
* **No TLS inside Docker.** Internal traffic stays on the Docker bridge; serve port 3000 behind an HTTPS reverse proxy
  and set `COOKIE_SECURE=true` before exposing the app beyond localhost.
* **Field reports** (`POST /api/reports`) are still anonymous; only analyses require an account.

## Data and licences

Esri World Imagery (non-commercial demo use only) · Copernicus Sentinel-2 (2018, 2026) · Copernicus DEM GLO-30 ·
CHIRPS v2/v3 · NASA NEX-GDDP-CMIP6 · WOCAT (jessour cost record) · © OpenStreetMap contributors (ODbL).
