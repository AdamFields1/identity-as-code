# lifecycle

The workforce lifecycle as a program: the HCM feed in, a plan out, SCIM
writes on apply. Standard library Python 3.11 or later, no dependency, no
tenant. [ADR 0023](../docs/adr/0023-the-workforce-lifecycle-is-a-program-fed-by-the-hcm.md)
carries the reasoning; this file is the contract and the way to run it.

```
python -m lifecycle.engine.run plan  --feed F --ledger L --reserved R --target URL
python -m lifecycle.engine.run apply --feed F --ledger L --reserved R --target URL
```

`plan` prints what would change, in Terraform's words, and never writes.
`apply` plans the same way and then writes, managers first. A run that finds
nothing to do says `0 to create, 0 to update, 0 to reactivate, 0 to
deactivate`, and `plan --fail-on-changes` turns that sentence into an exit
code a schedule can watch.

## Try it in two terminals

The in-memory SCIM server under `scim_server/` is the test target. It refuses
to start without a bearer token in the environment, binds to the loopback
address, and forgets everything at exit.

```bash
export SCIM_SERVER_TOKEN=CHANGEME-local-only
python -m lifecycle.scim_server.server --port 8080 --seed lifecycle/fixtures/directory-seed.json
```

```bash
export SCIM_TOKEN=CHANGEME-local-only
cp lifecycle/fixtures/username-history.json /tmp/ledger.json
python -m lifecycle.engine.run plan \
  --feed lifecycle/fixtures/hcm-feed.json --ledger /tmp/ledger.json \
  --reserved lifecycle/fixtures/reserved-names.json \
  --target http://127.0.0.1:8080/scim/v2
```

The first plan reads `5 to create, 1 to update, 1 to reactivate, 2 to
deactivate; 6 unchanged; 3 warning(s), 2 anomaly(ies)`. Swap `plan` for
`apply`, run `plan` again, and it reads zero. Then plan
`lifecycle/fixtures/hcm-feed-day2.json`: the pending termination lands, a
contract ends, one person moves department, and nothing else happens.

## What the fixture story shows

| Worker | What happens | Why |
|--------|--------------|-----|
| Maria Garcia, new hire | created as `magarcia` | `mgarcia` is held by Megan Garcia in the ledger and the directory, so the second candidate is issued |
| John Smith, starts in three days | created as `josmith` | `jsmith` is reserved by the legacy mail system; the preboard window is seven days, so the account exists on day one |
| Tom Lee, new hire | created as `tolee` | `tlee` was issued in 2017 to someone who left; a departed name is never reissued |
| Anna Novak, reports to Tom Lee | created after Tom, manager set at apply | her manager is a joiner in the same run, so the reference is deferred and resolved in order |
| Megan Garcia, rehired | reactivated as `mgarcia` | the ledger holds her name under her worker id; the inactive account comes back with its attributes brought current |
| Daniel Okafor, Support to Engineering | one patch, two group changes | `department` is owned; `Department - Support` and `Department - Engineering` are managed; `VPN Users` and his phone number are not touched |
| Robert Chen, terminated two days ago | deactivated | leavers are deactivated, never deleted |
| Elena Petrova, contract ended | deactivated | a contractor's `end_date` is a termination |
| Kenji Sato, contract ends in ten days | warning | within the fourteen-day notice window |
| Wei Zhang, terminated in two weeks | warning, account kept | a future termination changes nothing today |
| Lucas Martin, starts in six weeks | warning, nothing created | beyond the preboard window |
| Ben Williams, not in the feed | anomaly, left active | nobody is deactivated for absence from the feed |
| `svc-backup`, no externalId | anomaly, left alone | no worker can claim it, and no worker should |

## The contract

**The feed is the only source of who exists.** `engine/feed.py` reads
`{"as_of", "workers": [...]}` and refuses the whole document on the first
record that does not add up: a duplicate id, a `worker_type` that disagrees
with the sign of the id (employees positive, contingent workers negative, the
convention the feed inherits from the HCM), a terminated worker without a
date, a contractor without an end, a manager who is not in the feed or a
chain of managers that loops, a date that does not parse. A partial run on a
feed whose producer changed something is worse than no run.

