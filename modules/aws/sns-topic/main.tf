# SNS topics, keyed by the caller's logical name.
#
# A topic is where a scheduled check's report goes, so the two things that
# decide whether a report can be trusted are fixed here: who may publish to
# it (the roles the caller names, and nothing else in the account, because a
# topic the account can publish to is a topic anyone can put a clean report
# on), and that it is encrypted under a customer managed key whose policy
# names those same roles. Every request not over TLS is denied.
#
# The Allow for the publishers is not what keeps the rest of the account
# out. Inside one account, an Allow in a caller's own identity policy is
# enough to publish to a topic whose policy says nothing about them, so a
# role with sns:Publish on * could post a clean report. The explicit Deny
# below, on every principal whose ARN is not one of the publishers, is the
# statement that makes "publishers only" true; aws:PrincipalArn is the role
# ARN for an assumed-role session, so a session of a named role passes and
# everything else, services included, is refused.
#
# Email subscriptions are offered because a report somebody reads is the
# point; each address confirms itself, which Terraform cannot do, so a new
# subscription is pending until the recipient clicks.

data "aws_partition" "current" {}

data "aws_caller_identity" "current" {}

locals {
  partition  = data.aws_partition.current.partition
  account_id = data.aws_caller_identity.current.account_id

  publisher_arns = {
    for k, t in var.topics : k => [for n in t.publisher_role_names : "arn:${local.partition}:iam::${local.account_id}:role/${n}"]
  }

  subscriptions = merge([
    for k, t in var.topics : { for e in t.email_subscriptions : "${k}|${e}" => { topic = k, endpoint = e } }
  ]...)
}

resource "aws_sns_topic" "this" {
  for_each = var.topics

  name              = each.value.name
  display_name      = each.value.display_name
  kms_master_key_id = each.value.kms_key_arn
  tags              = each.value.tags
}

data "aws_iam_policy_document" "topic" {
  for_each = var.topics

  statement {
    sid       = "PublishersOnly"
    effect    = "Allow"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.this[each.key].arn]

    principals {
      type        = "AWS"
      identifiers = local.publisher_arns[each.key]
    }
  }

  statement {
    sid       = "DenyPublishFromNonPublishers"
    effect    = "Deny"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.this[each.key].arn]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "ArnNotEquals"
      variable = "aws:PrincipalArn"
      values   = local.publisher_arns[each.key]
    }
  }

  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["sns:*"]
    resources = [aws_sns_topic.this[each.key].arn]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_sns_topic_policy" "this" {
  for_each = var.topics

  arn    = aws_sns_topic.this[each.key].arn
  policy = data.aws_iam_policy_document.topic[each.key].json
}

resource "aws_sns_topic_subscription" "email" {
  for_each = local.subscriptions

  topic_arn = aws_sns_topic.this[each.value.topic].arn
  protocol  = "email"
  endpoint  = each.value.endpoint
}
