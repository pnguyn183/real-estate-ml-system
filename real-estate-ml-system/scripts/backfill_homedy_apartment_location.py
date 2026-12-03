"""One-time repair: Homedy apartment listings crawled before 03/12/2026 have no location.

Why: on apartment pages Homedy's breadcrumb category link is ``/ban-can-ho-chung-cu``
while the province/district links are ``/ban-can-ho-<place>``. The scraper only
trusted links starting with the category path, so every apartment kept
``province_slug=None`` and was excluded downstream (``missing_province_slug``).
``scraper/homedy_scraper.py`` now maps that category to its location stem.

This script repairs the records already in ``listings_raw``: it reads the
district and province names from the end of the page's own address line
(the same names the breadcrumb shows, e.g. ``..., Phường 10 , Quận 6 , TP Hồ Chí Minh``),
rebuilds the canonical record with the unchanged ``make_record`` and publishes it to
the raw Kafka topic. The normal processor then re-validates it and upserts by URL,
so price-anomaly grouping, review status and training eligibility are recomputed the
usual way. Flags the processor does not set (e.g. duplicate content) are kept.

Fail-closed: a province name is accepted only if Homedy's own breadcrumbs already use
it on other listings, and the district must start with Quận/Huyện/Thị xã/Thành phố.
Records that do not match are reported and left unchanged. Dry run by default.

    python scripts/backfill_homedy_apartment_location.py            # report only
    python scripts/backfill_homedy_apartment_location.py --publish  # send to Kafka
"""
from __future__ import annotations

import argparse
from collections import Counter
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from processing.source_contract import make_record  # noqa: E402
from scraper.homedy_scraper import _slug  # noqa: E402

LOCATION_SOURCE = "address_text_backfill_2026-12-03"
DISTRICT = re.compile(r"((?:Quận|Huyện|Thị xã|Thành phố)\s+[^,\-]+?)\s*-?\s*$")


def location_from_address(address: str | None) -> tuple[str, str] | None:
    """(district, province) names from the tail of a Homedy address line, else None."""
    parts = [part.strip() for part in (address or "").split(",")]
    if len(parts) < 2 or not parts[-1]:
        return None
    match = DISTRICT.search(parts[-2])
    if not match:
        return None
    return match.group(1).strip(), parts[-1]


def repaired_record(raw: dict, known_provinces: set[str]) -> tuple[dict | None, str]:
    data = dict(raw.get("raw_data") or {})
    if data.get("province_slug"):
        return None, "already_has_province"
    found = location_from_address(data.get("address"))
    if not found:
        return None, "address_without_district_province"
    district, province = found
    if _slug(province) not in known_provinces:
        return None, "province_not_seen_in_homedy_breadcrumbs"
    data.update(province=province, province_slug=_slug(province),
                district=district, district_slug=_slug(district),
                address_version="source_address_text", location_source=LOCATION_SOURCE)
    return make_record("homedy", data["url"], data), "repaired"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--publish", action="store_true", help="publish repaired records to the raw topic")
    parser.add_argument("--topic", default=os.environ.get("KAFKA_RAW_TOPIC", "real_estate_raw"))
    args = parser.parse_args(argv)

    from pymongo import MongoClient

    db = MongoClient(os.environ.get("MONGO_URI", "mongodb://localhost:27017/"))[os.environ.get("MONGO_DB", "real_estate_db")]
    known = {slug for slug in db.listings_raw.distinct("raw_data.province_slug", {"source": "homedy"}) if slug}
    query = {"source": "homedy", "property_type": "apartment", "raw_data.province_slug": None}
    outcomes, repaired = Counter(), []
    for raw in db.listings_raw.find(query, {"_id": 0}):
        record, outcome = repaired_record(raw, known)
        outcomes[outcome] += 1
        if record:
            repaired.append(record)
        else:
            print(f"skip {outcome}: {raw.get('url')} | {raw.get('address')}")
    print(dict(outcomes))
    print(Counter((record["province_slug"], record["district_slug"]) for record in repaired).most_common(12))
    if not args.publish:
        print("dry run: nothing published")
        return 0

    from confluent_kafka import Producer
    from scraper.kafka_producer import publish_event
    import time

    producer = Producer({"bootstrap.servers": os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
                         "client.id": "homedy-apartment-location-backfill"})
    for record in repaired:
        publish_event(producer, args.topic, record["url"], dict(record, pipeline_sent_at=time.time()), 30)
    print(f"published {len(repaired)} records to {args.topic}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
