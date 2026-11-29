# ADR 0024: Identity detections live beside the controls they watch, as Sigma rules with replayed evidence

Status: accepted
Date: 2026-11-29

## Context

This repository declares controls: Conditional Access policies with a
mandatory break-glass exclusion (ADR 0007), PIM role settings with a nightly
drift runbook (ADR 0015), a cross-tenant access policy that is deny by
default, an Okta org whose only identity provider is the corp tenant (ADR
0022), application registrations on federated credentials with a hygiene
runbook behind them, and a lifecycle engine that owns who exists (ADR 0023).
Each of those has a failure mode that no plan and no runbook can see,
because it happens in the sign-in log or the audit log rather than in the
configuration: a device code sign-in that succeeded because a user sat in an
exclusion group; a consent grant that reached an account allowed to consent;
a secret minted on a service principal by another application; a policy
switched to report-only in the portal at two in the morning; a break-glass
account signing in on a Tuesday.

The estate's answer to those had been a set of SIEM searches that lived in
the SIEM, written in its query language, edited in its console, with no
test, no review, and no link back to the control they watched. A search like
that is a sentence somebody once believed. When the control changed (a new
exclusion group, a renamed policy, a second pipeline identity), nothing told
the search; when the search broke (a field renamed by the vendor, a schema
change in the export), nothing told anyone until the quarter's review asked
why a dashboard was empty. And a reviewer of a pull request that changed a
Conditional Access policy had no way to see which detection that policy
relied on.

Three ways to bring the detections under review were considered.

**The SIEM's native format, exported.** Splunk saved searches or Sentinel
analytics rules, exported as the vendor's JSON and committed. Real
detections in the form that runs; but a test would need the vendor to run
it, a reader would need the query language, and the next SIEM would start
again from nothing.

**Prose in each stack's README.** A paragraph per control saying what to
watch for. Cheap, and exactly as reliable as a paragraph: nothing runs it.

**Sigma rules with a replay harness.** Sigma is the vendor-neutral signature
format: one YAML file per detection, with the log source, the selection, the
condition, the level, the ATT&CK tags, and the known false positives, which
pySigma converts to a SIEM's query language through a processing pipeline.
A rule is readable without the SIEM; a harness that replays JSON events
through it makes the rule testable without the SIEM too. The cost is one
dependency, PyYAML, because Sigma is YAML.

## Decision

`detections/` holds Sigma rules under `sigma/<product>/`, one case file per
rule under `tests/cases/` with the events the rule must fire on and the
events it must stay quiet on, and a harness under `harness/` that loads the
rules, compiles their detections, and replays the cases. The pull request
workflow lints every rule, replays every case, and runs the harness tests;
a rule without a case file, a case file without both verdicts, or a verdict
that disagrees is a red job.

**Every rule names the control it watches.** The description says which
policy, stack, runbook, or decision record the rule is the evidence for and
what a hit means in that light: a device code success is a gap in the
authentication flows condition or a member of its exclusion; a legacy
authentication success in corp is the report-only data that decides when
CA001 is promoted, and in the subsidiary a policy gap. A rule that watches
nothing this repository declares does not belong here.

**The pipeline's identity is the line between a change and a finding.** Four
rules carry a `filter_pipeline` selection naming the release train's
identity and a condition of `selection and not filter_pipeline`. A policy
change, a PIM setting change, a cross-tenant partner change, or an Okta
identity provider change made by that identity is a declared change with a
plan artifact behind it; the same change from any other actor is the
finding. This is the detection form of the convergence gate (`plan_gate`):
the plan says whether the tenant matches the cell, and these rules say who
moved it.

**Field names are the log source's own.** Microsoft Graph's `signIns` and
`directoryAudits` shapes for Entra and the Okta System Log event for Okta,
so a rule reads like the API documentation and a case event is what the API
returns. Renaming fields for a SIEM's schema is a pySigma processing
pipeline's job at conversion time, stated as the deployment path and not
done here. The lint's placeholder rule applies to the case files as to
everything else: every identifier in an event is a repeated-digit GUID, a
documentation address, or a documentation domain.

**The harness implements a subset and refuses the rest.** Maps as
conjunctions, lists as disjunctions, the common modifiers (`contains`,
`startswith`, `endswith`, `all`, `re`, `cidr`, `exists`, numeric
comparisons), keyword lists, dotted paths through nested objects and lists,
and conditions with `and`, `or`, `not`, parentheses, and `N of <pattern>`.
A modifier it does not know, an aggregation, or a correlation rule is a
`RuleError` at load, never a rule that silently matches nothing. A rule in
this tree is therefore one the harness has run, not one it skipped.

**Levels are opinions, and the false positives are named.** Every rule
carries a level and at least one `falsepositives` entry that names the
benign source the estate expects (the quarterly break-glass test, the
approval workflow's admin consent, the hygiene runbook's rotation) or says
`Unknown`. The level is where the rule starts; the volume a live source
produces is what moves it.

## Consequences

- **A control and its detection can travel in one pull request.** A change
  to `tenants/azure/corp/entra-conditional-access` that adds an exclusion
  group can add the rule's `falsepositives` line in the same diff, and the
  reviewer sees both. The repository does not enforce that pairing; it makes
  it possible.
- **The cases are hand-written, not captured.** They are events in the shape
  the APIs document, with placeholders where a live event would carry ids.
  A rule proven against them is proven against the documented shape; the
  first week on a live source is where `activityDisplayName` strings and
  field types are confirmed, and two rules use `|contains` on the activity
  name for exactly that reason.
- **Conversion to a SIEM is out of scope.** `sigma-cli` with the Splunk or
  Sentinel backend and a field-mapping pipeline turns these files into
  searches; which backend, which pipeline, and where the output lands are
  decisions of the estate that runs the SIEM, and the rule files do not
  change when they are made.
- **The harness is not a Sigma implementation.** It runs the subset these
  rules use and says so. A rule that needs aggregation (a threshold of
  failures per account per hour, the password spray shape) is a correlation
  rule in Sigma's terms and is the next thing the harness would learn; until
  then such a rule is refused rather than approximated.
- **PyYAML is the one dependency outside the standard library.** The rule
  stated in ADR 0018 is about `tools/`, the repository's own CI tooling, and
  that tree stays standard-library only. `detections/` is content with a
  harness, and its format is YAML by definition; the workflow installs
  PyYAML beside pytest.
- **Eleven rules is a start, chosen for the controls that exist.** The
  obvious next ones watch the lifecycle engine itself (a worker created
  outside its run, an owned attribute changed by hand, which the engine's
  convergence plan already reports) and the identity attack surface this
  estate has written about elsewhere: token replay from an unfamiliar
  device, a new federated domain, a guest promoted into a privileged role.
