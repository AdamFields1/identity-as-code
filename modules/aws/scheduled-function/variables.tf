variable "functions" {
  description = <<-EOT
    Scheduled Lambda functions to manage, keyed by a stable logical name (for
    example "drift"). The key becomes part of the Terraform resource address, so
    renaming a key moves the resource in state. The visible name is "name".

    name                : the function name, 1 to 64 characters of letters, digits,
                          hyphens, and underscores. Also the name of the schedule
                          rule, and "<name>-dlq" is the dead-letter queue, so a
                          caller can build the queue's ARN before it exists.
    description         : shown in the console next to the function.
    source_dir          : directory holding the code, zipped at plan time with
                          __pycache__ and tests excluded. The hash of the zip is
                          the function's source_code_hash, so a code change is a
                          plan diff.
    handler             : "<module>.<function>", for example handler.lambda_handler.
    runtime             : python3.12 or python3.13. The allowlist is the catalog.
    architecture        : arm64 (default) or x86_64.
    memory_mb           : 128 to 10240.
    timeout_seconds     : 1 to 900.
    role_arn            : the execution role, created by modules/aws/iam-service-role
                          with trust.services = ["lambda"]. The role needs
                          logs:CreateLogStream and logs:PutLogEvents on the log group,
                          sqs:SendMessage on "<name>-dlq", and whatever the code does.
    kms_key_arn         : customer managed key that encrypts the environment variables
                          at rest and the dead-letter queue. The role must be a user
                          of the key (modules/aws/kms-key, user_role_names).
    log_group_name      : an existing log group the function writes to (modules/aws/
                          log-group), in JSON format. Named here rather than created,
                          because the group carries the key and the retention and
                          the function must not create an unencrypted one of its own.
    environment         : plain configuration as environment variables. Keys that look
                          like a secret (SECRET, PASSWORD, TOKEN, API_KEY, CREDENTIAL,
                          PRIVATE_KEY) are refused: a secret is read at run time from
                          Parameter Store or Secrets Manager by the role, never
                          written into a function's configuration.
    schedule_expression : rate(...) or cron(...), as EventBridge accepts them.
    tags                : resource tags on the function, the queue, and the rule.

    Fixed for every function: reserved concurrency 1 (a scheduled check runs
    once at a time), X-Ray tracing active, a dead-letter queue encrypted with
    the key and keeping failed events for fourteen days, JSON structured logs
    to the named group, and no VPC (the function talks to AWS APIs; a function
    that needs a VPC is a different shape).
  EOT

  type = map(object({
    name                = string
    description         = optional(string, "Managed by Terraform.")
    source_dir          = string
    handler             = string
    runtime             = optional(string, "python3.12")
    architecture        = optional(string, "arm64")
    memory_mb           = optional(number, 256)
    timeout_seconds     = optional(number, 300)
    role_arn            = string
    kms_key_arn         = string
    log_group_name      = string
    environment         = optional(map(string), {})
    schedule_expression = string
    tags                = optional(map(string), {})
  }))

  validation {
    condition     = alltrue([for f in var.functions : can(regex("^[A-Za-z0-9_-]{1,60}$", f.name))])
    error_message = "Function names must be 1 to 60 characters of letters, digits, hyphens, and underscores, leaving room for the -dlq suffix inside the queue name limit."
  }

  validation {
    condition     = length(distinct([for f in var.functions : f.name])) == length(var.functions)
    error_message = "Function names must be unique; Lambda holds one function per name per region."
  }

  validation {
    condition     = alltrue([for f in var.functions : contains(["python3.12", "python3.13"], f.runtime)])
    error_message = "runtime must be python3.12 or python3.13. The allowlist is the catalog: a runtime that is not on it has not been reviewed for this repository."
  }

  validation {
    condition     = alltrue([for f in var.functions : contains(["arm64", "x86_64"], f.architecture)])
    error_message = "architecture must be arm64 or x86_64."
  }

  validation {
    condition     = alltrue([for f in var.functions : f.memory_mb >= 128 && f.memory_mb <= 10240 && floor(f.memory_mb) == f.memory_mb])
    error_message = "memory_mb must be a whole number from 128 to 10240."
  }

  validation {
    condition     = alltrue([for f in var.functions : f.timeout_seconds >= 1 && f.timeout_seconds <= 900 && floor(f.timeout_seconds) == f.timeout_seconds])
    error_message = "timeout_seconds must be a whole number from 1 to 900."
  }

  validation {
    condition     = alltrue([for f in var.functions : can(regex("^[A-Za-z0-9_.-]+\\.[A-Za-z0-9_]+$", f.handler))])
    error_message = "handler must be <module>.<function>, for example handler.lambda_handler."
  }

  validation {
    condition     = alltrue([for f in var.functions : can(regex("^(rate\\([1-9][0-9]* (minute|minutes|hour|hours|day|days)\\)|cron\\([^()]+\\))$", f.schedule_expression))])
    error_message = "schedule_expression must be rate(N unit) or cron(...) as EventBridge accepts them, for example rate(1 day) or cron(0 6 * * ? *)."
  }

  validation {
    condition = alltrue(flatten([
      for f in var.functions : [for k in keys(f.environment) : can(regex("^[A-Za-z_][A-Za-z0-9_]*$", k)) && !can(regex("(?i)(SECRET|PASSWORD|TOKEN|API_KEY|CREDENTIAL|PRIVATE_KEY)", k))]
    ]))
    error_message = "environment keys are identifiers (letters, digits, underscores) and never look like a secret (SECRET, PASSWORD, TOKEN, API_KEY, CREDENTIAL, PRIVATE_KEY). A secret is read at run time by the role, not written into the function."
  }

  validation {
    condition     = alltrue([for f in var.functions : can(regex("^arn:aws[a-z-]*:kms:", f.kms_key_arn))])
    error_message = "kms_key_arn must be a KMS key ARN."
  }

  validation {
    condition     = alltrue([for f in var.functions : can(regex("^arn:aws[a-z-]*:iam::[0-9]{12}:role/", f.role_arn))])
    error_message = "role_arn must be an IAM role ARN."
  }
}
