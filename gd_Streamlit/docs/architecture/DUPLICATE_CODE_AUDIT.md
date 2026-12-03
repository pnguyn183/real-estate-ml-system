# HomeNest — duplicate-code and domain-overlap audit

**Status:** Static, read-only review of the current working tree; no source files were changed.  
**Decision rule:** Similar names or UI concepts do not prove duplicate behavior. Business rules, identity, persistence, authorization, event boundaries, and side effects determine whether code can be shared.

## 1. Graph family

| Implementation | Actual function and callers | Assessment |
|---|---|---|
| `graph_store.py`, `graph_view.py`, `graph_demo_data.py`, `graph_vietnamese.py`, `graph_highlighting.py` | Synthetic/demo graph store, loading/highlighting, optional Neo4j sandbox path; UI in graph view | Keep as a sandbox/demo system. |
| `relationship_graph.py`, `relationship_graph_service.py`, `relationship_graph_api.py`, `relationship_graph_view.py` | Analytical Admin snapshot assembled from selected demo/catalog/pipeline sources; read-only endpoint `/api/v1/admin/graph/snapshot` and Admin view | Partial overlap with listing identity/matching helpers; it is not the review-case graph or a projection writer. |
| `review_case_graph.py`, `review_case_view.py` | Pair-review case presentation built from duplicate-detection/explanation data and called from review workspaces | Presentation-focused graph; inputs and trust model differ from relationship analytics. |
| `shared_data/graph.py`, `shared_data/outbox.py`, `shared_data/rebuild.py` | Neo4j projection of PostgreSQL outbox events with reconcile/rebuild semantics | Separate persistence projection and ownership boundary. |

**May share:** narrowly scoped pure normalization or stable property identity helpers, only after equivalence and privacy tests.  
**Do not merge:** demo graph storage, Admin analytics, pair-review presentation, and outbox-driven shared-data graph. Their data sources, schema, write behavior, trust boundaries, and lifecycle differ.  
**Evidence:** `graph_view.py:143-153,205-220,338-341`; `relationship_graph_service.py:35-76`; `relationship_graph_api.py:8-22`; `review_case_graph.py:68-90`; `shared_data/outbox.py:127-148`; `shared_data/rebuild.py:216-287`.

## 2. Valuation family

| Path | Actual function and callers | Assessment |
|---|---|---|
| `estimator.py` + `valuation.py` | Legacy basic listing-based estimate and Streamlit view; API calls the estimator through `/api/v1/valuations` | Baseline public-listing estimator. Keep its sample eligibility and output stable. |
| `prediction.py` | Validates subjects/batches and bridges API use to valuation logic/model behavior | Request/contract logic, not a second catalog authority. |
| `micro_location_engine.py` + `micro_location_store.py` | Evidence-validated micro-location factors, cohort logic, saved features, compare operation | Different inputs, persistence, fallbacks, and accuracy claims from a baseline median. |
| `customer_portal/services/valuation.py` | Creates private user valuation snapshots; `basic` uses the shared baseline estimator, `micro` uses an injected micro-valuation callback | Already reuses core baseline logic for one mode; keep snapshot ownership and privacy separate. |
| `modeling/` | Independent ML training/API/predictor path with its own model artifacts and user/auth implementation | Service-oriented model lifecycle; not a drop-in replacement for the existing basic or micro-location engines. |

**Exact duplication found:** no proof of a fully duplicated valuation engine. There is shared baseline use between API/UI and customer basic snapshots.  
**Safe direction:** preserve `estimator.estimate` as the shared baseline where callers already depend on it. Extract only pure validation/serialization if tests prove identical behavior.  
**Do not merge:** model serving, evidence-based micro-location, customer snapshots, and baseline listing median. A merge can change comparable sets, confidence, fallback behavior, model lifecycle, or persisted snapshots.  
**Evidence:** `api.py:679-700,750-792`; `prediction.py:6-64`; `estimator.py:13-40`; `customer_portal/services/valuation.py:172-250`; `micro_location_engine.py:335-344,413-430`; `valuation.py:225-246`.

## 3. Government land and national-price family

- `government_land_store.py` retains versioned source documents, staged rows, checksums, validity/activation state, and audit events. `government_land_price.py` performs an address/land-type reference lookup; the result is advisory, not a market-price gate.
- `national_price_agent.py` evaluates geographic coverage/evidence and explicitly reports incomplete nationwide coverage. `national_price_import.py` and views are a separate administrative import/review flow.
- Similar source/value fields do not make a government schedule equivalent to market observations or national completeness analysis.

**Safe sharing:** verified source-reference metadata or common parsing primitives only after identical validation rules are shown.  
**Do not merge:** source-document lifecycle/validity with coverage scoring or valuation evidence. Do not auto-publish/import as part of cleanup.  
**Evidence:** `government_land_store.py:58-98,149-206`; `government_land_price.py:7-15,45-87`; `national_price_agent.py:78-146,209-288`; API routes `api.py:847-905`; router `government_land_api.py:84-153`.

