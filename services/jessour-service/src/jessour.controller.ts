import { BadRequestException, Controller, Get, NotFoundException, Param, Query } from '@nestjs/common';
import { Condition, CONDITIONS } from './contracts';
import { DbService } from './db.service';
import { JessourRepository } from './jessour.repository';
import { ReportsConsumer } from './reports.consumer';

function num(v: string | undefined, def: number, min: number, max: number, name: string) {
  if (v === undefined || v === '') return def;
  const n = Number(v);
  if (!Number.isFinite(n) || n < min || n > max) throw new BadRequestException(`${name} must be a number in [${min}, ${max}]`);
  return n;
}

function conditions(v: string | undefined): Condition[] | null {
  if (!v) return null;
  const list = v.split(',').map((s) => s.trim()) as Condition[];
  const bad = list.filter((c) => !CONDITIONS.includes(c));
  if (bad.length) throw new BadRequestException(`unknown condition(s): ${bad.join(', ')}`);
  return list;
}

function bbox(v: string | undefined): [number, number, number, number] | null {
  if (!v) return null;
  const p = v.split(',').map(Number);
  if (p.length !== 4 || p.some((x) => !Number.isFinite(x))) throw new BadRequestException('bbox = west,south,east,north');
  return p as [number, number, number, number];
}

@Controller()
export class JessourController {
  constructor(
    private readonly repo: JessourRepository,
    private readonly db: DbService,
    private readonly consumer: ReportsConsumer,
  ) {}

  @Get('health')
  health() {
    return { service: 'jessour-service', status: this.db.ready ? 'ok' : 'starting', db: this.db.ready, kafka: this.consumer.connected };
  }

  @Get('jessour')
  list(@Query('minConf') minConf?: string, @Query('condition') condition?: string,
       @Query('bbox') box?: string, @Query('limit') limit?: string) {
    return this.repo.list({
      minConf: num(minConf, 0.08, 0, 1, 'minConf'),
      conditions: conditions(condition),
      bbox: bbox(box),
      limit: num(limit, 5000, 1, 10000, 'limit'),
    });
  }

  @Get('jessour/:id')
  async get(@Param('id') id: string) {
    if (!/^J\d{4,6}$/.test(id)) throw new BadRequestException('id looks like J0001');
    const row = await this.repo.get(id);
    if (!row) throw new NotFoundException(`jessr ${id} not found`);
    return row;
  }

  @Get('stats')
  stats(@Query('minConf') minConf?: string) {
    return this.repo.stats(num(minConf, 0.08, 0, 1, 'minConf'));
  }

  @Get('top')
  top(@Query('limit') limit?: string, @Query('minConf') minConf?: string, @Query('condition') condition?: string) {
    return this.repo.top(num(minConf, 0.08, 0, 1, 'minConf'), num(limit, 10, 1, 100, 'limit'), conditions(condition));
  }

  @Get('circuit')
  circuit(@Query('minConf') minConf?: string, @Query('stops') stops?: string) {
    return this.repo.circuit(num(minConf, 0.15, 0, 1, 'minConf'), num(stops, 8, 2, 15, 'stops'));
  }
}
