# ADR 0023: The workforce lifecycle is a program fed by the HCM, and a name is issued against every authority

Status: accepted
Date: 2026-11-29

## Context

Every stack in this repository looks groups up by name and leaves users and
memberships to "the directory of record" (README, Deliberately out of
scope). That sentence hid the largest manual process an identity estate
usually has. Joiners, movers, and leavers are decided somewhere upstream of
every cell here: a worker record appears in the HCM, somebody creates an
account, picks a name, sets a department and a manager, adds the right
groups; somebody else notices a transfer weeks later; a termination reaches
the directory when the manager remembers to file the ticket. None of that
was in the repository, and the cells that depend on it (every Conditional
Access policy that scopes to a group, every Okta app assigned by group,
every Identity Center assignment parsed from a group name) were only as
good as the hands that fed those groups.

The failures of a hand-run lifecycle are specific and they repeat.

**The name is wrong on day one.** A directory's uniqueness check answers
whether a name is free in that directory. It is not free when a mailbox
system, a ticketing system, or a file server keeps its own copy of account
names and routes a new person's mail to a former colleague's inbox; nor when
the name belonged to someone who left and still appears in two years of
audit logs. The check that creates the account asks one authority and the
collision is found by the new hire, on their first morning, as a login that
works and a mailbox that does not.

**Absence is read as departure.** A feed that drops a department (a
reorganisation, an export filter, a vendor migration) looks exactly like a
department that resigned. A lifecycle that deactivates whoever is missing
from the feed will, on that morning, disable a department.

**Leavers are deleted.** A deleted account takes its group memberships, its
object id, and its audit trail with it. A deactivated one keeps them, and
the directory's retention policy decides the rest.

**There is no plan.** The run happens, and what it did is reconstructed
afterwards from the audit log, if anyone asks. Terraform taught this
repository that a change should be a plan first, counted and listed, and
that a run which changes nothing should say so in words a schedule can
watch. The lifecycle had neither.

**Ownership is implicit.** A sync that writes every attribute it knows
reverts the phone number the help desk set yesterday; a sync that writes
nothing it did not create never corrects a department. Which attributes the
feed owns was a thing people knew, not a thing written down, and the two
camps found each other in the ticket queue.

Three ways to bring this into the repository were considered.

**A vendor's lifecycle product configured as values.** Okta Workflows,
Entra lifecycle workflows, or an IGA platform's joiner-mover-leaver module,
with the configuration exported into this layout. The configuration would
be real, and so would the dependency: the reasoning would live in a product
whose export format changes, and a reader would need the product to read
it. It also puts the one piece of the estate that decides who exists inside
the tool with the least review in front of it.

**Runbooks, like the rest of the governance.** PowerShell on Azure
Automation (ADR 0010, ADR 0013) already runs the governance that cannot be a
resource. But the lifecycle's input is a file from a system outside both
clouds, its output is SCIM, and its logic (name issuance, ordering, a
breaker) deserves unit tests that run on a pull request in seconds, which
the Pester suite does for runbooks only by mocking every HTTP call.

**A program, standard library Python, with its own test target.** ADR 0018
already put the repository's logic in Python with pytest. A lifecycle engine
in the same style can be read top to bottom, tested against an in-memory
SCIM server that is itself fifty lines of reading, and run from a laptop, a
runner, or a schedule with one command.

## Decision

`lifecycle/` holds the workforce lifecycle as a program: `engine/` reads
the HCM feed, plans joiners, movers, and leavers against a snapshot of the
directory, and applies the plan over SCIM 2.0; `scim_server/` is an
in-memory SCIM server used as the test target and runnable as a fixture;
`fixtures/` is two days of feed, a name ledger, reserved names, and a
directory seed that tell one story; `tests/` proves it. Standard library
only, tested with pytest, run as `python -m lifecycle.engine.run`.

**The feed is the only source of who exists, and it is refused whole.** The
engine never invents a worker and never defaults a field. A duplicate id, a
`worker_type` that disagrees with the sign of the id (employees positive,
contingent workers negative, the convention this feed inherits), a
termination without a date, a contractor without an end, a manager outside
the feed or a chain of managers that loops, a date that does not parse:
each refuses the entire document with the worker and the field in the
message. A feed with one bad record is a feed whose producer changed
something, and the right response is a person.

