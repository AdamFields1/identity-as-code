terraform {
  required_version = ">= 1.9.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.60"
    }
    # The deployment package is built from a source directory at plan time.
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }
}
