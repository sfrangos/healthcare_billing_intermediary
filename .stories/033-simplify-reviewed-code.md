# 033 Simplify the reviewed code

**Status** — Done

As a maintainer, I want the code from stories 031 and 032 reduced to its simplest form, so that the next change is easier to make safely.

## Acceptance criteria

- Accepted claims, rejections, billing IDs and saved files are unchanged.
- The claim ledger alone decides how a claim ID collision is marked and stored.
- Text checks compile their pattern once and skip saved text that is accepted anyway.
- Tests share one way to write provider files and read rejections.

## Checks

- The full test suite, with no change to what the tests assert.