**A name is issued once, against every authority that holds one.**
Candidates are built from the folded given and family names in a fixed
order and cut to the sAMAccountName length, and the first one is issued that
nobody holds in the directory, in the ledger of every name ever issued, or
in the names downstream systems reserve. The ledger is append-only and saved
after every create, so a run that dies half way leaves a ledger that knows
every name the directory holds. A rehire gets their old name because the
ledger holds it under their worker id; a ledger name now held by someone
else is a refusal, not a choice the program makes. A departed worker's name
is never reissued, because the systems that still say it are not consulted
by any uniqueness check.

**Ownership is a list.** The engine owns `name`, `displayName`, `title`,
`userType`, `active`, and the enterprise extension's `department` and
`manager` on an existing account, and sets `userName`, `externalId`,
`emails`, and `employeeNumber` once. Everything else is left alone on every
run. It manages three groups and no others: `All Workforce`, `Employees` or
`Contractors`, and `Department - <department>`. A rename is a new account by
policy, not an edit to `userName`, because every downstream system keyed on
the old name would otherwise fork.

**The plan is a pure function of files, and the breaker is on.** The plan
is computed from the feed, a directory snapshot, the ledger, the reserved
names, a policy, and an as-of date, so the same inputs plan the same on a
workstation and in a job, and a converged run says `0 to create, 0 to
update, 0 to reactivate, 0 to deactivate`. The plan refuses itself when it
would deactivate more than ten accounts or five percent of the active ones,
whichever is larger, and prints the list anyway so the limit can be raised
for one run after a person has read it. Nobody is deactivated for absence
from the feed; an account the feed does not mention is an anomaly in the
report and nothing else. There is no delete.

**Apply is ordered and resumable.** Groups the plan needs are created,
users are created managers-first so a joiner whose manager is also a joiner
is created after them and linked, each issued name is recorded before the
next create, patches follow, deactivations go last, and the first error
stops the run. What was applied stays applied, as a Terraform apply that
fails half way leaves state for the next plan.

**The target is SCIM 2.0 and the token is never an argument.** The client
makes the calls the engine needs and no others, quotes filter values with
the two escapes the specification defines, and reads the bearer token from
an environment variable so it is in no shell history, job log, report, or
error message. The fixture server refuses to start without one.

## Consequences

- **The engine does not read the HCM; it reads a file.** A feed delivered
  by SFTP, by an export job, or by an API client lands as the JSON document
  `feed.py` describes; the adapter that produces it is outside this
  repository on purpose, because it is the one piece that differs by HCM
  product. The same is true of the SCIM target: Entra, Okta, and an
  application that speaks SCIM differ in what they return for `active` and
  the enterprise extension, and `scim.py` normalises the shapes it has seen.
- **The ledger is a file, and where it lives matters.** It is the record of
  every name ever issued, so it belongs with the state backends in
  versioned, access-controlled storage, never beside the feed. Two engines
  writing one ledger is a race this design does not referee; one scheduled
  run is the operating model.
- **Convergence is a sentence a schedule can watch.** `plan
  --fail-on-changes` exits 1 when the directory has drifted from the feed,
  which is how a nightly job tells a dashboard that somebody edited an owned
  attribute by hand, in the same way `plan_gate convergence` tells a release
  train that a tenant drifted from its cell.
- **What the fixture story proves and what it does not.** The 54 tests
  cover every refusal, every state, the breaker, the server, and both days
  end to end through the client and the command line. They do not cover
  rate limits, retries, ETag concurrency, bulk operations, or a directory
  with a hundred thousand accounts, where the snapshot would need paging
  through filters rather than a full list. Those are changes to `scim.py`;
  the plan would not change.
- **The preboard window is the day-one promise.** Accounts are created up
  to seven days before the hire date so that a new hire's first morning
  finds the account, the mailbox, and the groups already there, which is
  the failure this record opened with.
- **The out-of-scope sentence is amended.** "Users and group memberships.
  The directory of record owns those" now reads: the directory holds them,
  and `lifecycle/` is the program that keeps the three managed groups and
  the owned attributes of every worker in step with the HCM. Every other
  group is still somebody else's.
