# Protected exact-release input. The existing preprod API identity must already
# have narrowly scoped access to the two versioned secrets before activation.
variable "fixed_qwen" {
  type = object({
    conversation_json            = string
    binding_json                 = string
    bearer_version               = string
    ca_version                   = string
    release_receipt_pin_version  = string
    release_operator_pin_version = string
    operator_allowlist_sha256    = string
  })
  default = null
  validation {
    condition = var.fixed_qwen == null ? true : (
      can(regex("^[1-9][0-9]{0,11}$", var.fixed_qwen.bearer_version)) &&
      can(regex("^[1-9][0-9]{0,11}$", var.fixed_qwen.ca_version)) &&
      can(regex("^[1-9][0-9]{0,11}$", var.fixed_qwen.release_receipt_pin_version)) &&
      can(regex("^[1-9][0-9]{0,11}$", var.fixed_qwen.release_operator_pin_version)) &&
      can(regex("^[a-f0-9]{64}$", var.fixed_qwen.operator_allowlist_sha256)) &&
      try(jsondecode(var.fixed_qwen.binding_json).credential_version == var.fixed_qwen.bearer_version, false)
    )
    error_message = "Fixed Qwen needs numeric TLS, bearer and release pin versions plus an operator allowlist digest."
  }
}

locals {
  fixed_qwen_operator_bound = var.fixed_qwen == null ? false : (
    length(var.llm_platform_operator_ids) == 1 &&
    alltrue([for id in var.llm_platform_operator_ids : can(regex("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", id))]) &&
    sha256(jsonencode(var.llm_platform_operator_ids)) == var.fixed_qwen.operator_allowlist_sha256
  )
  fixed_qwen_release_pins = var.fixed_qwen == null ? {} : {
    receipt = {
      secret  = "jewelai-preprod-qwen-release-receipt-sha256"
      version = var.fixed_qwen.release_receipt_pin_version
    }
    operators = {
      secret  = "jewelai-preprod-qwen-release-operators-sha256"
      version = var.fixed_qwen.release_operator_pin_version
    }
  }
  fixed_qwen_job_environment = var.fixed_qwen == null ? {} : {
    LLM_FIXED_PROFILE_JSON           = var.fixed_qwen.binding_json
    LLM_CONTROL_ENABLED              = tostring(var.llm_control_enabled)
    LLM_PLATFORM_OPERATOR_IDS_JSON   = jsonencode(var.llm_platform_operator_ids)
    ST01_CONVERSATION_ACTIVE_PROFILE = local.conversation.active_profile
    ST01_CONVERSATION_PROFILES_JSON  = jsonencode(local.conversation.profiles)
  }
  fixed_qwen_environment = var.fixed_qwen == null ? {} : {
    LLM_FIXED_PROFILE_JSON         = var.fixed_qwen.binding_json
    LLM_RUNTIME_CA_FILE            = "/etc/jewelai/qwen/ca.pem"
    ST01_QWEN_FIXED_BEARER_VERSION = var.fixed_qwen.bearer_version
  }
}


variable "qwen_authority_observer_id" {
  description = "Existing preprod principal for the protected authority read before the first fence."
  type        = string
  default     = ""
  validation {
    condition = var.qwen_authority_observer_id == "" || (
      can(regex("^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$", var.qwen_authority_observer_id))
    )
    error_message = "Authority observer requires one canonical principal UUID."
  }
}

locals {
  qwen_observe_environment = var.qwen_authority_observer_id == "" ? {} : {
    LLM_PREPROD_AUTHORITY_OBSERVER_ID = var.qwen_authority_observer_id
  }
}
