import { Injectable, Logger, OnModuleDestroy, OnModuleInit } from '@nestjs/common';
import { Collection, Db, MongoClient } from 'mongodb';
import { AnalysisStatus, BudgetPlan, DikeSignals, ReviewDecision, SignalsCompleted, Zone, ZoneSignals } from './contracts';

export interface ReportDoc {
  _id: string;
  jessrId: string;
  observedCondition: string;
  note: string;
  author: string;
  createdAt: Date;
}

export interface Actor {
  id: string;
  name: string;
}

/** One live analysis, from the zone signals to the client's review (status order in contracts.ts). */
export interface AnalysisDoc {
  _id: string;
  status: AnalysisStatus;
  zone?: Zone;
  zoneSignals?: ZoneSignals;
  conf?: number;
  /** restoration budget entered by the client, Tunisian dinars */
  budgetTnd?: number | null;
  budget?: BudgetPlan | null;
  createdAt?: Date;
  decidedAt?: Date;
  completedAt?: Date;
  scoredAt?: Date;
  reviewedAt?: Date;
  detections?: unknown[];
  dikes?: DikeSignals[];
  summary?: SignalsCompleted['summary'];
  review?: { index: number; decision: ReviewDecision }[];
  /** signed-in user who created / decided / reviewed (set by the api-gateway from the session) */
  createdBy?: Actor;
  decidedBy?: Actor;
  reviewedBy?: Actor;
  width?: number;
  height?: number;
  model?: string;
  imagery?: string;
  inferenceMs?: number;
  error?: string;
}

@Injectable()
export class MongoService implements OnModuleInit, OnModuleDestroy {
  private readonly log = new Logger(MongoService.name);
  private readonly client = new MongoClient(process.env.MONGO_URL ?? 'mongodb://localhost:27017', {
    serverSelectionTimeoutMS: 5000,
  });
  private db!: Db;
  ready = false;

  get reports(): Collection<ReportDoc> {
    return this.db.collection<ReportDoc>('reports');
  }

  get analyses(): Collection<AnalysisDoc> {
    return this.db.collection<AnalysisDoc>('analyses');
  }

  async onModuleInit() {
    for (let attempt = 1; ; attempt++) {
      try {
        await this.client.connect();
        this.db = this.client.db(process.env.MONGO_DB ?? 'memoire');
        await this.reports.createIndex({ jessrId: 1, createdAt: -1 });
        await this.analyses.createIndex({ createdAt: -1 });
        this.ready = true;
        this.log.log('connected to MongoDB');
        return;
      } catch (e) {
        if (attempt >= 30) throw e;
        this.log.warn(`MongoDB not ready (${(e as Error).message}), retry ${attempt}/30`);
        await new Promise((r) => setTimeout(r, 2000));
      }
    }
  }

  async onModuleDestroy() {
    await this.client.close();
  }
}
