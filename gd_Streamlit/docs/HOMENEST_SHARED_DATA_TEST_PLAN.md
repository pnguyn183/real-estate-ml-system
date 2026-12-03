# HomeNest shared-data test plan

**Status:** design only; no seed, database write, reset, crawler, or training performed.  
**Purpose:** plan a single, related dataset for existing HomeNest User, Admin, valuation, agent and Graph flows.

## 1. Data boundary

Keep three classes separate and queryable:

1. **Real verified data:** provenance, usage rights, observation/effective time, verification actor and status are present. Only these records may qualify for REAL market evidence, subject to each engine's rules.
2. **Operational test records:** created through actual account, listing, review, valuation and customer services in an isolated test environment; tagged as test and excluded from production.
3. **Synthetic scenarios:** explicitly fictional edge cases; marked `is_synthetic=true`, `dataset_id`, generator/version and disclaimer. Never used as real market evidence, official government data, or model training.

No client parameter can enable DEMO mode. The server selects a test database and mode from deployment configuration plus a validated manifest. Test/demo and production credentials/database endpoints must be distinct.

## 2. Canonical IDs and relation rules

Use immutable canonical IDs for `user_id`, `listing_id`, `listing_version_id`, `property_id`, `location_id`, `price_observation_id`, `valuation_id`, `agent_run_id`, `report_id`, `admin_action_id`, `government_document_id`, `government_row_id`, `duplicate_case_id`, `media_id`.

During migration preserve current integer listing ID and account identities in an explicit unique crosswalk:

```text
AuthIdentity(issuer, subject) -> User(user_id)
LegacyListing(source, old_id) -> Listing(listing_id)
```

All service writes derive `owner_user_id` from the authenticated principal. Graph IDs are the canonical IDs, not generated per page or per fixture. A Graph edge is a projection/reference, not a second independent listing record.

`Listing` is an advertisement/version. `Property` is a physical-identity hypothesis/entity. Multiple listings may describe a property only after explicit evidence; duplicate detection starts as candidate-only. A shared building, project, street, address text, coordinates, contact or area alone does not prove same property.

## 3. Initial dataset sizing and distribution

The suggested first operational test pack is **about 200–300 listings**, not a claim of national market coverage or statistically reliable valuation.

| Cohort | Suggested count | Purpose |
|---|---:|---|
| Public sale apartments | 60–80 | Several small same-location/project cohorts for median, filtering and comparisons |
| Public sale houses/townhouses | 40–60 | House type, area and location variations |
| Public land listings | 25–35 | Land-only versus whole-property scope checks |
| Public rentals | 25–35 | Separate monthly/yearly/daily rent cohorts; never mix with sale |
| Private moderation queue | 20–30 | pending, changes requested, rejected; private to owner/Admin |
| Edit/resubmission cases | 10–15 | older/new version, stale report invalidation |
| Duplicate/conflict scenarios | 10–20 | exact/near duplicate, different units, same building, same contact, conflicting price |
| Insufficient-data cases | 10–20 | sparse local cohort, missing price/area, unknown status, stale/invalid source |

Counts are overlapping scenario labels where appropriate; do not sum overlapping categories as distinct listings. Tests should use carefully designed independent cohorts, not randomly distribute all records over the country.

For any valuation test that expects a numeric result, choose the engine-specific cohort rule first and attach exact sample Listing/PriceObservation IDs. Basic estimator currently matches exact normalized location + property type + sale status and uses valid public real asking prices; it does not select by area band. Publication review's market policy has its own minimum independent sample rule. Test both separately. The dataset must include insufficient-data cases, and no global listing count can guarantee coverage for every ward/type.

## 4. Core records to seed through actual services

| Record | Minimum fields | Links / constraints | Create through |
|---|---|---|---|
| User | canonical ID, auth identity, profile, role, active/verified state | unique identity; role server-owned | account/auth service; never write password directly |
| Listing + version | ID, owner, type, transaction, amount/unit, area/basis, address, timestamps, publication state, provenance | owner ID from principal; new version on material edit | listing/publication service |
| Property candidate | canonical ID if identified, identity state, source/evidence | listing-version relation is candidate until verified | property/identity workflow |
| Location | official code, hierarchy, version/effective dates, name/aliases | parent relation; no free-text primary key | validated geography catalog |
| AgentRun/report | agent/schema version, input listing/version/fingerprint, status/time, evidence IDs | report binds to immutable input version | actual agent service or deterministic test adapter |
| Admin action | actor, action, reason, timestamp, expected fingerprint | Admin auth, append-only history | actual moderation service |
| Valuation | owner, mode, method, subject snapshot, status, samples and source versions | owner-private history; no fake numeric result for insufficient data | valuation service |
| Price reference | kind, amount/basis, source ID/URL, observed/effective times, independence, verification | government vs market separate; synthetic tagged | Admin reference service |
| Government document/row | document version/hash, official source, row, location codes, effective dates and verification | staged until all confirmations; never fake verified | government price service |
| Favorite/saved search/notification | owner, listing/search IDs, timestamps/read state | composite uniqueness; owner checks | Customer Portal APIs |
| Integrity/duplicate case | source snapshot, input fingerprint, pair/listing IDs, evidence, status | candidate vs Admin-confirmed distinct | integrity service |
| Media/contact/report | owner, target IDs, status, privacy metadata | server-side access checks | existing service; avoid real personal data in fixtures |

