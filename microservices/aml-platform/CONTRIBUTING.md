# Contributing

This is a research codebase before it is anything else. The AML services are the
system under test, so a change to them changes what a measurement means.
Contributions are welcome and should fit that: read
[`README.md`](README.md) for what the three layers are and
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for which boundaries are enforced
rather than merely intended.

## Development setup

1. Java 21 (Temurin recommended)
2. Python 3.12+ for the harness and the two `ml/` services
3. Docker (for Testcontainers and `docker compose`)
4. `make`
5. Optional, for the cluster path: Docker Desktop Kubernetes, `helm`, `kubectl`

Windows is the primary development environment here, and the harness scripts are
PowerShell (`.ps1`) for that reason. The Maven and Docker paths work the same on
either.

## Running tests

```bash
./mvnw verify                   # unit + property + arch tests
./mvnw verify -DskipITs=false   # add integration tests (Testcontainers)
make contract                   # Pact, both the async and the sync hop
make mutation                   # Pitest mutation coverage
make verify                     # the full quality gate
```

For the harness:

```powershell
python eval\tests\test_scoring.py    # scores a fixture with a known answer
```

## Code style

- **Domain code is pure Java**. No Spring annotations, no JPA, no
  reflection magic. ArchUnit will fail your build if you cross this
  line.
- **Application services orchestrate, they do not contain business
  logic**. Business rules live in the aggregate.
- **Domain events are facts in past tense**. `CaseEscalated`, not
  `EscalateCase`.
- **Add tests at the lowest layer that catches the bug**. A new
  invariant test goes in `domain/`, not `application/`.

## Pull request checklist

- [ ] All tests green (`./mvnw verify`)
- [ ] Mutation coverage on touched domain code is ≥ 85%
- [ ] If you added a new domain event, the consumer side is updated too
- [ ] If you changed business behaviour,
      [`docs/BUSINESS_LOGIC.md`](docs/BUSINESS_LOGIC.md) is updated
- [ ] If you changed structure or layering,
      [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) is updated
- [ ] If you changed anything the harness measures — a signal name, a topic, a
      deployment label, a schedule — say so in the PR. A rename that the
      selectors or the collectors do not follow does not fail a build; it
      produces a run that is quietly measuring nothing.
- [ ] No number under `eval/results/` was edited by hand. Every file there
      carries a provenance stamp; editing a value leaves the stamp intact and
      lying.
