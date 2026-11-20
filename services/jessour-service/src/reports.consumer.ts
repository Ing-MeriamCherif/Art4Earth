import { Injectable, Logger, OnApplicationBootstrap, OnModuleDestroy } from '@nestjs/common';
import { Consumer, Kafka, logLevel } from 'kafkajs';
import { DetectionReviewed, ReportCreated, TOPICS } from './contracts';
import { JessourRepository } from './jessour.repository';

/**
 * Consumes field reports (report counter) and client reviews of live detections (approved / rejected
 * counters), both published by reports-service.
 */
@Injectable()
export class ReportsConsumer implements OnApplicationBootstrap, OnModuleDestroy {
  private readonly log = new Logger(ReportsConsumer.name);
  private consumer?: Consumer;
  private stopped = false;
  connected = false;

  constructor(private readonly repo: JessourRepository) {}

  onApplicationBootstrap() {
    // Never block the HTTP API on Kafka: connect in the background, retry forever.
    void this.connectLoop();
  }

  private async connectLoop() {
    const kafka = new Kafka({
      clientId: 'jessour-service',
      brokers: (process.env.KAFKA_BROKERS ?? 'localhost:9092').split(','),
      logLevel: logLevel.WARN,
      retry: { retries: 8 },
    });
    for (let attempt = 1; !this.stopped; attempt++) {
      try {
        this.consumer = kafka.consumer({ groupId: 'jessour-service' });
        this.consumer.on(this.consumer.events.CRASH, (e) => {
          this.connected = false;
          this.log.warn(`consumer crashed: ${e.payload.error.message}`);
        });
        await this.consumer.connect();
        await this.consumer.subscribe({ topics: [TOPICS.reportCreated, TOPICS.detectionReviewed], fromBeginning: true });
        await this.consumer.run({
          eachMessage: async ({ topic, message }) => {
            if (!message.value) return;
            if (topic === TOPICS.detectionReviewed) {
              const ev = JSON.parse(message.value.toString()) as DetectionReviewed;
              let known = 0;
              for (const i of ev.items) if (await this.repo.applyReview(i.lat, i.lon, i.decision)) known++;
              this.log.log(`review of ${ev.jobId}: ${known} catalogued dike(s) updated, ${ev.items.length - known} not in the catalogue`);
              return;
            }
            const ev = JSON.parse(message.value.toString()) as ReportCreated;
            await this.repo.applyReport(ev.jessrId, {
              reportId: ev.reportId, observedCondition: ev.observedCondition, note: ev.note,
              author: ev.author, createdAt: ev.createdAt,
            });
            this.log.log(`report ${ev.reportId} applied to ${ev.jessrId}`);
          },
        });
        this.connected = true;
        this.log.log(`consuming ${TOPICS.reportCreated}, ${TOPICS.detectionReviewed}`);
        return;
      } catch (e) {
        this.connected = false;
        this.log.warn(`kafka not ready (${(e as Error).message}), retry in 5 s (attempt ${attempt})`);
        await this.consumer?.disconnect().catch(() => undefined);
        await new Promise((r) => setTimeout(r, 5000));
      }
    }
  }

  async onModuleDestroy() {
    this.stopped = true;
    await this.consumer?.disconnect().catch(() => undefined);
  }
}
