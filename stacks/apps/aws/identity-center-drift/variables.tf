# ---------------------------------------------------------------------------
# Region. Consumed by the Terragrunt-generated provider block, never by
# resources directly. Under accounts/<account-name>/ the partition locator
# supplies it, so an account cell does not have to say it.
# ---------------------------------------------------------------------------

# Consumed by the Terragrunt-generated provider block (tenants/aws/root.hcl), which tflint
# does not see when it lints the stack alone; the stack declares it under the
# contract that root states, and a cell never sets it.
# tflint-ignore: terraform_unused_declarations
variable "region" {
  description = "Region the function and its resources live in, for example us-east-1 or us-gov-west-1. Supplied by tenants/aws/<partition>/partition.hcl for an account cell; a cell that sets it wins. It must be the region of the Identity Center instance."
  type        = string

  validation {
    condition     = can(regex("^[a-z]{2}(-gov)?-[a-z]+-[0-9]$", var.region))
    error_message = "region must be an AWS region name such as us-east-1 or us-gov-west-1."
  }
}

# ---------------------------------------------------------------------------
# Naming. Every resource name derives from app_name and environment, so a
# cell says them once and the function, its role, its key, its log group,
# its queue, and its topic agree by construction.
# ---------------------------------------------------------------------------

variable "app_name" {
  description = "Name of the function, used as the first segment of every resource name: function <app>-<env>, role <app>-<env>-function, key alias <app>-<env>, log group /aws/lambda/<app>-<env>, queue <app>-<env>-dlq, topic <app>-<env>-reports. The stack is this function's; the default is its name."
  type        = string
  default     = "identity-center-drift"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,30}[a-z0-9]$", var.app_name)) && !strcontains(var.app_name, "--")
    error_message = "app_name must be 3 to 32 lowercase letters, digits, and single hyphens, starting with a letter and ending with a letter or digit, so every derived name fits the IAM and Lambda limits."
  }
}

variable "environment" {
  description = "Deployment of the function this cell is, for example prod. A name segment; it selects nothing and no module receives it."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9]{1,12}$", var.environment))
    error_message = "environment must be 1 to 12 lowercase letters and digits, for example prod or dev."
  }
}

# ---------------------------------------------------------------------------
# What the function checks against, and where it reports.
# ---------------------------------------------------------------------------

variable "declared_permission_sets" {
  description = "Names of the permission sets the partition's aws-identity-center cell declares (its permission_sets[*].name values). A permission set in the instance that is not here is a finding; one here that the instance lacks is another."
  type        = list(string)

  validation {
    condition     = length(var.declared_permission_sets) > 0 && alltrue([for n in var.declared_permission_sets : can(regex("^[\\w+=,.@-]{1,32}$", n))])
    error_message = "declared_permission_sets names at least one permission set, each a name of 1 to 32 characters from the permission set name character set, not an ARN."
  }

  validation {
    condition     = length(distinct(var.declared_permission_sets)) == length(var.declared_permission_sets)
    error_message = "declared_permission_sets must not repeat a name."
  }
}

variable "report_emails" {
  description = "Addresses subscribed to the report topic by email. Each confirms itself; a new address is pending until the recipient clicks. Empty means the topic exists with no email subscription, for a cell that subscribes something else by hand."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for e in var.report_emails : can(regex("^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$", e))])
    error_message = "report_emails entries must be email addresses."
  }
}

variable "report_always" {
  description = "Publish a report when there is nothing to report, as well as when there is. False (default) publishes findings only; the structured log line and the metric are written either way."
  type        = bool
  default     = false
}

variable "schedule_expression" {
  description = "When the function runs, as EventBridge accepts it: rate(1 day) by default."
  type        = string
  default     = "rate(1 day)"

  validation {
    condition     = can(regex("^(rate\\([1-9][0-9]* (minute|minutes|hour|hours|day|days)\\)|cron\\([^()]+\\))$", var.schedule_expression))
    error_message = "schedule_expression must be rate(N unit) or cron(...), for example rate(1 day) or cron(0 6 * * ? *)."
  }
}

variable "log_retention_days" {
  description = "Days the function's log events are kept, one of the values CloudWatch Logs accepts. 365 by default: the reports are evidence."
  type        = number
  default     = 365

  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827, 2192, 2557, 2922, 3288, 3653], var.log_retention_days)
    error_message = "log_retention_days must be one of the values CloudWatch Logs accepts: 1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827, 2192, 2557, 2922, 3288, or 3653."
  }
}

variable "tags" {
  description = "Tags applied to every resource. Application and Environment are set by the stack from the names and are refused here so the tags cannot disagree with the names."
  type        = map(string)
  default     = {}

  validation {
    condition     = !contains(keys(var.tags), "Application") && !contains(keys(var.tags), "Environment")
    error_message = "Application and Environment are set by the stack from app_name and environment; do not set them in tags."
  }
}
