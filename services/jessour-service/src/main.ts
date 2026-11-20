import 'reflect-metadata';
import { Logger } from '@nestjs/common';
import { NestFactory } from '@nestjs/core';
import { AppModule } from './app.module';
import { internalAuth } from './internal-auth';

async function bootstrap() {
  const app = await NestFactory.create(AppModule, { logger: ['log', 'warn', 'error'] });
  app.use(internalAuth('jessour-service')); // only callers holding INTERNAL_TOKEN (gateway / frontend server)
  app.enableShutdownHooks();
  const port = Number(process.env.PORT ?? 4001);
  await app.listen(port, '0.0.0.0');
  new Logger('jessour-service').log(`listening on :${port}`);
}
bootstrap();
