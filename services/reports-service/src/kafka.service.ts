import { Injectable, Logger, OnApplicationBootstrap, OnModuleDestroy } from '@nestjs/common';
import { Consumer, Kafka, logLevel, Producer } from 'kafkajs';
import { AnalysisCompleted, AnalysisRequested, DetectionReviewed, ReportCreated, SignalsCompleted, TOPICS } from './contracts';
import { MongoService } from './mongo.service';

/**
 * Producer: jessour.report.created, jessour.detection.reviewed.
 * Consumer (group reports-service): analysis.requested -> "queued", analysis.completed -> "done" (or "failed"),
 * signals.completed -> "scored". Each status change is guarded by the statuses it may come from, so a late or
 * replayed event never moves a job backwards (e.g. "done" arriving after "scored").
 */
@Injectable()
export class KafkaService implements OnApplicationBootstrap, OnModuleDestroy {
  private readonly log = new Logger(KafkaService.name);
  private readonly kafka = new Kafka({
    clientId: 'reports-service',
    brokers: (process.env.KAFKA_BROKERS ?? 'localhost:9092').split(','),
    logLevel: logLevel.WARN,
    retry: { retries: 8 },
  });
  private producer: Producer = this.kafka.producer({ allowAutoTopicCreation: false });
  private consumer?: Consumer;
  private stopped = false;
  producerReady = false;
  consumerReady = false;

  constructor(private readonly mongo: MongoService) {}

  onApplicationBootstrap() {
    void this.connectProducer();
    void this.connectConsumer();
  }

  private async connectProducer() {
    for (let attempt = 1; !this.stopped; attempt++) {
      try {
        await this.producer.connect();
        this.producerReady = true;
        this.log.log('producer connected');
        return;
      } catch (e) {
        this.log.warn(`producer: kafka not ready (${(e as Error).message}), retry ${attempt}`);
        await new Promise((r) => setTimeout(r, 5000));
      }
    }
  }

  private async connectConsumer() {
    for (let attempt = 1; !this.stopped; attempt++) {
      try {
        this.consumer = this.kafka.consumer({ groupId: 'reports-service', maxBytes: 4 * 1024 * 1024 });
        await this.consumer.connect();
        await this.consumer.subscribe({ topics: [TOPICS.analysisRequested, TOPICS.analysisCompleted, TOPICS.signalsCompleted], fromBeginning: true });
        await this.consumer.run({ eachMessage: async ({ topic, message }) => this.handle(topic, message.value) });
        this.consumerReady = true;
        this.log.log('consumer running');
        return;
      } catch (e) {
        this.consumerReady = false;
        this.log.warn(`consumer: kafka not ready (${(e as Error).message}), retry ${attempt}`);
        await this.consumer?.disconnect().catch(() => undefined);
        await new Promise((r) => setTimeout(r, 5000));
      }
    }
  }

  private async handle(topic: string, value: Buffer | null) {
    if (!value) return;
    const a = this.mongo.analyses;
    if (topic === TOPICS.analysisRequested) {
      const ev = JSON.parse(value.toString()) as AnalysisRequested;
      await a.updateOne({ _id: ev.jobId, status: 'approved' }, { $set: { status: 'queued' } });
    } else if (topic === TOPICS.analysisCompleted) {
      const ev = JSON.parse(value.toString()) as AnalysisCompleted;
      await a.updateOne(
        { _id: ev.jobId },
        {
          $set: {
            detections: ev.detections, width: ev.width, height: ev.height, model: ev.model, imagery: ev.imagery,
            inferenceMs: ev.inferenceMs, error: ev.error, completedAt: new Date(ev.completedAt),
          },
        },
      );
      await a.updateOne({ _id: ev.jobId, status: { $in: ['approved', 'queued'] } }, { $set: { status: ev.status } });
      this.log.log(`analysis ${ev.jobId}: ${ev.status}, ${ev.detections.length} detection(s)`);
    } else if (topic === TOPICS.signalsCompleted) {
      const ev = JSON.parse(value.toString()) as SignalsCompleted;
      await a.updateOne(
        { _id: ev.jobId, status: { $in: ['approved', 'queued', 'done'] } },
        { $set: { status: 'scored', dikes: ev.dikes, summary: ev.summary, budget: ev.budget ?? null, scoredAt: new Date(ev.completedAt) } },
      );
      this.log.log(`analysis ${ev.jobId}: ${ev.summary.total} dike(s) scored`);
    }
  }

  async publishReport(ev: ReportCreated) {
    if (!this.producerReady) throw new Error('kafka producer not ready');
    await this.producer.send({ topic: TOPICS.reportCreated, messages: [{ key: ev.jessrId, value: JSON.stringify(ev) }] });
  }

  async publishReview(ev: DetectionReviewed) {
    if (!this.producerReady) throw new Error('kafka producer not ready');
    await this.producer.send({ topic: TOPICS.detectionReviewed, messages: [{ key: ev.jobId, value: JSON.stringify(ev) }] });
  }

  async onModuleDestroy() {
    this.stopped = true;
    await this.consumer?.disconnect().catch(() => undefined);
    await this.producer.disconnect().catch(() => undefined);
  }
}
