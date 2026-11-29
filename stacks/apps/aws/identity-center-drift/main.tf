# identity-center-drift app stack
#
# One deployable unit for the scheduled function that checks the Identity
# Center assignment convention from both sides (functions/identity-center-drift,
# docs/adr/0026): the role it runs as, the key everything it writes is
# encrypted with, its log group, its report topic, and the function itself
# with its dead-letter queue and schedule. Order of dependency:
#
#   role -------------> key            (the key policy names the role as a user)
#     |                  |-----------> log group       (encrypted with it)
#     |                  |-----------> topic           (encrypted with it; the role publishes)
#     |                  |-----------> function        (environment and queue under it)
#     |-----------------------------> function        (runs as the role)
#   role's policy names the log group, the queue, and the topic by ARN, built
#   here from the names, so the role can be created before any of them.
#
# This is an app stack, not four catalog entries (docs/adr/0017), because
# the pieces are wired to each other: the key policy names the role, the
# topic policy names the role, the role's policy names the log group, the
# queue, and the topic, and the function's environment names the topic.
# Every resource block is in modules/aws; this directory holds the names,
# the policy, and the wiring.
#
# The function reads the Identity Center instance of the account the cell
# is addressed to, so the cell lives in the account that administers the
# instance (the partition's delegated administrator), and the instance ARN
# and identity store id are discovered here and handed to the function as
# environment, never typed into a cell. The partition's token in the group
# naming convention (COM or GOV) is derived from the provider's partition
# the same way modules/aws/account-assignment derives it, and a partition
# outside those two is refused at plan.
#
# Deliberately NOT managed here: the permission sets and assignments (the
# partition's aws-identity-center cell owns those; this function reads
# them), any alarm on the metrics the function emits (a dashboard or alarm
# is the SIEM's or the account's, and the metric namespace is in the
# function README), and the recipients' confirmation of their subscription.

data "aws_partition" "current" {}

data "aws_caller_identity" "current" {}

data "aws_region" "current" {}

data "aws_ssoadmin_instances" "this" {}

locals {
  partition  = data.aws_partition.current.partition
  account_id = data.aws_caller_identity.current.account_id
  region     = data.aws_region.current.region

  name_prefix    = "${var.app_name}-${var.environment}"
  function_name  = local.name_prefix
  role_name      = "${local.name_prefix}-function"
  key_alias      = local.name_prefix
  log_group_name = "/aws/lambda/${local.name_prefix}"
  topic_name     = "${local.name_prefix}-reports"

  # The instance this account administers, and the partition's token in the
  # naming convention. Both are discovered; neither is a cell value.
  instance_arn      = tolist(data.aws_ssoadmin_instances.this.arns)[0]
  identity_store_id = tolist(data.aws_ssoadmin_instances.this.identity_store_ids)[0]
  instance_id       = element(split("/", local.instance_arn), 1)
  partition_labels  = { "aws" = "COM", "aws-us-gov" = "GOV" }
  partition_label   = lookup(local.partition_labels, local.partition, null)

  # ARNs of what the role's policy names, built from the names so the role
  # is planned before the resources exist and the plan shows the policy in
  # full. The queue name is the function module's convention (<name>-dlq).
  log_group_arn = "arn:${local.partition}:logs:${local.region}:${local.account_id}:log-group:${local.log_group_name}"
  queue_arn     = "arn:${local.partition}:sqs:${local.region}:${local.account_id}:${local.function_name}-dlq"
  topic_arn     = "arn:${local.partition}:sns:${local.region}:${local.account_id}:${local.topic_name}"

  # Read the instance and the identity store, write the log group, the
  # queue, and the topic, and nothing else. The Identity Center actions are
  # scoped to this instance, its permission sets, and account targets; the
  # identity store actions to this store, its groups, and its users.
  function_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ReadIdentityCenterAssignments"
        Effect = "Allow"
        Action = [
          "sso:ListPermissionSets",
          "sso:DescribePermissionSet",
          "sso:ListAccountsForProvisionedPermissionSet",
          "sso:ListAccountAssignments",
        ]
        Resource = [
          local.instance_arn,
          "arn:${local.partition}:sso:::permissionSet/${local.instance_id}/*",
          "arn:${local.partition}:sso:::account/*",
        ]
      },
      {
        Sid    = "ReadIdentityStore"
        Effect = "Allow"
        Action = [
          "identitystore:ListGroups",
          "identitystore:DescribeGroup",
          "identitystore:DescribeUser",
        ]
        Resource = [
          "arn:${local.partition}:identitystore::${local.account_id}:identitystore/${local.identity_store_id}",
          "arn:${local.partition}:identitystore:::group/*",
          "arn:${local.partition}:identitystore:::user/*",
        ]
      },
      {
        Sid      = "WriteOwnLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = ["${local.log_group_arn}:*"]
      },
      {
        Sid      = "PublishReports"
        Effect   = "Allow"
        Action   = ["sns:Publish"]
        Resource = [local.topic_arn]
      },
      {
        Sid      = "DeadLetterOwnFailures"
        Effect   = "Allow"
        Action   = ["sqs:SendMessage"]
        Resource = [local.queue_arn]
      },
    ]
  })

  tags = merge(var.tags, {
    Application = var.app_name
    Environment = var.environment
  })
}