Use harmless reserved test identities and synthetic contacts/URLs. Do not seed real phone numbers, real private addresses, copied user records, or unlicensed listing data.

## 5. Shared scenarios

### A — Listing approval and favorite

1. Create User A and User B through auth service; resolve stable `user_id`.
2. User A creates Listing A through listing submission service. Check owner, new version, private visibility and pending state.
3. Let publication review agent run against explicitly tagged test references; persist input version/fingerprint and report through the actual service.
4. Admin A reviews report and decides using the existing authenticated admin service. Never write `published` directly from a User request.
5. Verify the decision, history, status and Graph projection all reference the same listing/version/user IDs.
6. User B searches for the published listing and saves a favorite; verify only B sees the favorite, and a private/pending listing is not in search.

### B — Valuation

1. Define the exact subject (type, location code/text, transaction, area/basis).
2. Prepare at least the intended method's eligible sample cohort with observation dates, price units, provenance, independent owner/source keys and public status.
3. Store exact selected source IDs in result; verify median/unit conversion directly from records.
4. Save an owner-scoped history snapshot; verify request idempotency and that changing source later does not rewrite prior result.
5. Run zero/insufficient samples and assert no price is fabricated.
6. Repeat in DEMO mode; require explicit demo result/disclaimer. In REAL mode assert all synthetic records are excluded.

### C — Duplicate candidate

Use two User IDs and distinct Listing IDs. Cover exact repost, near match, different apartment units in one building, same contact/different property, same address with conflict, and similar text in different locations. Agent emits `POSSIBLE_DUPLICATE` + evidence only. Admin action separately resolves; only confirmed evidence creates confirmed identity edge. No automatic deletion or rejection.

### D — Edit/resubmission

User changes a material field. Create a new ListingVersion/fingerprint; preserve old report and mark it stale for current decision. Agent reruns against new version. Admin must review current report. Verify old expected fingerprint cannot approve the new version.

### E — Government land-price lookup

Admin stages a test document and rows in an isolated test source. Run schema/source/area/location validation. Before verification, Agent must report unavailable/unverified. After a controlled test-only verification, assert separate government result with document/row ID, effective date and legal source; never add it to market comparables.

### F — Graph unavailable and rebuild

Disconnect/fail Graph adapter in test. Canonical listing/account/moderation/valuation operations remain available. Outbox event stays retryable; no lost canonical write. Restore Graph and run retry/reconciliation; assert one projection per canonical ID/version and no duplicate edges. Current source does not have evidence of a production outbox/Graph sync; this is a target test, not a current capability.

## 6. Role/function coverage

| Role | Existing function | Record/relationship needed | Expected check |
|---|---|---|---|
| User | login/profile | User + AuthIdentity | role from server; no secret in graph |
| User | create/edit/manage listing | owned Listing/Version | own listing visible; other user's private record denied |
| User | search/filter/detail | public Listing + Location + current state | private and rejected records excluded |
| User | favorite/compare | Favorite and selected public Listing IDs | owner isolation, max-comparison validation, correct price units |
| User | valuation/history | Valuation + sample source IDs | own history only; immutable snapshot; real/demo rule |
| User | notification/contact/report | saved search, notification, message/report | owner scoping and listing visibility recheck |
| Admin | accounts | User, role/status, audit | Admin-only mutation; no password disclosure |
| Admin | publication review | ListingVersion, AgentReport, AdminAction | fingerprint current; report advisory; state transition audited |
| Admin | duplicate/integrity | scan snapshot, case, evidence, decision | candidate is not automatic truth |
| Admin | price references | PriceObservation/Reference revision/audit | verified/active policy enforced |
| Admin | government prices | Document, Row, legal status | staged vs active; source/effective-period validation |
| Agent | price review | listing version + independent market references | current report tied to source revision |
| Agent | duplicate/integrity | listing pair + evidence | candidate only, expose conflicts |
| Agent | micro location | feature + provenance + fingerprint | only verified evidence influences trusted report |
| Agent | national price | official document/row | official table distinct from market |
| Graph | relations/search | shared canonical IDs + projection version | stale/unavailable status visible; no private data leak |

If a function is not verified in the source, classify as “not found” rather than creating a fixture/API for it.

