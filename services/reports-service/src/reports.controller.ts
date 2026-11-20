import {
  BadRequestException, Body, ConflictException, Controller, Get, HttpCode, NotFoundException, Param, Post, Query,
  ServiceUnavailableException,
} from '@nestjs/common';
import { randomUUID } from 'crypto';
import { Condition, CONDITIONS, DetectionReviewed, ReportCreated, ReviewDecision, ZoneSignals } from './contracts';
import type { Actor, AnalysisDoc } from './mongo.service';
import { KafkaService } from './kafka.service';
import { MongoService } from './mongo.service';

const JOB = /^[0-9a-f-]{36}$/;
const STATUS_FR: Record<string, string> = { awaiting_approval: 'en attente de décision', rejected: 'refusée', approved: 'approuvée', queued: 'en file', done: 'détectée', scored: 'à valider', reviewed: 'validée', failed: 'en échec' };

/** The gateway passes the signed-in user. Analyses are publicly readable, so only id and display name are kept. */
const actor = (a: unknown): Actor | undefined => {
  const o = a as Partial<Actor> | undefined;
  return o?.id ? { id: clean(o.id, 64), name: clean(o.name, 80) } : undefined;
};
const out = ({ _id, ...d }: AnalysisDoc) => ({ id: _id, ...d });
const clean = (s: unknown, max: number) => (typeof s === 'string' ? s.replace(/[\u0000-\u001f]/g, ' ').trim().slice(0, max) : '');

@Controller()
export class ReportsController {
  constructor(private readonly mongo: MongoService, private readonly kafka: KafkaService) {}

  @Get('health')
  health() {
    const ok = this.mongo.ready && this.kafka.producerReady;
    return { service: 'reports-service', status: ok ? 'ok' : 'degraded', mongo: this.mongo.ready,
             kafkaProducer: this.kafka.producerReady, kafkaConsumer: this.kafka.consumerReady };
  }

  @Post('reports')
  @HttpCode(201)
  async create(@Body() body: Record<string, unknown>) {
    const jessrId = clean(body?.jessrId, 12);
    const observedCondition = clean(body?.observedCondition, 12) as Condition;
    const note = clean(body?.note, 1000);
    const author = clean(body?.author, 80) || 'anonyme';
    if (!/^J\d{4,6}$/.test(jessrId)) throw new BadRequestException('jessrId looks like J0001');
    if (!CONDITIONS.includes(observedCondition)) throw new BadRequestException(`observedCondition in ${CONDITIONS.join(', ')}`);
    const doc = { _id: randomUUID(), jessrId, observedCondition, note, author, createdAt: new Date() };
    await this.mongo.reports.insertOne(doc);
    const ev: ReportCreated = { reportId: doc._id, jessrId, observedCondition, note, author, createdAt: doc.createdAt.toISOString() };
    try {
      await this.kafka.publishReport(ev);
    } catch {
      // Saved in MongoDB; the catalogue counter will lag until Kafka is back.
      throw new ServiceUnavailableException('report saved but the event bus is unavailable');
    }
    return { id: doc._id, ...ev };
  }

  @Get('reports')
  async list(@Query('jessrId') jessrId?: string, @Query('limit') limit?: string) {
    const n = Math.min(Math.max(Number(limit ?? 20) || 20, 1), 100);
    const filter = jessrId ? { jessrId: clean(jessrId, 12) } : {};
    const docs = await this.mongo.reports.find(filter).sort({ createdAt: -1 }).limit(n).toArray();
    return docs.map(({ _id, ...d }) => ({ id: _id, ...d }));
  }

  // ---------------------------------------------------------------- live analyses (called by the api-gateway)

  /** Step 2: store the zone and the supervisor's signals; the client must approve before any detection. */
  @Post('analyses')
  @HttpCode(201)
  async createAnalysis(@Body() body: { zoneSignals?: ZoneSignals; conf?: number; budgetTnd?: unknown; by?: unknown }) {
    const zs = body?.zoneSignals;
    const conf = Number(body?.conf);
    if (!zs?.zone || !Array.isArray(zs.zone.bbox) || !zs.verdict) throw new BadRequestException('zoneSignals required');
    if (!Number.isFinite(conf) || conf < 0.01 || conf > 0.95) throw new BadRequestException('Seuil de confiance entre 0,01 et 0,95.');
    const budgetTnd = body?.budgetTnd == null ? null : Number(body.budgetTnd);
    if (budgetTnd !== null && (!Number.isFinite(budgetTnd) || budgetTnd <= 0)) throw new BadRequestException('Le budget doit être un montant positif en dinars.');
    const doc: AnalysisDoc = { _id: randomUUID(), status: 'awaiting_approval', zone: zs.zone, zoneSignals: zs, conf, budgetTnd, createdAt: new Date(),
      createdBy: actor(body?.by) };
    await this.mongo.analyses.insertOne(doc);
    return out(doc);
  }

