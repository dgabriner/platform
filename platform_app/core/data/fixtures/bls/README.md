# BLS demo fixture

`v1_CUUR0000SA0.json` is the recorded v1 CPI-U answer that `bls_demo_seed.py` (used by
`flask seed` and `scripts/demo.sh`) serves through FakeTransport, so the demo never touches the
network and does not need the `tests/` tree.

The test suite keeps its own copy in `tests/fixtures/bls/` (see the README there for how the
fixtures were made and how to re-record them). `tests/test_bls.py` checks that the two copies
are identical, so update both together.