## 7. Data validation

- Money: integer VND or exact decimal; explicit unit/period; reject float NaN/Inf, strings with ambiguous separators and implicit “million/billion”.
- Area: positive exact decimal; record whether land, floor area, or another basis.
- Timestamps: ISO-8601 with timezone, persisted UTC. Legal validity uses date intervals separately.
- Location: code + catalog version; declared text stored independently from resolved/verified entity.
- Status: use existing publication lifecycle; do not invent `approved` if code uses `published`, `changes_requested`, `price_rejected`, etc.
- Provenance: every imported price has source, observed/retrieved time, source record, verification and use eligibility.
- Synthetic: invariant tags on record, evidence, result and graph projection. No client-controlled toggle.
- Identity: owner from principal, never trust submitted `user_id`; maintain issuer+subject mapping to canonical User UUID.
- Versioning: Agent report/valuation sample references bind to source versions/fingerprints.
- PII: public allowlist; admin-private graph attributes must not be reachable from public API.

## 8. Test matrix

| Test | Setup | Assertion |
|---|---|---|
| ID coherence | Create User/listing through services | same canonical IDs in catalog, review, customer, graph projection |
| Owner mapping | Login internal + OIDC fixture | owner resolves through identity map; own listings work |
| User isolation | User A/B, private listing | B cannot read/edit A's private listing, drafts or reports |
| Publish permission | User sends attempted state change | server ignores/rejects; no public state transition |
| Search visibility | public/private/rejected/synthetic listings | proper mode and visibility filter |
| Favorite isolation | A and B favorites | each sees only own relation |
| Valuation positive | enough independent eligible comparables | exact result matches selected IDs and method |
| Valuation insufficient | no exact cohort / too few agent samples | status insufficient, no synthetic/fallback price |
| Rent period | day/month/year vs sale | no cross-unit comparison |
| REAL/DEMO | same synthetic data with each server config | real excludes; demo labels and identifies synthetic sources |
| Source freshness | update market reference after Agent report | stale report cannot silently approve |
| Listing edit | change material fact after report | new version; previous decision/report not current |
| Duplicate candidate | edge cases listed in scenario C | candidate evidence only; no auto merge/reject |
| Admin audit | approve/change/reject | actor/reason/time/fingerprint append-only |
| Government provenance | staged/unverified/active/superseded docs | only active valid official rows returned, separate from market |
| Graph privacy | User vs Admin graph API | no private owner/contact/report fields leaked |
| Graph outage | fail adapter during write | canonical write persists; sync retry/rebuild succeeds |
| Sync idempotency | replay same event multiple times | one node/version/edge; projection revision advances correctly |
| Seed repeatability | seed twice in isolated disposable DB | exact managed fixture count, no duplicate IDs |
| Reset safety | unrelated control rows plus demo dataset | reset removes only matching dataset IDs; control rows preserved |
| Migration rollback | backup and injected failure | no partial destructive migration; restore documented |

No test results are asserted by this plan. Tests must run against a newly isolated disposable environment, not current project DB files.

## 9. Source data prerequisites and prohibited shortcuts

Before any real-data valuation demo, obtain permissioned observations and verified source references for the chosen location/type/transaction cohort. A few hundred records cannot demonstrate nationwide representativeness. Synthetic cohorts can test algorithms and UI only, clearly labelled.

Do not:

- Mark generated prices, fixture government rows or guessed locations as verified.
- Use rent as sale samples or mix daily/monthly/yearly rent.
- Count several reposts from one owner/source as independent comparables without policy.
- Infer same physical property from shared address/project/building/contact alone.
- Store a second disconnected collection in Graph for each screen.
- Let a graph projection overwrite the canonical source or Admin decision.
- Disable source checks to make the sample count nonzero.

## 10. Reset and isolation requirements (future implementation)

No reset was run as part of this design. Before implementing one:

1. Resolve the target directory and require an exact dedicated demo environment marker, expected dataset ID/version and synthetic flag.
2. Require an explicit reset confirmation/dry-run listing affected dataset IDs/counts.
3. Delete only records whose managed `dataset_id` matches; never truncate whole databases or delete all `@demo`-looking users by pattern.
4. Keep test credentials out of source control; use generated one-time local secrets or protected configuration.
5. Test reset with unrelated control records and assert their bytes/IDs remain.
6. Backup/restore data before any production migration; never point seed/reset at production.

## 11. Implementation gates

Do not implement until the architecture document's decisions are approved:

- canonical store and migration target;
- user identity mapping;
- location catalog/version source;
- graph source-of-truth vs projection;
- outbox/retry/reconciliation behavior;
- valuation sample policies per method;
- licensed market/reference datasets;
- privacy/access rules and retention;
- seed scope, status lifecycle, and reset safety.
