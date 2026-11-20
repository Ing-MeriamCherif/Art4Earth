/**
 * Shared contracts between the Mémoire de l'eau microservices.
 * Source of truth: packages/contracts/src/index.ts. Each service copies it to
 * src/contracts.ts at build time (see the "prebuild" script of each service).
 *
 * Live analysis flow (see README.md, "Live analysis"):
 *   1. client picks a zone          POST /api/analyses {lat, lon, budgetTnd?}  gateway -> signaux-service /zone (HTTP)
 *   2. zone signals + verdict        stored as status "awaiting_approval" in reports-service
 *   3. client approves               POST /api/analyses/:id/decision    gateway -> Kafka analysis.requested
 *   4. vision-service fetches the satellite image of the zone, runs YOLO -> analysis.completed
 *   5. signaux-service scores each detected dike                      -> signals.completed
 *   6. client approves / rejects each dike  POST /api/analyses/:id/review  -> detection.reviewed
 */

/** Kafka topics. One producer each, any number of consumer groups. */
export const TOPICS = {
  /** api-gateway -> vision-service (+ reports-service). An approved zone to analyse. */
  analysisRequested: 'jessour.analysis.requested',
  /** vision-service -> reports-service, signaux-service. Detections of a finished job. */
  analysisCompleted: 'jessour.analysis.completed',
  /** signaux-service -> reports-service. Signals for every detected dike of a job. */
  signalsCompleted: 'jessour.signals.completed',
  /** reports-service -> jessour-service. The client's approve / reject decision per dike. */
  detectionReviewed: 'jessour.detection.reviewed',
  /** reports-service -> jessour-service. A field report on a jessr. */
  reportCreated: 'jessour.report.created',
} as const;

export type Condition = 'working' | 'degrading' | 'abandoned' | 'unknown';
export const CONDITIONS: Condition[] = ['working', 'degrading', 'abandoned', 'unknown'];

// ------------------------------------------------------------------ zone and supervisor signals

/** A square zone on the ground (one model tile: 640 px at zoom 18, about 320 m). */
export interface Zone {
  lat: number;
  lon: number;
  /** [west, south, east, north], WGS84 */
  bbox: [number, number, number, number];
  sizeM: number;
}

export type SignalStatus = 'good' | 'warn' | 'bad' | 'info';
export type Verdict = 'go' | 'caution' | 'no_go';

export interface Signal {
  key: string;
  label: string;
  value: string;
  status: SignalStatus;
  detail: string;
}

/** Answer of signaux-service POST /zone: the supervisor's view of a zone before any detection. */
export interface ZoneSignals {
  zone: Zone;
  covered: boolean;
  verdict: Verdict;
  reasons: string[];
  signals: Signal[];
  /** Mean yearly rain of the zone's CHIRPS cell, hydrological years (Sep-Aug). */
  rainSeries: { year: number; mm: number }[];
  knownJessour: number;
  source: string;
}

// ------------------------------------------------------------------ detection

/** Restoration budget the client entered (Tunisian dinars), or null when none. */
export type Budget = number | null;

export interface AnalysisRequested {
  jobId: string;
  createdAt: string;
  zone: Zone;
  conf: number;
  budgetTnd: Budget;
}

export interface Detection {
  /** pixels in the analysed image */
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  confidence: number;
  /** georeferenced by vision-service from the zone (WGS84) */
  lat: number;
  lon: number;
  boxLonLat: [number, number][];
  lengthM: number;
}

export interface AnalysisCompleted {
  jobId: string;
  status: 'done' | 'failed';
  zone: Zone;
  detections: Detection[];
  width: number;
  height: number;
  model: string;
  inferenceMs: number;
  imagery: string;
  /** passed through from AnalysisRequested so signaux-service can plan the budget */
  budgetTnd: Budget;
  error?: string;
  completedAt: string;
}

// ------------------------------------------------------------------ per-dike signals and review

export type Action = 'repair_now' | 'restore' | 'maintain' | 'rebuild' | 'alternative' | 'field_check';

export interface DikeSignals {
  index: number;
  lat: number;
  lon: number;
  confidence: number;
  lengthM: number;
  /** catalogue = same dike as a jessr scored by the signaux pipeline; estimated = new dike, values from neighbours */
  basis: 'catalogue' | 'estimated';
  /** id in the signaux pipeline (signaux/outputs), NOT the app catalogue id: dikes are matched by position */
  catalogueId: string | null;
  distanceM: number | null;
  condition: Condition;
  yearsOutOf10: number | null;
  yearsOutOf10In2030: number | null;
  runoffP80M3: number | null;
  abandonRiskPct: number | null;
  action: Action;
  actionReason: string;
  costTnd: number | null;
  gainNetTndYear: number | null;
  paybackYears: number | null;
  sentence: string;
  /** warnings for the reviewer (low confidence, no neighbour, ...) */
  flags: string[];
  /** chosen by the budget plan (null when no budget was given) */
  inBudget: boolean | null;
}

/** Best use of the budget: the set of works with the highest total yearly gain that fits in it (exact 0/1 knapsack). */
export interface BudgetPlan {
  budgetTnd: number;
  selected: number[];
  costTnd: number;
  gainTndYear: number;
  leftTnd: number;
  /** works the zone needs in total (all dikes worth restoring), to show what the budget leaves out */
  neededTnd: number;
}

export interface SignalsCompleted {
  jobId: string;
  dikes: DikeSignals[];
  summary: { total: number; matched: number; estimated: number; worthRestoring: number };
  budget: BudgetPlan | null;
  completedAt: string;
}

export type ReviewDecision = 'approve' | 'reject';

export interface DetectionReviewed {
  jobId: string;
  reviewedAt: string;
  items: { index: number; decision: ReviewDecision; catalogueId: string | null; lat: number; lon: number; confidence: number }[];
}

export type AnalysisStatus =
  | 'awaiting_approval' | 'rejected' | 'approved' | 'queued' | 'done' | 'scored' | 'reviewed' | 'failed';

// ------------------------------------------------------------------ accounts (auth-service)

export type Role = 'admin' | 'analyst';

/** A signed-in user, as returned by GET /api/auth/me. Never contains the password hash. */
export interface AuthUser {
  id: string;
  email: string;
  name: string;
  role: Role;
}

// ------------------------------------------------------------------ field reports and catalogue

export interface ReportCreated {
  reportId: string;
  jessrId: string;
  observedCondition: Condition;
  note: string;
  author: string;
  createdAt: string;
}

/** Light map feature returned by GET /jessour. */
export interface JessrPoint {
  id: string;
  lat: number;
  lon: number;
  condition: Condition;
  confidence: number;
  priority: number;
  rank: number;
  recoverable_m3: number;
}
