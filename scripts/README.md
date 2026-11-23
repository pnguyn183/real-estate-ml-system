# Optional pipeline runtime scripts

These helpers select `docker-compose.yml`. Run the HomeNest Streamlit UI/API
with `python run_local.py` or the separate `compose.yaml`; see [DOCKER.md](../docs/DOCKER.md).

The scripts are thin entrypoints around the services described in
[docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).

| Script | Behavior |
| --- | --- |
| `auto_scrape.py` | Run initial scraper once, sleep, then run periodic scraper forever |
| `auto_train.py` | Check candidates, train when the threshold is met, retry and repeat forever |
| `health_check.py` | Probe API/Prometheus/Grafana/processor/trainer plus MongoDB |
| `start_all.sh` | Bash wrapper that exports local defaults, runs Compose and restarts scraper |
| `stop_all.sh` | Runs `docker compose -f docker-compose.yml down` |
| `init_kafka_cluster.sh` | One-shot Compose provisioner for seven application topics, each 3 partitions / RF3 / minimum ISR2 |
| `verify_agent_pipeline.py` | Bounded Kafka/Mongo smoke with an injected simulated LLM transport; not a live external API test |
| `seed_homenest_demo.py` | Create, verify or reset the isolated synthetic HomeNest demo dataset |
| `migrate_administrative_addresses.py` | Back up and classify addresses in an isolated demo JSON store; never infer a ward from a legacy name |

## Commands

```bash

## Address catalog and demo migration

Listing edits that submit a selected current province and ward preserve the
previous address as legacy data and mark the new address as user-confirmed.
Records without valid current catalog codes remain unresolved and are not used
as canonical ward matches.

The migration utility is restricted to the isolated `runtime/homenest_demo`
store. It preserves the original address, price and coordinates, creates a
SHA-256-audited backup on apply, and supports exact-byte rollback:

```powershell
.\.venv\Scripts\python.exe scripts\migrate_administrative_addresses.py --dry-run --data-dir runtime\homenest_demo
.\.venv\Scripts\python.exe scripts\migrate_administrative_addresses.py --apply --data-dir runtime\homenest_demo
.\.venv\Scripts\python.exe scripts\migrate_administrative_addresses.py --rollback <RUN_ID> --data-dir runtime\homenest_demo
```

Exit code `2` from dry-run means records still need manual confirmation; it is
not a completed normalization. Do not apply this utility to production or
MongoDB/Kafka. No authoritative old-to-new ward crosswalk is bundled, so
unverified legacy records must remain unresolved until a user or admin selects
the current address.bash
bash scripts/start_all.sh
python scripts/health_check.py
bash scripts/stop_all.sh
```

The shell helpers are intended for Bash environments. Initialize `.env` with
`python run_local.py --init-env` first; this creates unique pipeline API and
Grafana credentials. `start_all.sh` sets
`MIN_RECORDS_FOR_TRAINING=30`, so it deliberately overrides the direct Compose
default of 3,000 for a small local run. On Windows, use `docker compose -f docker-compose.yml up -d`
and `docker compose -f docker-compose.yml down` directly.

## Compose defaults

The canonical defaults are in `docker-compose.yml`: periodic scraper and train
checks every 1,800 seconds; initial scraper limit 10 and max 1 page per source; and
trainer minimum 3,000 model candidates. Override with `.env` or exported
variables before `docker compose -f docker-compose.yml up`. The checked-in `.env.example` and
`start_all.sh` use 30 candidates for small local runs, which overrides 3,000
when applied.

Common variables:

```bash
KAFKA_BOOTSTRAP_SERVERS=localhost:9092,localhost:9093,localhost:9094
MONGO_URI=mongodb://localhost:27017/
MONGO_DB=real_estate_db
SCRAPE_LIMIT=300
SCRAPE_MAX_PAGES=5
SCRAPE_INTERVAL=1800
SCRAPE_TIMEOUT=300
TRAIN_INTERVAL=1800
TRAIN_RETRY_INTERVAL=60
MIN_RECORDS_FOR_TRAINING=3000
```

Inside Compose, Kafka is `kafka:29092,kafka2:29093,kafka3:29094` and MongoDB is
`mongodb:27017`. `kafka-init` provisions seven application topics with three
partitions, RF3 and minimum ISR2 before `scraper`, agents or any processor worker starts. The
`processor`, `processor-2` and `processor-3` services share the
`real_estate_training_pipeline` group and subscribe to raw, stress raw and AI
results (nine partitions total). The optional AI worker separately consumes
`real_estate_ai_input` in `real_estate_ai_extraction` and publishes results for
the Processors; it does not directly write training features. Both agents are
disabled by default. Synthetic data uses `real_estate_stress_db` and is excluded
again by primary Mongo/model/JSON training and export filters.

See [the runtime runbook](../docs/RUNBOOK.md#optional-ai-and-stress-verification)
for the smoke test's strict idle-queue prerequisites and cleanup/flag restore.
It leaves tagged test documents in the stress database for inspection, never
calls a live LLM and must not be reported as successful live scraping.

## Logs

```bash
docker compose -f docker-compose.yml logs -f scraper
docker compose -f docker-compose.yml logs -f processor
docker compose -f docker-compose.yml logs -f processor-2 processor-3
docker compose -f docker-compose.yml logs -f trainer
```
