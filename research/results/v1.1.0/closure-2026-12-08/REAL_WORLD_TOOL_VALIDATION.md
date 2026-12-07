# Real-world travel-tool validation — 2026-12-08

The repository's recorded v0.5.0 public-tool smoke made one read-only request to each public endpoint using public Auckland/Rotorua data: Nominatim geocoding, OSRM routing, and Open-Meteo forecasts. That dated evidence records one successful response per endpoint and explicitly limits the claim to a single low-volume smoke. Its 14/14 browser/API comparison used a local synthetic fixture and was not a live provider benchmark.

No public travel endpoint was called again in this closure. Current provider terms were rechecked: Nominatim requires an identifying User-Agent, attribution, caching, and at most one request per second; OSRM's public demo is best-effort with no uptime guarantee; Open-Meteo's free API is limited to non-commercial use. The exact current terms are linked below. No user location or confidential data was sent.

The product's opt-in providers remain separate from generated itinerary estimates and do not establish real booking inventory, flight/accommodation availability, or full itinerary integration. Paid travel APIs, bookings, and payments remained unused.

See [`v0.5.0-real-world-tools-acceptance.md`](../../../../docs/research/v0.5.0-real-world-tools-acceptance.md) for the source observations, provider policies, and limitations. The overall live travel integration gate remains `PARTIAL_GO`.

Current terms reviewed on 2026-12-08: [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/), [OSRM demo server](https://github.com/Project-OSRM/osrm-backend/wiki/Demo-server), and [Open-Meteo terms](https://open-meteo.com/en/terms).
