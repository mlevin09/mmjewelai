variable "prompt_enrichment_release_json" {
  type        = string
  description = "Optional exact private Knowledge archive + real qualified release identity; empty preserves disabled runtime."
  default     = ""

  validation {
    condition = var.prompt_enrichment_release_json == "" || try(
      toset(keys(jsondecode(var.prompt_enrichment_release_json))) == toset([
        "package_id", "artifact_version", "contract_version", "runtime_sha256",
        "validation_report_sha256", "object", "object_generation", "object_sha256"
      ]) &&
      jsondecode(var.prompt_enrichment_release_json).contract_version == "1.1.0" &&
      can(regex("^[a-z][a-z0-9_.-]+$", jsondecode(var.prompt_enrichment_release_json).package_id)) &&
      can(regex("^[0-9]+\\.[0-9]+\\.[0-9]+$", jsondecode(var.prompt_enrichment_release_json).artifact_version)) &&
      alltrue([for key in ["runtime_sha256", "validation_report_sha256", "object_sha256"] :
        can(regex("^[0-9a-f]{64}$", jsondecode(var.prompt_enrichment_release_json)[key]))
      ]) &&
      can(regex("^[1-9][0-9]*$", jsondecode(var.prompt_enrichment_release_json).object_generation)) &&
      can(regex("^gs://mmjewellai-preprod-tfstate/knowledge-releases/preprod/[A-Za-z0-9_./-]+\\.zip$", jsondecode(var.prompt_enrichment_release_json).object)),
      false
    )
    error_message = "Knowledge release must bind an exact private preprod archive generation/SHA and real versioned runtime/report."
  }
}

variable "deployment_environment" {
  type        = string
  description = "Deployment environment identity used for resource names and runtime configuration."
  default     = "preprod"

  validation {
    condition     = var.deployment_environment == "preprod"
    error_message = "The preprod stack requires deployment_environment=preprod."
  }
}

variable "project_id" {
  type        = string
  description = "Existing billed GCP project for the selected deployment environment."

  validation {
    condition     = var.project_id == "mmjewellai-preprod"
    error_message = "The preprod stack can target only mmjewellai-preprod."
  }
}

variable "region" {
  type        = string
  description = "Cloud Run, Cloud SQL, queue, and Artifact Registry region."
  default     = "europe-west1"
}

variable "asset_location" {
  type        = string
  description = "Private Asset bucket location."
  default     = "EUROPE-WEST1"
}

variable "web_domain" {
  type        = string
  description = "Exact public web hostname without scheme."
  validation {
    condition     = can(regex("^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])$", var.web_domain)) && !strcontains(var.web_domain, "..")
    error_message = "web_domain must be an exact lower-case DNS hostname without scheme, path, or whitespace."
  }
}

variable "api_domain" {
  type        = string
  description = "Exact public API hostname without scheme."
  validation {
    condition     = can(regex("^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])$", var.api_domain)) && !strcontains(var.api_domain, "..")
    error_message = "api_domain must be an exact lower-case DNS hostname without scheme, path, or whitespace."
  }
}

variable "dns_managed_zone" {
  type        = string
  description = "Existing Cloud DNS managed-zone name; null or empty leaves records to the operator."
  default     = null
  nullable    = true

  validation {
    condition = (
      var.dns_managed_zone == null ||
      var.dns_managed_zone == "" ||
      can(regex("^(?:[a-z]|[a-z][a-z0-9-]{0,61}[a-z0-9])$", var.dns_managed_zone))
    )
    error_message = "dns_managed_zone must be null, empty, or an exact lower-case Cloud DNS managed-zone name."
  }
}

variable "api_image" {
  type        = string
  description = "API Artifact Registry image pinned by sha256 digest."
  validation {
    condition     = can(regex("@sha256:[0-9a-f]{64}$", var.api_image))
    error_message = "api_image must be an immutable sha256 digest reference."
  }
}

variable "worker_image" {
  type        = string
  description = "Worker Artifact Registry image pinned by sha256 digest."
  validation {
    condition     = can(regex("@sha256:[0-9a-f]{64}$", var.worker_image))
    error_message = "worker_image must be an immutable sha256 digest reference."
  }
}

