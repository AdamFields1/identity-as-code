# stacks/apps/aws/identity-center-drift

The deployable unit for the scheduled function that checks the Identity
Center assignment convention from both sides
(`functions/identity-center-drift`,
[ADR 0026](../../../../docs/adr/0026-identity-center-assignments-are-verified-from-both-sides-by-a-scheduled-function.md)).
It composes five modules into one plan and one state file:

1. `iam-service-role` creates the role the function runs as, trusting
   Lambda of this account and nothing else, with a policy scoped to the
   instance, its permission sets, account targets, the identity store, and
   the function's own log group, queue, and topic, plus AWS's X-Ray document
   for tracing.
2. `kms-key` creates the key, with the role as its user and CloudWatch Logs
   as a service user.
3. `log-group` creates `/aws/lambda/<app>-<env>` under the key, with
   retention, before the function can create an unencrypted one.
4. `sns-topic` creates the report topic under the key, publishable by the
   role alone, with the cell's email subscriptions.
5. `scheduled-function` zips the function's source at plan time and creates
   the function (one invocation at a time, environment under the key,
   tracing on, JSON logs to the group), its dead-letter queue under the key,
   and the schedule.

Every resource block is in `modules/aws`; this directory holds the names,
the policy, and the wiring.

## Where the cell lives

The function reads the Identity Center instance of the account it runs in,
so the cell is placed under the account that administers the instance, the
partition's delegated administrator:
`tenants/aws/<partition>/accounts/<that account>/apps/identity-center-drift/`.
The instance ARN and identity store id are discovered by the stack and
handed to the function as environment; no cell carries them. The
partition's token in the convention (COM or GOV) is derived from the
provider's partition, and a partition outside those two is refused at plan.

## What the cell says

`environment`; `declared_permission_sets`, the names the partition's
`aws-identity-center` cell declares, which the function compares to what
the instance holds; `report_emails`; and, optionally, `schedule_expression`
(`rate(1 day)`), `report_always` (publish clean reports too), and
`log_retention_days` (365). Nothing else: every name derives from
`app_name` and `environment`.

## What a run produces

A structured log line with the report and an embedded-metric record in
namespace `IdentityAsCode/IdentityCenter` (dimension `Function`; metrics
`UnexpectedAssignments`, `MissingAssignments`, `UserAssignments`,
`UndeclaredPermissionSets`, `DeclaredPermissionSetsAbsent`, `Findings`) on
every run, and an SNS message when there are findings. A run that raises
lands in the dead-letter queue. Repairing a finding is a pull request
against the partition's `aws-identity-center` cell, or a person removing
what a person added; the function writes nothing to Identity Center.

## Inputs

| Name | Type | Description |
|------|------|-------------|
| `region` | `string` | From the partition locator; the instance's region. |
| `app_name` | `string` | Default `identity-center-drift`; the first segment of every name. |
| `environment` | `string` | A name segment, for example `prod`. |
| `declared_permission_sets` | `list(string)` | The permission set names the partition's Identity Center cell declares. |
| `report_emails` | `list(string)` | Email subscriptions to the report topic. |
| `report_always` | `bool` | Publish clean reports too. Default false. |
| `schedule_expression` | `string` | Default `rate(1 day)`. |
| `log_retention_days` | `number` | Default 365. |
| `tags` | `map(string)` | Without Application and Environment, which the stack sets. |

## Outputs

| Name | Description |
|------|-------------|
| `function_name`, `function_arn` | The function. |
| `role_arn` | The role it runs as. |
| `report_topic_arn` | The report topic. |
| `dead_letter_queue_url` | Where a failed run's event lands. |
| `log_group_name` | Where the report and the metric record are written. |
| `kms_key_arn` | The key. |
| `schedule_expression` | When it runs. |
| `partition_label` | COM or GOV, as derived; the precondition that refuses any other partition sits on it. |
| `source_code_hash` | The deployed package's hash. |
