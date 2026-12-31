# 029 Evaluate cloud deployment, including GCP

**Status** — Follow-up, unscheduled

As a billing operations owner, I want to know when a managed cloud service would be a better fit than a dedicated workstation and what it would cost to migrate safely.

## Acceptance criteria

- Document user count, concurrency, isolation between organizations, region and residency constraints, availability, recovery objectives and budget. Compare a Google Cloud design with the workstation baseline and record a recommendation.
- Evaluate managed compute, PostgreSQL, object storage, secrets, keys, identity and audit services. Confirm contractual coverage and service eligibility with the privacy owner before any real data is handled.
- Design individual authentication, MFA, authorization per operation and dataset, private networking, encrypted transfers and storage, redacted monitoring, retention and incident response. Keep the workstation HTTP server local.
- Specify how concurrent imports, retries and partial failures preserve claim identity, payment history and reports. Plan migration, verification and rollback.
- Demonstrate isolation, recovery and cost estimates with synthetic data in an approved sandbox. Record the security review and a go or no-go decision before proposing production changes.

No cloud resources or deployment are authorized by this planning story.