variable "web_image" {
  type        = string
  description = "Web Artifact Registry image pinned by sha256 digest."
  validation {
    condition     = can(regex("@sha256:[0-9a-f]{64}$", var.web_image))
    error_message = "web_image must be an immutable sha256 digest reference."
  }
}

variable "asset_bucket_name" {
  type        = string
  description = "Globally unique private Asset bucket name."
}

variable "artifact_registry_repository" {
  type        = string
  default     = "jewelai-preprod"
  description = "Bootstrap-created Docker repository ID."
}

variable "database_tier" {
  type        = string
  default     = "db-custom-1-3840"
  description = "Measured preprod baseline: smallest dedicated tier; see ADR 0050."
}

variable "database_availability_type" {
  type    = string
  default = "ZONAL"
  validation {
    condition     = contains(["REGIONAL", "ZONAL"], var.database_availability_type)
    error_message = "database_availability_type must be REGIONAL or ZONAL."
  }
}

variable "database_disk_size_gb" {
  type    = number
  default = 20
}

variable "database_disk_autoresize_limit_gb" {
  type    = number
  default = 100
}

variable "database_max_connections" {
  type        = number
  default     = 100
  description = "Must exceed max instances × (pool size + overflow) with operator headroom."
}

variable "database_maintenance_day" {
  type    = number
  default = 7
}

variable "database_maintenance_hour" {
  type    = number
  default = 5
}

variable "db_pool_size" {
  type    = number
  default = 5
}

variable "db_max_overflow" {
  type    = number
  default = 2
}

variable "api_max_instances" {
  type    = number
  default = 5
  validation {
    condition     = var.api_max_instances >= 1 && var.api_max_instances <= 20
    error_message = "api_max_instances must be between 1 and 20."
  }
}

variable "worker_max_instances" {
  type    = number
  default = 2
  validation {
    condition     = var.worker_max_instances >= 1 && var.worker_max_instances <= 10
    error_message = "worker_max_instances must be between 1 and 10."
  }
}

variable "web_max_instances" {
  type    = number
  default = 3
  validation {
    condition     = var.web_max_instances >= 1 && var.web_max_instances <= 20
    error_message = "web_max_instances must be between 1 and 20."
  }
}

variable "api_min_instances" {
  type    = number
  default = 0
}

variable "worker_min_instances" {
  type    = number
  default = 0
}

variable "web_min_instances" {
  type    = number
  default = 0
}

variable "api_concurrency" {
  type    = number
  default = 40
}

variable "web_concurrency" {
  type    = number
  default = 80
}

variable "asset_upload_max_bytes" {
  type        = number
  default     = 20971520
  description = "Validated Asset policy limit (20 MiB by default)."
}

variable "http_max_request_bytes" {
  type        = number
  default     = 22020096
  description = "Raw HTTP body limit; includes 1 MiB of multipart envelope headroom."
}

variable "worker_request_timeout_seconds" {
  type    = number
  default = 300
}

variable "stale_recovery_seconds" {
  type    = number
  default = 1800
}

variable "orphan_retention_seconds" {
  type    = number
  default = 604800
}

variable "task_max_attempts" {
  type    = number
  default = 5
  validation {
    condition     = var.task_max_attempts >= 1 && var.task_max_attempts <= 10
    error_message = "task_max_attempts must be finite and between 1 and 10."
  }
}

variable "task_max_dispatches_per_second" {
  type    = number
  default = 1
  validation {
    condition     = var.task_max_dispatches_per_second > 0 && var.task_max_dispatches_per_second <= 10
    error_message = "task_max_dispatches_per_second must be greater than zero and at most 10."
  }
}

variable "task_max_concurrent_dispatches" {
  type    = number
  default = 2
  validation {
    condition     = var.task_max_concurrent_dispatches >= 1 && var.task_max_concurrent_dispatches <= 10
    error_message = "task_max_concurrent_dispatches must be between 1 and 10."
  }
}

variable "outbox_schedule" {
  type        = string
  default     = "*/5 * * * *"
  description = "Fallback publication within five minutes; immediate API publication is unchanged."
}

variable "stale_recovery_schedule" {
  type        = string
  default     = "2,17,32,47 * * * *"
  description = "Scan every 15 minutes; the 1800-second stale eligibility cutoff is unchanged."
}

