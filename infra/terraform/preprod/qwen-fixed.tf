# Protected exact-release input. The existing preprod API identity must already
# have narrowly scoped access to the two versioned secrets before activation.
variable "fixed_qwen" {
  type = object({
    conversation_json = string
    binding_json      = string
    bearer_version    = string
    ca_version        = string
  })
  default = null
  validation {
    condition = var.fixed_qwen == null ? true : (
      can(regex("^[1-9][0-9]{0,11}$", var.fixed_qwen.bearer_version)) &&
      can(regex("^[1-9][0-9]{0,11}$", var.fixed_qwen.ca_version)) &&
      try(jsondecode(var.fixed_qwen.binding_json).credential_version == var.fixed_qwen.bearer_version, false)
    )
    error_message = "Fixed Qwen needs exact private CA and bearer secret versions."
  }
}

locals {
  fixed_qwen_environment = var.fixed_qwen == null ? {} : {
    LLM_FIXED_PROFILE_JSON         = var.fixed_qwen.binding_json
    LLM_RUNTIME_CA_FILE            = "/etc/jewelai/qwen/ca.pem"
    ST01_QWEN_FIXED_BEARER_VERSION = var.fixed_qwen.bearer_version
  }
}
