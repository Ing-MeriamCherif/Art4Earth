import { Injectable, Logger, OnApplicationBootstrap, OnModuleDestroy } from '@nestjs/common';
import { CompressionTypes, Kafka, logLevel, Producer } from 'kafkajs';
import { AnalysisRequested, TOPICS } from './contracts';

@Injectable()
export class KafkaProducer implements OnApplicationBootstrap, OnModuleDestroy {
  private readonly log = new Logger(KafkaProducer.name);
  private readonly producer: Producer = new Kafka({
    clientId: 'api-gateway',
    brokers: (process.env.KAFKA_BROKERS ?? 'localhost:9092').split(','),
    logLevel: logLevel.WARN,
    retry: { retries: 8 },
  }).producer({ allowAutoTopicCreation: false, idempotent: true, maxInFlightRequests: 1 });
  private stopped = false;
  ready = false;

  onApplicationBootstrap() {
    void (async () => {
      for (let attempt = 1; !this.stopped; attempt++) {
        try {
          await this.producer.connect();
          this.ready = true;
          this.log.log('producer connected');
          return;
        } catch (e) {
          this.log.warn(`kafka not ready (${(e as Error).message}), retry ${attempt}`);
          await new Promise((r) => setTimeout(r, 5000));
        }
      }
    })();
  }

  async requestAnalysis(ev: AnalysisRequested) {
    await this.producer.send({
      topic: TOPICS.analysisRequested,
      compression: CompressionTypes.GZIP,
      messages: [{ key: ev.jobId, value: JSON.stringify(ev) }],
    });
  }

  async onModuleDestroy() {
    this.stopped = true;
    await this.producer.disconnect().catch(() => undefined);
  }
}
