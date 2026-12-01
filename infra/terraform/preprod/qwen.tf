# ST-01 only. No VM, model download, IAM, firewall or public ingress is provisioned here.
# The null default leaves the deployed service unchanged. Read qwen-private-runtime.md
# before supplying a value; an operator IAP tunnel is NOT a Cloud Run endpoint.
variable "st01_qwen" {
  type = object({
    private_ip         = string
    port               = optional(number, 8080)
    model              = string
    model_sha256       = string
    runtime_build      = string
    network            = string
    subnetwork         = string
    serving_slots      = number
    evidence_reference = string
    timeout_seconds    = optional(number, 20)
    max_tokens         = optional(number, 512)
    reply_max_tokens   = optional(number, 192)
  })
  default     = null
  description = "Verified machine Qwen endpoint and capacity; null disables ST-01 model wiring. No implicit model selection."
  validation {
    condition = var.st01_qwen == null ? true : (
      can(cidrhost("${var.st01_qwen.private_ip}/32", 0)) &&
      can(regex("^(10\\.|172\\.(1[6-9]|2[0-9]|3[01])\\.|192\\.168\\.)", var.st01_qwen.private_ip)) &&
      var.st01_qwen.port >= 1 && var.st01_qwen.port <= 65535 && floor(var.st01_qwen.port) == var.st01_qwen.port &&
      can(regex("^[0-9a-f]{64}$", var.st01_qwen.model_sha256)) &&
      length(var.st01_qwen.model) > 0 && length(var.st01_qwen.model) <= 100 &&
      length(var.st01_qwen.runtime_build) > 0 && length(var.st01_qwen.runtime_build) <= 100 &&
      length(trimspace(var.st01_qwen.network)) > 0 && length(trimspace(var.st01_qwen.subnetwork)) > 0 &&
      length(trimspace(var.st01_qwen.evidence_reference)) > 0 &&
      var.st01_qwen.serving_slots >= 1 && floor(var.st01_qwen.serving_slots) == var.st01_qwen.serving_slots &&
      var.st01_qwen.timeout_seconds > 0 && var.st01_qwen.timeout_seconds <= 20 &&
      var.st01_qwen.max_tokens >= 64 && var.st01_qwen.max_tokens <= 1024 && floor(var.st01_qwen.max_tokens) == var.st01_qwen.max_tokens &&
      var.st01_qwen.reply_max_tokens >= 64 && var.st01_qwen.reply_max_tokens <= 512 && floor(var.st01_qwen.reply_max_tokens) == var.st01_qwen.reply_max_tokens
    )
    error_message = "ST-01 requires a literal RFC1918 endpoint, exact pins, evidence, integer capacity/token limits and at most 20 seconds per inference."
  }
}

locals {
  qwen_enabled = var.st01_qwen != null
  qwen_environment = local.qwen_enabled ? {
    ST01_CONVERSATION_PROVIDER         = "qwen"
    ST01_CONVERSATION_ENDPOINT         = "http://${var.st01_qwen.private_ip}:${var.st01_qwen.port}/v1/chat/completions"
    ST01_CONVERSATION_MODEL            = var.st01_qwen.model
    ST01_CONVERSATION_MODEL_SHA256     = var.st01_qwen.model_sha256
    ST01_CONVERSATION_RUNTIME_BUILD    = var.st01_qwen.runtime_build
    ST01_CONVERSATION_TIMEOUT_SECONDS  = tostring(var.st01_qwen.timeout_seconds)
    ST01_CONVERSATION_MAX_TOKENS       = tostring(var.st01_qwen.max_tokens)
    ST01_CONVERSATION_REPLY_MAX_TOKENS = tostring(var.st01_qwen.reply_max_tokens)
  } : {}
}
