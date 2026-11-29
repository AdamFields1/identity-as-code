# functions/identity-center-drift

A scheduled function that checks the Identity Center assignment convention
from both sides. Terraform writes assignments from group names
(`AWS-<PARTITION>-<accountId>-<PermissionSetName>`, ADR 0008); this function
reads what the instance holds and says what does not fit: an assignment made
by hand, a convention group with no assignment, a user assigned directly, a
permission set nobody declared. It is the AWS counterpart of the Azure PIM
drift runbook: the governance that cannot be a Terraform resource because it
depends on live data, running on a schedule, producing its own evidence
([ADR 0026](../../docs/adr/0026-identity-center-assignments-are-verified-from-both-sides-by-a-scheduled-function.md)).

| File | What it is |
|------|------------|
| `rules.py` | The convention and the evaluation, pure functions over an `Inventory`. Testable with nothing installed. |
| `handler.py` | The Lambda entry point: collects the inventory through boto3 paginators, evaluates, logs a structured record and an embedded-metric record, publishes an SNS message when there are findings. |
| `../tests/` | pytest with fake clients: every finding code from both directions, pagination, a clean instance, the metric record, the message text, and the environment refusals. |

Deployed by `stacks/apps/aws/identity-center-drift`, which zips this
directory at plan time, runs it as a role scoped to the instance and the
identity store, encrypts its environment and logs under the stack's key,
gives it a dead-letter queue and a report topic, and schedules it. The
function has no knobs of its own beyond the environment the stack sets.

Nothing in this directory writes to Identity Center. Repairing a finding is
a pull request against `tenants/aws/<partition>/aws-identity-center`, or a
person removing what a person added.
