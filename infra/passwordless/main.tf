# Password-Free Toolkit — Terraform stack (Taylor directed deploy 2026-12-06)
# App account 589997396938, region us-west-2. Native S3 lockfile remote
# state (use_lockfile) + Secrets Manager secret with optional 30-day
# rotation. Applied by .github/workflows/deploy-passwordless.yml via the
# fleet GitHub Actions OIDC role. The Secrets Manager secret is created
# EMPTY by Terraform (no value in state); real values are seeded later,
# out of band. SSM parameter starts with the template config value.

terraform {
  required_version = ">= 1.10.0"

  backend "s3" {
    bucket       = "taylor-terraform-state-589997396938"
    key          = "passwordless-automation/terraform.tfstate"
    region       = "us-west-2"
    encrypt      = true
    use_lockfile = true
  }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

variable "aws_region" {
  type    = string
  default = "us-west-2"
}

variable "github_repo" {
  type        = string
  description = "Target GitHub repository in ORG/REPO format"
}

variable "github_ref" {
  type        = string
  default     = "refs/heads/main"
  description = "Git ref allowed to assume the OIDC deployment role"
}

variable "ssm_parameter_name" {
  type    = string
  default = "/app/prod/config_endpoint"
}

variable "ssm_parameter_value" {
  type        = string
  sensitive   = true
  description = "Initial config value stored in SSM SecureString"
}

variable "secret_name" {
  type    = string
  default = "app/prod/service_credentials"
}

variable "rotation_lambda_arn" {
  type        = string
  default     = ""
  description = "Optional ARN of a Secrets Manager rotation Lambda function"
}

data "aws_caller_identity" "current" {}

resource "aws_ssm_parameter" "app_config" {
  name  = var.ssm_parameter_name
  type  = "SecureString"
  value = var.ssm_parameter_value

  tags = {
    ManagedBy = "terraform"
    Workflow  = "passwordless-automation"
  }
}

resource "aws_secretsmanager_secret" "service_secret" {
  name                    = var.secret_name
  description             = "Managed runtime credentials for passwordless automation"
  recovery_window_in_days = 7

  tags = {
    ManagedBy = "terraform"
    Workflow  = "passwordless-automation"
  }
}

resource "aws_secretsmanager_secret_rotation" "service_secret_rotation" {
  count               = var.rotation_lambda_arn != "" ? 1 : 0
  secret_id           = aws_secretsmanager_secret.service_secret.id
  rotation_lambda_arn = var.rotation_lambda_arn

  rotation_rules {
    automatically_after_days = 30
  }
}

data "aws_iam_policy_document" "workload_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com", "ecs-tasks.amazonaws.com", "lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "workload_role" {
  name               = "passwordless-workload-role"
  assume_role_policy = data.aws_iam_policy_document.workload_assume_role.json
}

resource "aws_iam_openid_connect_provider" "github" {
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"]
}

data "aws_iam_policy_document" "github_oidc_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    # GitHub sends an ID-based subject claim for Taylor's repos (verified
    # from a live token, 2026-12-06): repo:<owner>@<owner-id>/<repo>@<repo-id>:ref:...
    # The name-based form never matches, so the exact ID-based subject is used.
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:taylorsprecher@321200829/live-servers@1451926927:${var.github_ref}"]
    }
  }
}

resource "aws_iam_role" "github_oidc_role" {
  name               = "github-oidc-deploy-role"
  assume_role_policy = data.aws_iam_policy_document.github_oidc_assume_role.json
}

data "aws_iam_policy_document" "runtime_secrets_read" {
  statement {
    effect  = "Allow"
    actions = ["ssm:GetParameter", "ssm:GetParameters"]
    resources = [
      "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:parameter${var.ssm_parameter_name}"
    ]
  }

  statement {
    effect  = "Allow"
    actions = ["secretsmanager:GetSecretValue"]
    resources = [
      aws_secretsmanager_secret.service_secret.arn
    ]
  }
}

resource "aws_iam_role_policy" "workload_secrets_read" {
  name   = "allow-runtime-secrets-read"
  role   = aws_iam_role.workload_role.id
  policy = data.aws_iam_policy_document.runtime_secrets_read.json
}

resource "aws_iam_role_policy" "github_oidc_secrets_read" {
  name   = "allow-runtime-secrets-read"
  role   = aws_iam_role.github_oidc_role.id
  policy = data.aws_iam_policy_document.runtime_secrets_read.json
}

output "workload_role_arn" {
  value = aws_iam_role.workload_role.arn
}

output "github_oidc_role_arn" {
  value = aws_iam_role.github_oidc_role.arn
}

output "ssm_parameter_arn" {
  value = aws_ssm_parameter.app_config.arn
}

output "secrets_manager_arn" {
  value = aws_secretsmanager_secret.service_secret.arn
}
