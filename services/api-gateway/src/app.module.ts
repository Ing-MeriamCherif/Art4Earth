import { Module } from '@nestjs/common';
import { AnalysesController } from './analyses.controller';
import { AuthController } from './auth.controller';
import { CatalogueController } from './catalogue.controller';
import { KafkaProducer } from './kafka.producer';
import { Sessions } from './session';
import { Upstream } from './upstream';

@Module({
  controllers: [CatalogueController, AnalysesController, AuthController],
  providers: [Upstream, KafkaProducer, Sessions],
})
export class AppModule {}
