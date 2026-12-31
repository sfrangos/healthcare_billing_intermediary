# 009 Track a claim across updates

**Status:** Open  
**Priority:** High

As a developer, I want one permanent ID and a real version number for each claim, so that other systems can follow it as it changes.

## Today

`internal_billing_id` is built from the provider's record ID, which changes with each update. In the sample data, claim `CLM-LIFE-NPI-1376592048-RMG-0001` arrives as `RMG-0001` and later as `RMG-0075`, so it gets two different IDs. `record_version` is always 1.

## Acceptance criteria

- Given two versions of a claim, then both have the same `internal_billing_id`.
- Given a claim that has been replaced once, then its `record_version` is 2.

## Before starting

This changes existing IDs. Does anything already store them?

## Code

- `_compute_internal_billing_id` and `_enrich_row` in `etl/etl_merge_medical_billing.py`
