terraform {
  required_version = ">= 1.9.0"

  required_providers {
    azuread = {
      source  = "hashicorp/azuread"
      version = "~> 3.0"
    }
    # The cross-tenant access policy has no azuread resource. The Microsoft Graph
    # provider PATCHes the policy objects directly; it reads the same ARM_*
    # environment as azuread and needs no provider block of its own.
    msgraph = {
      source  = "Microsoft/msgraph"
      version = "~> 0.6"
    }
  }
}
