# Password-Free Toolkit — rotation Lambda deployment (companion to main.tf).
# Deploys rotate_secret.py as the Secrets Manager rotation Lambda with its
# IAM role and the Secrets Manager invoke permission. Applied together with
# main.tf by .github/workflows/deploy-passwordless.yml (Taylor, 2026-12-06).
# Note: main.tf's aws_secretsmanager_secret_rotation stays count=0 unless
# TF_VAR_rotation_lambda_arn is set; this file's output is the ARN to feed it.

data "archive_file" "rotator_zip" {
  type        = "zip"
  source_file = "${path.module}/rotate_secret.py"
  output_path = "${path.module}/rotate_secret.zip"
}

data "aws_iam_policy_document" "rotator_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "rotator_role" {
  name               = "secretsmanager-api-key-rotator-role"
  assume_role_policy = data.aws_iam_policy_document.rotator_assume_role.json
}

data "aws_iam_policy_document" "rotator_policy" {
  statement {
    effect    = "Allow"
    actions   = ["secretsmanager:GetRandomPassword"]
    resources = ["*"]
  }

  statement {
    effect = "Allow"
    actions = [
      "secretsmanager:DescribeSecret",
      "secretsmanager:GetSecretValue",
      "secretsmanager:PutSecretValue",
      "secretsmanager:UpdateSecretVersionStage",
    ]
    resources = [aws_secretsmanager_secret.service_secret.arn]
  }
}

resource "aws_iam_role_policy" "rotator_permissions" {
  name   = "rotator-secretsmanager-access"
  role   = aws_iam_role.rotator_role.id
  policy = data.aws_iam_policy_document.rotator_policy.json
}

resource "aws_iam_role_policy_attachment" "rotator_basic_logs" {
  role       = aws_iam_role.rotator_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_lambda_function" "api_key_rotator" {
  filename         = data.archive_file.rotator_zip.output_path
  source_code_hash = data.archive_file.rotator_zip.output_base64sha256
  function_name    = "secretsmanager-custom-api-key-rotator"
  role             = aws_iam_role.rotator_role.arn
  handler          = "rotate_secret.lambda_handler"
  runtime          = "python3.12"
  timeout          = 15
}

resource "aws_lambda_permission" "allow_secretsmanager" {
  statement_id  = "AllowSecretsManagerInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api_key_rotator.function_name
  principal     = "secretsmanager.amazonaws.com"
  source_arn    = aws_secretsmanager_secret.service_secret.arn
}

output "rotation_lambda_arn" {
  value = aws_lambda_function.api_key_rotator.arn
}