**A name is issued once, against every authority that holds one.**
`engine/naming.py` folds the given and family names to lower-case ASCII,
builds candidates in a fixed order (`alee`, `anlee`, `annlee`, then `alee2`
and up, cut to 20 characters with the suffix kept whole), and issues the
first one that nobody holds in the directory, in the ledger of every name
ever issued, or in the reserved names of downstream systems. A rehire gets
their old name back because the ledger holds it under their worker id; a
name held by someone else is a refusal, never a coin toss. The ledger is
saved after every create.

**Ownership is explicit.** `engine/attributes.py` lists what the engine owns
on an existing account (`name`, `displayName`, `title`, `userType`,
`active`, the enterprise extension's `department` and `manager`) and what it
sets once and never changes (`userName`, `externalId`, `emails`,
`employeeNumber`). Everything else is somebody else's, and a hand edit to it
survives the next run. The three managed groups (`All Workforce`,
`Employees` or `Contractors`, `Department - <department>`) are the only
groups it adds to or removes from.

**The plan is a pure function and the breaker is on by default.**
`engine/plan.py` decides each worker's state from the feed and the as-of
date (provision, leaver, pending termination, not yet) and emits creates,
patches with exactly the differing paths, reactivations, and deactivations,
plus warnings and anomalies. It refuses the whole plan when it would
deactivate more than ten accounts or five percent of the active ones,
whichever is larger; the list is printed so a person can read it and raise
`--max-deactivations` for one run on purpose. It never deactivates for
absence from the feed and it has no delete.

**Apply is ordered and resumable.** `engine/apply.py` creates groups the
plan needs, creates users managers-first, records each issued name before
the next create, patches, then deactivates. The first error stops the run;
what was applied stays applied, and the next plan starts from the directory
as it is.

**The token is never an argument.** `--target` reads the bearer token from
the environment variable `--token-env` names (`SCIM_TOKEN`), so it is in no
shell history and no job log; the report and the output never contain it.

## Files

```
lifecycle/
  engine/
    feed.py          the HCM feed and its refusals
    naming.py        candidates, authorities, the ledger, the reserved names
    attributes.py    the worker to SCIM user mapping and what is owned
    plan.py          states, actions, the breaker, the plan document
    scim.py          a SCIM 2.0 client with the calls the engine makes
    apply.py         the ordered apply
    run.py           the command line and its exit codes
  scim_server/
    server.py        Users, Groups, PATCH, filters, pagination, bearer auth, seed
    filters.py       the SCIM filter subset
  fixtures/
    hcm-feed.json            day one
    hcm-feed-day2.json       sixteen days later
    username-history.json    the ledger as it stands before day one
    reserved-names.json      names downstream systems keep
    directory-seed.json      the directory before day one, managers and members by externalId
  tests/                     pytest; two days end to end against the seeded server
```

Exit codes of `run.py`: 0 nothing to say or applied; 1 `plan
--fail-on-changes` found changes; 2 the feed, a file, or an argument could
not be used; 3 the breaker refused the plan; 4 the apply stopped on a
directory error.

## Verification status

Written without a live SCIM target. The 54 tests under `tests/` run offline
in under ten seconds: every refusal the feed reader states, the candidate
order and every authority of the naming module, the attribute diff, each
state of the planner and the breaker, the server's filters, PATCH
operations, uniqueness, pagination and authentication, and both days of the
fixture story end to end through the client and through the command line
with its exit codes. `.github/workflows/lifecycle-tests.yml` runs them on
Ubuntu and Windows.

What a real target would add and this does not claim: rate limits and
retries, ETag concurrency, bulk operations, the vendor's own attribute
quirks (Entra and Okta each return `active` and the enterprise extension a
little differently; the client normalises the two shapes it has seen), and
a feed that arrives as a file drop or an API rather than a JSON document on
disk. The engine's seams for those are `scim.py` and `feed.py`, and nothing
in `plan.py` would change.
