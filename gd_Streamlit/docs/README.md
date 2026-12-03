# Documentation index

HomeNest Streamlit setup and deployment are documented in [the root README](../README.md)
and [DOCKER.md](DOCKER.md), using `compose.yaml`. The documents below cover
the optional Kafka/MongoDB/ML stack selected with `-f docker-compose.yml`.

The implementation and current runtime are documented in
[`ARCHITECTURE.md`](ARCHITECTURE.md). It maps source/configuration for
the Compose topology, data flow, Kafka topics, storage, API, ML serving and
monitoring. Other documents are either operational guides, detailed references,
or product targets; target values are not reported as achieved runtime results.

## Start here

- [`GOVERNMENT_LAND_PRICE.md`](GOVERNMENT_LAND_PRICE.md) - HomeNest government land-price lookup, versioned official documents, customer/Admin UI, tests and incomplete appendix coverage.
- [`ADMIN_REVIEW_AGENT.md`](ADMIN_REVIEW_AGENT.md) - admin listing review, duplicate evidence, price/location checks and optional market sources.
- [`LISTING_INTEGRITY.md`](LISTING_INTEGRITY.md) - source-scoped duplicate review, Admin decisions, audit history and fail-closed training/export screening.
- [`GRAPH_TEST_DATABASE.md`](GRAPH_TEST_DATABASE.md) - isolated Neo4j dataset, graph schema and repeatable agent test scenarios.
- [`architecture/flow_diagram.md`](architecture/flow_diagram.md) - normal, AI fallback and synthetic-isolation visual flows.
- [`ARCHITECTURE.md`](ARCHITECTURE.md) - implementation/configuration map and technical details.
- [`PROJECT_GUIDE.md`](PROJECT_GUIDE.md) - repository map and component entry points.
- [`QUICK_REFERENCE.md`](QUICK_REFERENCE.md) - ports, endpoints, roles and common commands.
- [`RUNBOOK.md`](RUNBOOK.md) - local Compose startup, checks and recovery.
- [`PROJECT_STATUS.md`](PROJECT_STATUS.md) - current operational status and limitations.

## Implementation references

- [`SOURCE_MIGRATION.md`](SOURCE_MIGRATION.md) - three-source audit, current access, canonical v2 contract and migration tests.

- [`DATA_SCHEMA.md`](DATA_SCHEMA.md) - raw/normalized payloads, validation and MongoDB collections.
- [`AUTOMATION.md`](AUTOMATION.md) - scraper/trainer schedules and Compose automation.
- [`ERROR_HANDLING_STRATEGY.md`](ERROR_HANDLING_STRATEGY.md) - implemented failure handling and recovery notes.
- [`MONITORING_AND_ALERTING.md`](MONITORING_AND_ALERTING.md) - Prometheus scrape targets and Grafana alert rules.
- [`DASHBOARD.md`](DASHBOARD.md) - provisioned Grafana panels and queries.
- [`ML_PIPELINE_AUDIT.md`](ML_PIPELINE_AUDIT.md) - model features, training and leakage review.
- [`PRICE_ANOMALY_DETECTION.md`](PRICE_ANOMALY_DETECTION.md) - historical IQR anomaly detector and review metadata.

## Product and quality targets

- [`REQUIREMENTS.md`](REQUIREMENTS.md) - product requirements mapped to their current implementation status.
- [`ACCEPTANCE_CRITERIA.md`](ACCEPTANCE_CRITERIA.md) - executable quality checks and explicit target gates.
- [`METRICS_AND_SLA.md`](METRICS_AND_SLA.md) - exported metrics, alert thresholds and non-binding target values.

These three files preserve the intended product targets, but do not claim that
the current model or deployment has met them. See `PROJECT_STATUS.md` for the
latest observed values.

## Deployment and Streamlit UI

- [`DEPLOYMENT.md`](DEPLOYMENT.md) - optional Kafka/ML single-host Docker Compose deployment.
- [`PROJECT_GUIDE.md`](PROJECT_GUIDE.md) - Streamlit UI entrypoints and ML integration.
- [`../scripts/README.md`](../scripts/README.md) - helper scripts and their actual defaults.
- [`../monitoring/README.md`](../monitoring/README.md) - Prometheus/Grafana configuration.

## Current verification

The checked-in configuration runs a local, three-broker ZooKeeper-mode Compose
stack with three same-group Processor workers plus optional AI/stress agents
(18 Compose services). AI requests go through an external API and an AI-result
Kafka topic back to the Processors. Synthetic data is stored separately and
excluded again by every primary training path. The
repository does not contain a Spark cluster, physical lake layers, PostgreSQL,
Redis, Elasticsearch/ELK, Jaeger, Alertmanager or Kubernetes manifests.
GitHub Actions runs Python and Compose validation; deployment is manual.
Do not infer other components from older planning text.

Use `PROJECT_STATUS.md` for the dated verification evidence and environment
limitations; configuration alone does not prove a successful container build,
healthy Kafka cluster or a working external provider. Re-run the commands in
`RUNBOOK.md` after changing runtime code or configuration.
