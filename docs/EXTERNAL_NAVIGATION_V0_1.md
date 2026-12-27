# External Navigation Infrastructure v0.1

## Purpose

Provide a reusable, bounded, read-only capability for discovering external GitHub research repositories and recording provenance-bearing observations. This is the first acquisition layer for the wider repository network and the formal-papers research gateway.

## Initial source set

The allowlisted manifest currently contains the upstream research projects and the corresponding local forks where they exist:

- `openai/math` and `Kier73/math`: mathematical research archive and its local fork.
- `openai/ten-proofs`: selected Lean proof examples and associated research results.
- `anthropics/formal-math` and `Kier73/formal-math`: Anthropic formal mathematics project and its local fork.
- `google-deepmind/formal-papers` and `Kier73/formal-papers`: Lean 4 formalizations/PaperLib and its local fork.

Upstream and fork observations are separate records. This makes fork divergence and local additions observable instead of assuming a fork is identical to its parent. `local_fork` and `upstream` links are manifest relationships; they do not imply that the fork is synchronized or that its contents are verified.

The manifest records repository identifiers rather than arbitrary URLs. The client constructs requests only against HTTPS `api.github.com` endpoints.

## Operation

Run locally:

```bash
python -m unittest tests.test_external_navigation -v
python scripts/external_navigation.py --output external-navigation-index.json
```

Run in GitHub Actions using the **External navigation index** workflow, either manually or on its weekly schedule. The workflow uses the ephemeral Actions token for read-only public API requests and publishes a 30-day JSON artifact. It does not commit acquired material to the repository.

## Safety and scope boundaries

- Read-only HTTP GET requests only; no API mutation endpoints.
- Public repositories only; private repository metadata is rejected.
- Repository names must match `owner/name` syntax.
- Requests are restricted to HTTPS `api.github.com`; redirects to other hosts are rejected.
- Each response is capped at 1 MB, requests have a timeout, and transient failures receive bounded retries.
- Source list is explicit and reviewed in `config/external-sources.json`; no user-supplied URL is fetched.
- No recursive tree crawl, bulk clone, binary download, issue/PR mutation, workflow dispatch, or credential discovery in v0.1.
- The workflow grants `contents: read` only.

## Provenance and epistemic status

Each source record includes its repository URL, default branch, observed commit SHA, last-pushed timestamp, declared license, README blob SHA, README SHA-256, and a short excerpt. The README contents request is explicitly pinned to the exact observed commit SHA; the README record repeats that SHA so its revision relationship remains locally auditable. The complete index has a canonical SHA-256 digest. Where a local fork exists, each upstream and fork observation is a separate record and carries its explicit upstream/local-fork repository relationship. Manifest validation rejects dangling relationship references.

Discovery is not verification. Every imported source starts with:

- `assessment.status = unreviewed`
- `proof_status = not_assessed`
- `semantic_fidelity = not_assessed`

A Lean kernel check can establish that a proof term is accepted relative to its formal definitions and axioms. It does not independently establish that those definitions and theorem statements faithfully represent the intended source mathematics. Megatheorems, private axioms, source-version mismatch, and omitted hypotheses must remain visible in downstream evidence.

## Next increments

1. Add pagination and bounded GitHub code/repository search as separate opt-in operations.
2. Add arXiv and scholarly metadata providers behind provider-specific allowlists and schemas.
3. Introduce selective file retrieval by pinned commit, content-size limits, and license review.
4. Emit normalized research records for VL-MATH and the cross-repository exchange protocol.
5. Add workflow dispatch only after read-only observations, rate-limit handling, and audit receipts are stable.

External navigation should remain a capability with explicit budgets and provenance, not an unrestricted network tunnel.
