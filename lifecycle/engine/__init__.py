"""The workforce lifecycle engine: the HCM feed in, a plan out, SCIM writes on apply.

Standard library only, Python 3.11 or later. Run as a module:

    python -m lifecycle.engine.run plan  --feed F --ledger L --target URL
    python -m lifecycle.engine.run apply --feed F --ledger L --target URL

``docs/adr/0023`` carries the reasoning; ``lifecycle/README.md`` the contract.
"""
