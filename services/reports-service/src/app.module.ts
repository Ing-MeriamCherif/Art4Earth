import { Module } from '@nestjs/common';
import { KafkaService } from './kafka.service';
import { MongoService } from './mongo.service';
import { ReportsController } from './reports.controller';

@Module({
  controllers: [ReportsController],
  providers: [MongoService, KafkaService],
})
export class AppModule {}
