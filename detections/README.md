# detections

Identity detections as code: Sigma rules that live beside the controls they
watch, each with a case file of events it must fire on and events it must
stay quiet on, replayed by a harness on every pull request.
[ADR 0024](../docs/adr/0024-identity-detections-live-beside-the-controls-they-watch.md)
carries the reasoning.

```
python -m detections.harness.replay check --rules detections/sigma --cases detections/tests/cases
python -m detections.harness.replay match --rules detections/sigma --events some-events.json
python -m detections.harness.replay lint  --rules detections/sigma
```

## The rules and the controls they watch

Every rule here answers a question a control in this repository raises. A
control that is configured is a hope; a control whose failure mode has a
detection with replayed evidence is a control.

| Rule | Fires when | The control it watches | Level |
|------|------------|------------------------|-------|
| `entra/device_code_sign_in_succeeded` | a sign-in completes over the device authorization grant | Conditional Access blocks the device code flow through the authentication flows condition; a success is a gap or an exclusion | high |
| `entra/user_consent_grants_broad_scopes` | a consent grant succeeds with mailbox, file, contact, or directory scopes | user consent is disabled tenant-wide and every grant goes through the API permission approval workflow | high |
| `entra/service_principal_credential_added` | a secret or certificate is added to a service principal or application | app registrations are Terraform-managed and pipelines run on federated credentials; the hygiene runbook expires the rest | medium |
| `entra/service_principal_credential_added_by_application` | the same, and the actor is an application | nothing in this estate lets an application mint credentials for another | high |
| `entra/cross_tenant_access_setting_changed` | a partner or the default cross-tenant settings change, by anyone but the release train | the B2B perimeter is declared and applied by the pipeline identity | high |
| `entra/conditional_access_policy_changed_outside_the_pipeline` | a policy is added, changed, or deleted by anyone but the release train | every policy is a value in a cell and applied by `entra-conditional-access` | high |
| `entra/break_glass_account_sign_in` | either emergency account attempts a sign-in | the accounts are excluded from every policy by construction (ADR 0007), so nothing else sees them | critical |
| `entra/pim_role_setting_changed_outside_the_pipeline` | a role's activation settings change, by anyone but the release train | settings are declared per role and the drift runbook compares nightly | high |
| `entra/legacy_authentication_sign_in_succeeded` | a client that cannot do MFA signs in | CA001 blocks legacy authentication: enforced in the subsidiary, report-only in corp, and this rule is the evidence for promoting it | medium |
| `okta/identity_provider_created_or_changed` | an identity provider is created, updated, or activated, by anyone but the release train | the org's identity providers are the `okta-federation` cell and nothing else (ADR 0022) | high |
| `okta/api_token_created` | an API token is created | the release train's tokens are zone-locked and rotated by a named account; any other token is a question | medium |

Three of the Entra rules and one Okta rule carry a `filter_pipeline` selection
that names the release train's identity (a placeholder service principal id
here, the pipeline service account in Okta) and the condition is `selection
and not filter_pipeline`. That is the whole idea in one line: a change the
pipeline made is a declared change with a plan artifact behind it; the same
change from anywhere else is the finding.

## The event shapes

Field names are the ones the log source itself emits: Microsoft Graph's
`signIns` and `directoryAudits` objects for Entra (`status.errorCode`,
`initiatedBy.app.servicePrincipalId`,
`targetResources.modifiedProperties.newValue`), and the Okta System Log event
for Okta (`eventType`, `outcome.result`, `actor.alternateId`). A rule reads
like the API documentation, and a case file is an event as the API returns
it, so a reviewer can check one against the other without a field mapping in
their head. Renaming fields for a SIEM's schema (`ResultType` for Sentinel,
CIM fields for Splunk) is what a pySigma processing pipeline does at
conversion time, and it is not done here.

## The harness

`harness/sigma.py` loads a rule, checks it says what a rule has to say
(title, a placeholder UUID, status, description, author, date, logsource,
detection with a condition, falsepositives, level, ATT&CK tags), compiles the
detection into a predicate, and refuses what it does not implement rather
than passing silently. The subset: maps as conjunctions, lists as
disjunctions, `|all`, `|contains`, `|startswith`, `|endswith`, `|re`,
`|cidr`, `|exists`, `|lt` through `|gte`, keyword lists, dotted paths through
nested objects and lists, and conditions with `and`, `or`, `not`,
parentheses, and `N of <pattern>`. Aggregations and correlation rules are
refused with a message. `harness/replay.py` is the command line: `check`
replays every case and fails on a wrong verdict, a rule without a case file,
or a case file without both verdicts; `match` prints which rules fire on a
file of events; `lint` loads every rule.

PyYAML is the one dependency outside the standard library, because Sigma is
YAML; the repository's own tools under `tools/` stay standard-library only
(ADR 0018) and this tree is not one of them.

## Adding a rule

1. Write the rule under `sigma/<product>/`, with the next unused placeholder
   UUID (one repeated hex digit) and a `falsepositives` entry that names the
   expected benign source or says `Unknown`.
2. Write `tests/cases/<rule name>.json` with at least one event that fires
   and one that does not, each with a `note` that says what it shows.
3. Run `replay check`. The pull request workflow runs the same command.

## Verification status

Written from the Graph and Okta documentation and from field names seen in
exports, not captured from a live tenant. The 41 case events are hand-written
in the shape the APIs document. What only a live source confirms: the exact
`activityDisplayName` strings Microsoft emits (two rules use `|contains` for
that reason, one because the real string carries a non-ASCII dash), whether
`status.errorCode` arrives as a number or a string in a given export (the
matcher accepts both), and the volume each rule produces, which is what sets
its level in practice.
