import { Module } from '@nestjs/common';
import { DbService } from './db.service';
import { JessourController } from './jessour.controller';
import { JessourRepository } from './jessour.repository';
import { ReportsConsumer } from './reports.consumer';

@Module({
  controllers: [JessourController],
  providers: [DbService, JessourRepository, ReportsConsumer],
})
export class AppModule {}
