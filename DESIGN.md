## Design decisions

### Model and preprocessing

The consumer uses multilingual MiniLM to embed the `natureOfBusiness` field (business description) in English and Malay on a CPU. Repeated copies of the same description within this field are collapsed into one. A 256-entry LRU cache avoids recomputing embeddings for companies with identical descriptions.

### Ranking and API

With 2,000 companies, exact pgvector cosine-distance search avoids the complexity of an approximate index. Registration numbers break similarity ties, while `industry` and `state` are used only for display.

The API uses asynchronous PostgreSQL connection pooling to reduce connection overhead and support concurrent requests.

### Recommendation eligibility

The requirement to retain all companies is interpreted as preserving their records, including struck-off companies. Only active companies with embeddings are recommended, even if their names are missing.

Upserts are treated as complete company snapshots because valid updates in the feed repeat unchanged fields. A newer upsert with a missing or blank description clears the previous description and embedding without removing the company record.

### Event ordering

The consumer uses event timestamps rather than arrival order to determine the latest company state. Company details and active status are tracked separately, allowing older upserts to provide details without overriding a newer strike-off.

Only newer upserts can reactivate a company. When timestamps match, strike-offs take priority, while conflicting upserts use a deterministic tie-breaker because the feed has no revision number.

### Input validation and delivery

Registration numbers are trimmed, uppercased, and validated against the `SYN-######` format. Numeric inputs and invalid formats are rejected. Invalid events are stored in `rejected_events` with their original payload and rejection reason.

Messages are acknowledged after successful processing, including rejected, stale, and duplicate events. Database failures leave messages unacknowledged for redelivery.

## Verification

The 20-test suite covers event validation, out-of-order updates, duplicate deliveries, database failures, and API ranking, including integration tests against PostgreSQL with pgvector.

Processing all 2,518 feed messages produced 2,000 companies and 32 distinct rejection records. Replaying the feed left the database unchanged and required no additional embedding inference, confirming idempotent processing.

## Deep Dive: Recommendation Quality

Of 1,961 companies with embeddings, 1,945 shared their cleaned description with another company, leaving only 169 distinct descriptions. This limits how well the system can distinguish companies using `natureOfBusiness` alone.

Recommendation relevance was evaluated on 12 selected companies, split evenly between English and Malay. Recommendations were rated from 0 (unrelated activity) to 2 (same or highly similar activity), regardless of location. Precision@4 counts only ratings of 2 as relevant. Word-level TF-IDF served as a simple baseline to compare semantic retrieval against word matching.

| Setting | MiniLM P@4 | TF-IDF P@4 |
|---|---:|---:|
| Normal ranking | 100% | 100% |
| Exact source descriptions excluded | 91.7% | 75.0% |

Both methods achieved perfect scores under normal ranking, where identical descriptions occupied 23 of 48 recommendation slots each. Excluding these matches revealed a difference in relevance, with MiniLM retrieving 44 relevant recommendations compared with 36 for TF-IDF.

MiniLM successfully matched Malay food-packaging manufacturing with its English equivalent. However, it recommended accounting-service providers for an accounting-training company, matching the subject but not the actual business activity.

### Limitations and production improvements

The 12 selected companies provide diagnostic results rather than a representative measure of overall recommendation quality.

A production system could first test re-ranking with existing `industry` data and business roles extracted from `natureOfBusiness`. This could help distinguish activities such as accounting training and accounting services. Where descriptions are too generic, additional information such as industry classifications, specific products and services, and business roles could help distinguish companies. This information could come from company registries or other verified sources, where available.

Geographic relevance could be incorporated using verified service areas rather than registered state alone, particularly for location-dependent businesses.

These improvements would need evaluation on a larger, more representative sample. User clicks and lead-generation outcomes could eventually help measure usefulness beyond business-activity similarity.

## Scaling to 10× Volume

Queue backlog, processing throughput, and embedding inference time would be monitored first. Since many companies share identical descriptions, cache hit rates would help determine whether embedding remains a bottleneck. If needed, batch embedding generation and consider additional CPU resources before introducing more consumers.

Multiple RabbitMQ consumers could be deployed horizontally to increase ingestion throughput, but each would load its own embedding model and cache, increasing CPU and memory usage. Existing PostgreSQL timestamp checks would protect company state from out-of-order updates, while database contention and connection usage would need monitoring as concurrency increases.

At approximately 20,000 companies, exact-search latency would be benchmarked under expected traffic. If it exceeds the target, a pgvector HNSW index would be evaluated for latency and recall against exact search. API connection-pool settings would also be reviewed as request concurrency increases.

Operational monitoring would cover queue age, processing failures, database latency, and API response times to identify bottlenecks before scaling individual components.

The consumer currently requires a restart after operational failures. Automatic restarts and alerts for sustained processing backlogs would be the first reliability improvements.

## AI Assistance

I designed the architecture and evaluated design decisions and edge cases with ChatGPT before finalizing the specifications. I then used Codex to review the specifications, plan and implement the solution, and write and run tests. I reviewed the code changes, test coverage, and results, and made the final design decisions. Codex also helped run and analyze the MiniLM versus TF-IDF comparison.