import {
  BadRequestException, Body, Controller, Get, HttpCode, Param, Post, Query, Req, ServiceUnavailableException,
} from '@nestjs/common';
import type { Request } from 'express';
import { AnalysisRequested, AuthUser, Zone, ZoneSignals } from './contracts';
import { KafkaProducer } from './kafka.producer';
import { Sessions } from './session';
import { Upstream } from './upstream';

/** Who did it, stored with the analysis (id and display name only: analyses are publicly readable). */
const by = (u: AuthUser) => ({ id: u.id, name: u.name });

const JOB = /^[0-9a-f-]{36}$/;

interface AnalysisView {
  id: string;
  status: string;
  zone: Zone;
  conf: number;
  budgetTnd: number | null;
  createdAt: string;
  zoneSignals: ZoneSignals;
}

/**
 * Live analysis, supervised by signaux-service (README.md, "Live analysis"):
 *   POST /analyses                {lat, lon, conf?, budgetTnd?}  zone signals + verdict, status awaiting_approval
 *   POST /analyses/:id/decision   {decision}              approve -> Kafka analysis.requested (vision-service)
 *   GET  /analyses/:id                                    poll: queued -> done -> scored
 *   POST /analyses/:id/review     {decisions: [...]}      approve / reject each dike
 * No detection runs before the client approves, and the gateway is the only producer of analysis.requested.
 * The three POSTs require a signed-in user (session cookie); reading analyses stays public.
 */
@Controller('analyses')
export class AnalysesController {
  constructor(private readonly kafka: KafkaProducer, private readonly up: Upstream, private readonly sessions: Sessions) {}

  @Post()
  @HttpCode(201)
  async create(@Body() body: { lat?: unknown; lon?: unknown; conf?: unknown; budgetTnd?: unknown }, @Req() req: Request) {
    const user = await this.sessions.require(req);
    const lat = Number(body?.lat), lon = Number(body?.lon);
    if (!Number.isFinite(lat) || lat < -85 || lat > 85 || !Number.isFinite(lon) || lon < -180 || lon > 180) {
      throw new BadRequestException('Coordonnées invalides : latitude entre -85 et 85, longitude entre -180 et 180.');
    }
    const conf = body?.conf === undefined ? 0.08 : Number(body.conf);
    if (!Number.isFinite(conf) || conf < 0.01 || conf > 0.95) throw new BadRequestException('Seuil de confiance entre 0,01 et 0,95.');
    // optional restoration budget, in Tunisian dinars
    const raw = body?.budgetTnd;
    const budgetTnd = raw === undefined || raw === null || raw === '' ? null : Number(raw);
    if (budgetTnd !== null && (!Number.isFinite(budgetTnd) || budgetTnd <= 0 || budgetTnd > 100_000_000)) {
      throw new BadRequestException('Budget invalide : un montant en dinars entre 1 et 100 000 000.');
    }
    const zoneSignals = await this.up.json<ZoneSignals>('signaux', '/zone', { query: { lat, lon, budget: budgetTnd ?? undefined } });
    return this.up.json('reports', '/analyses', { method: 'POST', body: { zoneSignals, conf, budgetTnd, by: by(user) } });
  }

  @Post(':id/decision')
  async decide(@Param('id') id: string, @Body() body: { decision?: unknown }, @Req() req: Request) {
    if (!JOB.test(id)) throw new BadRequestException('Identifiant d’analyse invalide.');
    const user = await this.sessions.require(req);
    const decision = body?.decision;
    if (decision !== 'approve' && decision !== 'reject') throw new BadRequestException('Décision attendue : « approve » ou « reject ».');
    if (decision === 'approve' && !this.kafka.ready) throw new ServiceUnavailableException('Bus d’événements pas encore prêt, réessayez dans quelques secondes.');
    // reports-service enforces the gate: refuses approve on a no_go zone or a job already past approval.
    const job = await this.up.json<AnalysisView>('reports', `/analyses/${id}/decision`, { method: 'POST', body: { decision, by: by(user) } });
    if (decision === 'approve') {
      const ev: AnalysisRequested = { jobId: id, createdAt: new Date().toISOString(), zone: job.zone, conf: job.conf, budgetTnd: job.budgetTnd ?? null };
      try {
        await this.kafka.requestAnalysis(ev);
      } catch {
        // The job stays "approved": approving again re-publishes it.
        throw new ServiceUnavailableException('Approuvée, mais le bus d’événements est indisponible : approuvez à nouveau.');
      }
      return { ...job, poll: `/api/analyses/${id}` };
    }
    return job;
  }

  @Post(':id/review')
  async review(@Param('id') id: string, @Body() body: { decisions?: unknown }, @Req() req: Request) {
    if (!JOB.test(id)) throw new BadRequestException('Identifiant d’analyse invalide.');
    const user = await this.sessions.require(req);
    return this.up.json('reports', `/analyses/${id}/review`, { method: 'POST', body: { decisions: body?.decisions, by: by(user) } });
  }

  @Get()
  list(@Query('limit') limit?: string) {
    return this.up.json('reports', '/analyses', { query: { limit } });
  }

  @Get(':id')
  get(@Param('id') id: string) {
    if (!JOB.test(id)) throw new BadRequestException('Identifiant d’analyse invalide.');
    return this.up.json('reports', `/analyses/${id}`);
  }
}