  /** Step 3: the client's go / no-go on the zone. Approving is refused when the supervisor said no_go. */
  @Post('analyses/:id/decision')
  async decide(@Param('id') id: string, @Body() body: { decision?: string; by?: unknown }) {
    if (!JOB.test(id)) throw new BadRequestException('Identifiant d’analyse invalide.');
    const decision = body?.decision;
    if (decision !== 'approve' && decision !== 'reject') throw new BadRequestException('Décision attendue : « approve » ou « reject ».');
    const doc = await this.mongo.analyses.findOne({ _id: id });
    if (!doc) throw new NotFoundException('Analyse introuvable.');
    if (decision === 'approve' && doc.zoneSignals?.verdict === 'no_go') {
      throw new ConflictException('Le superviseur a refusé cette zone (hors couverture des données).');
    }
    // "approved" is accepted again so a failed Kafka publish can be retried by the gateway.
    const from = decision === 'approve' ? ['awaiting_approval', 'approved'] : ['awaiting_approval'];
    const res = await this.mongo.analyses.findOneAndUpdate(
      { _id: id, status: { $in: from as AnalysisDoc['status'][] } },
      { $set: { status: decision === 'approve' ? 'approved' : 'rejected', decidedAt: new Date(), decidedBy: actor(body?.by) } },
      { returnDocument: 'after' },
    );
    if (!res) throw new ConflictException(`Cette analyse est déjà ${STATUS_FR[doc.status] ?? doc.status}.`);
    return out(res);
  }

  /** Step 6: approve or reject each scored dike; approved and rejected dikes go to the catalogue as events. */
  @Post('analyses/:id/review')
  async review(@Param('id') id: string, @Body() body: { decisions?: { index?: unknown; decision?: unknown }[]; by?: unknown }) {
    if (!JOB.test(id)) throw new BadRequestException('Identifiant d’analyse invalide.');
    const doc = await this.mongo.analyses.findOne({ _id: id });
    if (!doc) throw new NotFoundException('Analyse introuvable.');
    if (doc.status !== 'scored' && doc.status !== 'reviewed') throw new ConflictException(`Analyse ${STATUS_FR[doc.status] ?? doc.status} : les digues ne sont pas encore notées.`);
    const dikes = doc.dikes ?? [];
    const list = Array.isArray(body?.decisions) ? body.decisions : [];
    const review: { index: number; decision: ReviewDecision }[] = [];
    for (const d of list) {
      const index = Number(d?.index);
      if (!Number.isInteger(index) || index < 0 || index >= dikes.length) throw new BadRequestException(`Digue inconnue : index ${d?.index}.`);
      if (d?.decision !== 'approve' && d?.decision !== 'reject') throw new BadRequestException('Décision attendue : « approve » ou « reject ».');
      if (!review.some((r) => r.index === index)) review.push({ index, decision: d.decision });
    }
    if (!review.length) throw new BadRequestException('Indiquez au moins une décision.');
    const reviewedAt = new Date();
    await this.mongo.analyses.updateOne({ _id: id }, { $set: { status: 'reviewed', review, reviewedAt, reviewedBy: actor(body?.by) } });
    const ev: DetectionReviewed = {
      jobId: id, reviewedAt: reviewedAt.toISOString(),
      items: review.map((r) => {
        const k = dikes[r.index];
        return { index: r.index, decision: r.decision, catalogueId: k.catalogueId, lat: k.lat, lon: k.lon, confidence: k.confidence };
      }),
    };
    try {
      await this.kafka.publishReview(ev);
    } catch {
      throw new ServiceUnavailableException('Validation enregistrée, mais le bus d’événements est indisponible.');
    }
    return { id, status: 'reviewed', approved: review.filter((r) => r.decision === 'approve').length,
             rejected: review.filter((r) => r.decision === 'reject').length };
  }

  @Get('analyses')
  async analyses(@Query('limit') limit?: string) {
    const n = Math.min(Math.max(Number(limit ?? 10) || 10, 1), 50);
    const docs = await this.mongo.analyses
      .find({}, { projection: { detections: 0, dikes: 0, 'zoneSignals.signals': 0, 'zoneSignals.rainSeries': 0 } })
      .sort({ createdAt: -1 }).limit(n).toArray();
    return docs.map(out);
  }

  @Get('analyses/:id')
  async analysis(@Param('id') id: string) {
    if (!JOB.test(id)) throw new BadRequestException('Identifiant d’analyse invalide.');
    const doc = await this.mongo.analyses.findOne({ _id: id });
    if (!doc) throw new NotFoundException('Analyse introuvable.');
    return out(doc);
  }
}
