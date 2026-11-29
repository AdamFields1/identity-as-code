variable "topics" {
  description = <<-EOT
    SNS topics to manage, keyed by a stable logical name (for example
    "reports"). The key becomes part of the Terraform resource address, so
    renaming a key moves the resource in state. The visible name is "name".

    name                 : the topic name, 1 to 256 characters of letters, digits,
                           hyphens, and underscores.
    display_name         : shown as the sender of email notifications.
    kms_key_arn          : customer managed key the topic encrypts messages with.
                           Required. Publishers use the key under their own role,
                           so each publisher role must be a user of the key
                           (modules/aws/kms-key, user_role_names).
    publisher_role_names : IAM role NAMES in this account that may publish. The
                           topic policy grants sns:Publish to exactly these and
                           denies every request that is not over TLS. At least one.
    email_subscriptions  : addresses to subscribe by email. Each is confirmed by
                           the recipient, which Terraform cannot do, so a new
                           address is pending until someone clicks.
    tags                 : resource tags on the topic.

    Role names may carry a path ("service/deployer"); the module builds the ARN
    with the caller's partition and account id.
  EOT

  type = map(object({
    name                 = string
    display_name         = optional(string)
    kms_key_arn          = string
    publisher_role_names = list(string)
    email_subscriptions  = optional(list(string), [])
    tags                 = optional(map(string), {})
  }))

  validation {
    condition     = alltrue([for t in var.topics : can(regex("^[A-Za-z0-9_-]{1,256}$", t.name))])
    error_message = "Topic names must be 1 to 256 characters of letters, digits, hyphens, and underscores."
  }

  validation {
    condition     = length(distinct([for t in var.topics : t.name])) == length(var.topics)
    error_message = "Topic names must be unique; SNS holds one topic per name per account and region."
  }

  validation {
    condition     = alltrue([for t in var.topics : length(t.publisher_role_names) > 0])
    error_message = "Every topic names at least one publisher role. A topic anyone in the account can publish to is a topic anyone can spoof a report on."
  }

  validation {
    condition = alltrue(flatten([
      for t in var.topics : [for n in t.publisher_role_names : can(regex("^([\\w+=,.@-]+/)*[\\w+=,.@-]{1,64}$", n))]
    ]))
    error_message = "publisher_role_names hold IAM role NAMES, optionally with a path such as service/deployer. \"*\" and ARNs are refused; the module builds the ARN from the caller's account."
  }

  validation {
    condition = alltrue(flatten([
      for t in var.topics : [for e in t.email_subscriptions : can(regex("^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$", e))]
    ]))
    error_message = "email_subscriptions entries must be email addresses."
  }

  validation {
    condition     = alltrue([for t in var.topics : can(regex("^arn:aws[a-z-]*:kms:", t.kms_key_arn))])
    error_message = "kms_key_arn must be a KMS key ARN. A topic without a customer managed key is not a shape this module offers."
  }
}