variable "asset_reconciliation_schedule" {
  type        = string
  default     = "7,37 * * * *"
  description = "Reconcile every 30 minutes, offset from redrive and recovery to limit SQL peaks."
}

variable "orphan_cleanup_schedule" {
  type    = string
  default = "17 3 * * *"
}

variable "scheduler_time_zone" {
  type    = string
  default = "Etc/UTC"
}

variable "notification_channel_ids" {
  type        = list(string)
  default     = []
  description = "Pre-existing Cloud Monitoring notification-channel resource IDs."
}

variable "api_rate_limit_requests" {
  type    = number
  default = 300
}

variable "api_rate_limit_interval_seconds" {
  type    = number
  default = 60
}

variable "generation_profiles_json" {
  type        = string
  description = "Required non-secret bounded generation profile registry consumed by the API."

  validation {
    condition = (
      can([for profile in jsondecode(var.generation_profiles_json) : tostring(profile.model)]) &&
      length(try(jsondecode(var.generation_profiles_json), [])) > 0
    )
    error_message = "generation_profiles_json must be a non-empty JSON array whose entries contain model identifiers."
  }
}

variable "openai_allowed_models" {
  type        = string
  description = "Optional comma-separated server-side OpenAI image model allowlist; empty disables OpenAI."
  default     = ""

  validation {
    condition = (
      var.openai_allowed_models == "" ||
      (
        can(regex("^[A-Za-z0-9][A-Za-z0-9._-]*(?:,[A-Za-z0-9][A-Za-z0-9._-]*)*$", var.openai_allowed_models)) &&
        length(split(",", var.openai_allowed_models)) == length(toset(split(",", var.openai_allowed_models)))
      )
    )
    error_message = "openai_allowed_models must be empty or contain unique comma-separated exact model identifiers without whitespace."
  }
}

variable "google_generative_language_allowed_models" {
  type        = string
  description = "Required exact Google Generative Language image model allowlist for preproduction."
  default     = "gemini-3.1-flash-lite-image,gemini-3.1-flash-image,gemini-3-pro-image"

  validation {
    condition = var.google_generative_language_allowed_models == (
      "gemini-3.1-flash-lite-image,gemini-3.1-flash-image,gemini-3-pro-image"
    )
    error_message = "The preprod Google allowlist must contain the three reviewed image models in canonical order."
  }
}

variable "google_generative_language_secret_id" {
  type        = string
  description = "Exact Secret Manager secret ID containing the Google Generative Language API key."
  default     = "jewelai-preprod-google-generative-language-api-key"

  validation {
    condition     = var.google_generative_language_secret_id == "jewelai-preprod-google-generative-language-api-key"
    error_message = "The preprod stack requires the existing jewelai-preprod-google-generative-language-api-key secret."
  }
}
variable "st01_conversation_json" {
  description = "Explicit existing conversation registry override; empty retains disabled conversation.json. No secrets."
  type        = string
  default     = ""
  validation {
    condition     = var.st01_conversation_json == "" || can(jsondecode(var.st01_conversation_json).profiles)
    error_message = "Supply JSON with active_profile and profiles."
  }
}

variable "llm_control_enabled" {
  type    = bool
  default = true
}

variable "llm_platform_operator_ids" {
  description = "Existing immutable platform principal UUIDs. Empty denies all."
  type        = list(string)
  default     = []
}

variable "llm_controller_endpoint" {
  description = "Existing private authenticated local host controller, required for any local profiles."
  type        = string
  default     = ""
}

variable "first_turn_knowledge_release_id" {
  description = "Verified explicit published KB2 release; never active or a test fixture."
  type        = string
  default     = "kb-2.1.0"
  validation {
    condition     = var.first_turn_knowledge_release_id != "active"
    error_message = "Use an immutable published release ID."
  }
}

variable "first_turn_knowledge_checksum" {
  description = "Independently verified published KB2 checksum."
  type        = string
  default     = "821f4a8d1e5491fb87085463fedfa2bb8026a11a0992eced91a0ed029a30a288"
  validation {
    condition     = var.first_turn_knowledge_checksum == "" || can(regex("^[0-9a-f]{64}$", var.first_turn_knowledge_checksum))
    error_message = "Use a lowercase SHA256."
  }
}
