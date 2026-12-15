"""Find a trace error signal that actually discriminates between services."""
import os
import time

import httpx

U = os.getenv("TEMPO_URL", "http://tempo:3200")
LIM = 5000
SERVICES = ["gateway-service", "movie-service", "actor-service", "review-service",
            "user-service", "search-service", "recommendation-service",
            "auth-service", "catalog-service"]


def count(q, **extra):
    p = {"q": q, "limit": LIM} | extra
    try:
        r = httpx.get(f"{U}/api/search", params=p, timeout=40)
        return len((r.json().get("traces") or []))
    except Exception as e:
        return f"{type(e).__name__}"


print(f"unbounded, limit={LIM}")
print(f"{'service':24} {'traces':>8} {'status=error':>13} {'ratio':>7}")
for s in SERVICES:
    tot = count(f'{{ resource.service.name = "{s}" }}')
    err = count(f'{{ resource.service.name = "{s}" && status = error }}')
    ratio = (err / tot) if isinstance(tot, int) and isinstance(err, int) and tot else 0
    print(f"  {s:22} {str(tot):>8} {str(err):>13} {ratio:7.3f}")

# Tempo wants nanoseconds on some builds; try both units against a known-busy service
print("\n== time-bound units ==")
now = int(time.time())
s = "gateway-service"
q = f'{{ resource.service.name = "{s}" }}'
for label, lo, hi in (("seconds", now - 300, now),
                      ("nanos", (now - 300) * 10**9, now * 10**9),
                      ("millis", (now - 300) * 1000, now * 1000)):
    print(f"  {label:9} -> {count(q, start=lo, end=hi)}")
