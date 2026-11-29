"""An in-memory SCIM 2.0 server: the engine's test target and a fixture anyone can run.

    SCIM_SERVER_TOKEN=... python -m lifecycle.scim_server.server --port 8080 --seed lifecycle/fixtures/directory-seed.json

Standard library only. It refuses to start without a bearer token, binds to
the loopback address, and forgets everything when it exits.
"""
