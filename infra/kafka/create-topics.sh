#!/bin/bash
# Creates the Mémoire de l'eau topics (auto-creation is disabled on the broker).
# Names must match packages/contracts/src/index.ts (TOPICS).
set -euo pipefail
BS=kafka:9092
K=/opt/kafka/bin/kafka-topics.sh
for topic in jessour.analysis.requested jessour.analysis.completed jessour.signals.completed \
             jessour.detection.reviewed jessour.report.created; do
  $K --bootstrap-server "$BS" --create --if-not-exists --topic "$topic" \
     --partitions 3 --replication-factor 1 --config max.message.bytes=2097152 --config retention.ms=259200000
done
$K --bootstrap-server "$BS" --list
echo "topics ready"
