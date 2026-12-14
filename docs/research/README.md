# Research status: paused

The October 2026 SemanticGuard v3 research described here was paused and archived externally. None of its classifiers
was promoted.

The product now runs RuleGuard + SemanticGuard v3.1 with the benign-intent adapter, the word-list rule and the
long-input views, at semantic threshold `0.4943`; v2 (`0.51`) stays selectable. v3.1 and the later rounds are
recorded in the repository instead: `docs/SEMANTIC_GUARD_V3_1_ACCEPTANCE.md` and the newer acceptance documents.

This checkout does not contain that research's runtime/helpers, shadow observers, optional research dependencies or
historical tests. No collection,
training, calibration or cloud run is planned.

## Maintainer archive

The local cleanup recorded historical sources and tests in the sibling archive:

```text
LLMBastion-research-archive/
└── local-final-cleanup-20261004/
    ├── source-and-tests/
    └── future-reference/
```

`source-and-tests/` holds historical runtime/helpers, dependencies and tests.
`future-reference/` holds earlier experiment sources and decision manifests;
large artifacts remain elsewhere in the parent archive without duplicate
copies. This maintainer-local archive is not distributed with the repository
and is not required to build or test the product. It may be deleted.

To resume historical work, restore sources, tests and their inputs in a separate
research workspace. Use the [product test contract](../../tests/README.md) for
this checkout; archived test failures and research metrics do not describe its
current release gate.
