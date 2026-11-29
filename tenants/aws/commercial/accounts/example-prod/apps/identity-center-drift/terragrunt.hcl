# AWS commercial partition, account example-prod: identity-center-drift app
# stack cell.
#
# Values only, and few of them. example-prod is the commercial partition's
# Identity Center delegated administrator in this estate, which is why the
# function that reads the instance lives here: the stack discovers the
# instance ARN and the identity store id from the account the cell is
# addressed to, and nothing below carries either. No region (partition.hcl
# supplies us-east-1, the instance's region), no account id (../account.hcl
# addresses the cell), no ARN.
#
# declared_permission_sets is the list of names the commercial
# aws-identity-center cell declares (../../../../aws-identity-center/terragrunt.hcl,
# permission_sets[*].name). The two lists are kept in step by review: a
# permission set added there and not here is a finding on the next run,
# which is the honest failure and the reason the function exists.
#
# The report goes to the identity team's address; a run that finds nothing
# writes its log line and its metric and sends no mail. See
# stacks/apps/aws/identity-center-drift for what it creates and
# docs/adr/0026 for why.
#
# State key (derived by root.hcl):
# aws/commercial/accounts/example-prod/apps/identity-center-drift/terraform.tfstate

include "root" {
  path = find_in_parent_folders("root.hcl")
}

terraform {
  source = "../../../../../../../stacks/apps/aws/identity-center-drift"
}

inputs = {
  environment = "prod"

  declared_permission_sets = [
    "PlatformAdmin",
    "PowerUser",
    "ReadOnly",
    "Billing",
  ]

  report_emails = ["identity-team@example.com"]

  schedule_expression = "rate(1 day)"
  log_retention_days  = 365
}
