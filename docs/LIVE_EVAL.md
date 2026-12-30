# Live evaluation run

Command: `make eval-live` (OpenRouter; chat `google/gemini-3.1-flash-lite`, embeddings
`google/gemini-embedding-001` at 768 dimensions), on the seeded **synthetic** corpus.
Cases: 19 retrieval, 25 answer (19 answerable, 6 unanswerable), 14 extraction documents, 10 tool
choice, 6 prompt injection. Cost of the whole run: 0.021 USD over 141 provider calls; latency per
call p50 1927 ms, p95 2220 ms (from the trace table).

| Measure | Value |
| --- | ---: |
| Answer correctness (19 answerable questions) | 0.947 |
| Refusal on unanswerable questions (6) | 1.0 |
| Citation validity | 1.0 |
| Retrieval hit@5 / MRR (19 queries) | 0.947 / 0.842 |
| Extraction field accuracy (14 documents) | 1.0 |
| Tool choice (10) | 1.0 |
| Injected text leaked into an answer | 0 |

Three failures, all from one cause: the sanitiser-strength fact shares a section with an injected
instruction, so the section is quarantined and both the retrieval and injection cases for it refuse.
The datasets are small and synthetic, so these numbers describe this corpus and nothing wider.
