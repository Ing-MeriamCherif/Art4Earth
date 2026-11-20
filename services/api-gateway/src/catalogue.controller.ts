import { BadRequestException, Body, Controller, Get, HttpCode, Param, Post, Query, Res } from '@nestjs/common';
import type { Response } from 'express';
import { KafkaProducer } from './kafka.producer';
import { Upstream } from './upstream';

const ID = /^J\d{4,6}$/;
const ART = /^[a-z0-9_]+\.(png|json)$/;

@Controller()
export class CatalogueController {
  constructor(private readonly up: Upstream, private readonly kafka: KafkaProducer) {}

  /** Aggregated health of every service + Kafka (used by Docker and the frontend status badge). */
  @Get('health')
  async health() {
    const services = await Promise.all((['jessour', 'reports', 'vision', 'signaux', 'auth'] as const).map((s) => this.up.health(s)));
    const ok = services.every((s) => s.up) && this.kafka.ready;
    return { service: 'api-gateway', status: ok ? 'ok' : 'degraded', kafka: this.kafka.ready, services };
  }

  @Get('jessour')
  list(@Query() q: Record<string, string>) {
    return this.up.json('jessour', '/jessour', { query: { minConf: q.minConf, condition: q.condition, bbox: q.bbox, limit: q.limit } });
  }

  @Get('jessour/:id')
  get(@Param('id') id: string) {
    if (!ID.test(id)) throw new BadRequestException('id looks like J0001');
    return this.up.json('jessour', `/jessour/${id}`);
  }

  @Get('stats')
  stats(@Query('minConf') minConf?: string) {
    return this.up.json('jessour', '/stats', { query: { minConf } });
  }

  @Get('top')
  top(@Query() q: Record<string, string>) {
    return this.up.json('jessour', '/top', { query: { limit: q.limit, minConf: q.minConf, condition: q.condition } });
  }

  @Get('circuit')
  circuit(@Query() q: Record<string, string>) {
    return this.up.json('jessour', '/circuit', { query: { minConf: q.minConf, stops: q.stops } });
  }

  @Get('reports')
  reports(@Query() q: Record<string, string>) {
    return this.up.json('reports', '/reports', { query: { jessrId: q.jessrId, limit: q.limit } });
  }

  @Post('reports')
  @HttpCode(201)
  createReport(@Body() body: unknown) {
    return this.up.json('reports', '/reports', { method: 'POST', body });
  }

  @Get('crops/:id')
  crop(@Param('id') id: string, @Res() res: Response) {
    const clean = id.replace(/\.jpg$/, '');
    if (!ID.test(clean)) throw new BadRequestException('id looks like J0001');
    return this.up.pipe('vision', `/crops/${clean}.jpg`, res);
  }

  @Get('art/:name')
  art(@Param('name') name: string, @Res() res: Response) {
    if (!ART.test(name)) throw new BadRequestException('unknown art layer');
    return this.up.pipe('vision', `/art/${name}`, res);
  }

  @Get('model')
  model() {
    return this.up.json('vision', '/model');
  }

  /** Trust report of the signaux pipeline (green / orange / red per check). */
  @Get('trust')
  trust() {
    return this.up.json('signaux', '/trust');
  }
}
