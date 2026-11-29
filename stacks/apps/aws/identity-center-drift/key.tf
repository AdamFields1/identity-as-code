# ---------------------------------------------------------------------------
# The key. The function's role is its user, which covers the environment
# variables Lambda decrypts as the role, the queue SQS encrypts as the
# sender, and the topic SNS encrypts as the publisher; CloudWatch Logs is a
# service user so the log group can be encrypted with it. The role name is
# taken from the roles module's output so the role is created before the
# key, as the orders-api stack does and for the same reason.
# ---------------------------------------------------------------------------

module "key" {
  source = "../../../../modules/aws/kms-key"

  keys = {
    app = {
      alias           = local.key_alias
      description     = "Encrypts the ${local.function_name} environment, dead-letter queue, report topic, and log group."
      user_role_names = [module.roles.roles["function"].name]
      service_users   = ["logs"]
      tags            = local.tags
    }
  }
}