## 4. Admin review, publication, integrity, and pair decisions

| System | Distinct rules/state |
|---|---|
| Publication review/service | Advisory checks followed by explicit Admin decision, version checking, publication transition, and retained same-owner submission history. |
| Listing integrity | Source-scoped snapshots, cross-source conflict findings, review actions, audit, revert, and export in its dedicated store. |
| Manual pair review | Pair decision (`confirmed_duplicate` / `different_properties` / `needs_verification`) with stale fingerprint handling and JSON decision history. |
| Review agents/case graph | Evidence/explanation and case presentation; recommendations are not authoritative Admin decisions. |

These are related review workflows, not an exact duplicate. Similar duplicate detection does not imply the same evidence threshold, entity identity, state machine, revert semantics, actor audit, or publication consequence.

**Safe sharing:** pure address normalization, fingerprints, verified-source URL parsing, and display helpers where implementations and tests prove equality. Keep decision orchestration, durable histories, and domain-specific review outcomes distinct.  
**Do not merge:** persistence stores, decision enums, duplicate history, listing-integrity revert, publication state transitions, or agent authority.  
**Evidence:** `publication_review_agent.py:75-130,166-200`; `publication_service.py:280-315,347-429`; `publication_duplicate_history.py:165-204,269-323`; `listing_integrity_service.py:100-180,390-445`; `listing_integrity_api.py:41-155`; `review_service.py:77-124,125-211`.

## 5. Authentication and account family

- Main HomeNest internal accounts, password hashes, browser/API sessions, and session-version checks live in `auth_store.py`; OIDC claims/group/email-to-role resolution is handled separately by `oidc.py` and `identity.py`.
- Registration is a two-phase email-verification flow with its own challenge state. Password recovery uses a separate challenge/grant/single-use flow. Both use email transport helpers but have different state transitions, token purpose, expiry, and invalidation.
- `session_auth.py` binds UI state to the current identity; `browser_auth.py` and `web.py` manage browser-session restoration. They are adapters, not additional credential authorities.
- `modeling/auth.py` is a separate file-backed model-service user system, not the HomeNest account store.

**Safe sharing:** SMTP/configuration transport and strictly pure email normalization only where already identical. Keep domain tokens, OIDC claims, internal JWT/session checks, OTP challenges, password-reset grants, and model-service accounts separate.  
**Do not merge:** account authorities or credential/session stores without an owner-approved crosswalk and migration.  
**Evidence:** `api.py:362-455`; `auth_store.py:39-80,75-145,380-459`; `identity.py:12-29`; `registration_verification_api.py:78-123`; `registration_verification_store.py:57-87,230-280`; `password_reset_api.py:113-164`; `password_reset_store.py:61-102,222-298`; `modeling/auth.py:56-85,158-225`.

## 6. Tests that protect these boundaries

- Graph/privacy/synthetic behavior: `tests/test_relationship_graph.py`, `tests/test_review_case_graph.py`, `tests/test_graph_store.py`, `tests/test_shared_data_config.py`.
- Valuation/customer snapshots: `tests/test_user_valuation.py`, `tests/test_micro_location.py`, `tests/test_micro_location_ml.py`, `tests/test_prediction.py`.
- Government/national price: `tests/test_government_land_price.py`, `tests/test_national_price_agent.py`, `tests/test_national_agent_security.py`.
- Publication/integrity/manual review: `tests/test_publication_duplicate_integration.py`, `tests/test_publication_service.py`, `tests/test_listing_integrity_store.py`, `tests/test_review_service.py`, `tests/test_review_security_hardening.py`.
- Auth and recovery: `tests/test_auth.py`, `tests/test_session_auth.py`, `tests/test_registration_profile.py`, `tests/test_registration_verification.py`, `tests/test_password_reset_store.py`, `tests/test_email_verification_security.py`.
- Pipeline and shared data: `tests/pipeline/test_agent_pipeline.py`, `tests/pipeline/test_multi_source_runtime.py`, `tests/test_shared_data_repository.py`; database integration remains separately gated.

Test names are a navigation aid; run results are recorded separately and do not imply that every test passed.

## 7. Safe migration and rollback pattern

1. Do not consolidate persistence, tokens, schemas, or side effects in the first refactor.
2. Capture the old public function/router/module contract and focused behavior tests before extracting a pure helper.
3. Add a compatibility facade under the current import path; switch one caller at a time.
4. Run old and new implementations against fixed, non-sensitive fixtures and compare behavior; add edge cases for authorization, synthetic/unverified data, and stale decisions.
5. Keep each code move in a narrow reversible diff. Preserve stores, IDs, artifacts, and event offsets. No automatic data backfill or dual-write.
6. If parity is not demonstrated, retain both implementations with names documenting their distinct purposes; do not force a merge.
