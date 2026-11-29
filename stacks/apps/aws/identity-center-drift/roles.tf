# ---------------------------------------------------------------------------
# The role. Lambda of this account assumes it and nothing else does. It
# carries the inline policy built in main.tf (read the instance and the
# store, write its own log group, queue, and topic) and the AWS managed
# policy X-Ray documents for tracing, which is the one grant that cannot be
# scoped to a resource and is therefore taken from AWS's own document rather
# than written here with a wildcard.
# ---------------------------------------------------------------------------

module "roles" {
  source = "../../../../modules/aws/iam-service-role"

  roles = {
    function = {
      name                 = local.role_name
      description          = "What ${local.function_name} runs as: reads Identity Center and the identity store, writes its own logs, queue, and report topic."
      trust                = { services = ["lambda"] }
      aws_managed_policies = ["AWSXRayDaemonWriteAccess"]
      inline_policy        = local.function_policy
      tags                 = local.tags
    }
  }
}
