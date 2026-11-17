terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.60"
    }
  }

  # No backend is committed. Use a backend you control. This module is
  # plan-only in this repository; nothing here has been applied to an account.
}
