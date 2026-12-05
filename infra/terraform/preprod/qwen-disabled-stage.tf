# Deliberately limited to the disabled, explicitly approved foundation.
variable "prepare_qwen_private_route" {
  description = "Reserve the reviewed private lab address and deny traffic on the existing caller VPC. Does not install the NIC, publish listeners, change the API, or activate a model."
  type        = bool
  default     = false
}

resource "google_compute_firewall" "qwen_caller_deny_ingress" {
  count         = var.prepare_qwen_private_route ? 1 : 0
  project       = var.project_id
  name          = "jewelai-preprod-qwen-caller-deny-ingress"
  network       = google_compute_network.stt["caller"].id
  priority      = 900
  direction     = "INGRESS"
  source_ranges = ["0.0.0.0/0"]
  target_tags   = ["jewelai-llm-lab"]

  deny {
    protocol = "all"
  }

  lifecycle {
    precondition {
      condition = (
        var.project_id == "mmjewellai-preprod" &&
        var.region == "europe-west1" &&
        local.stt_enabled &&
        var.st01_qwen == null &&
        var.st01_conversation_json == "" &&
        var.llm_controller_endpoint == "" &&
        var.llm_control_enabled &&
        local.conversation.active_profile == "disabled" &&
        (
          var.fixed_qwen == null ?
          length(local.conversation.profiles) == 0 && length(var.llm_platform_operator_ids) == 0 :
          local.fixed_qwen_operator_bound
        )
      )
      error_message = "Qwen foundation requires the disabled preprod baseline or the exact existing operator bound to the fixed preprod profile."
    }
  }
}

resource "google_compute_firewall" "qwen_caller_deny_egress" {
  count              = var.prepare_qwen_private_route ? 1 : 0
  project            = var.project_id
  name               = "jewelai-preprod-qwen-caller-deny-egress"
  network            = google_compute_network.stt["caller"].id
  priority           = 900
  direction          = "EGRESS"
  destination_ranges = ["0.0.0.0/0"]
  target_tags        = ["jewelai-llm-lab"]

  deny {
    protocol = "all"
  }

  depends_on = [google_compute_firewall.qwen_caller_deny_ingress]
}

resource "google_compute_address" "qwen_caller_ipv4" {
  count        = var.prepare_qwen_private_route ? 1 : 0
  project      = var.project_id
  region       = var.region
  name         = "jewelai-preprod-qwen-caller-ipv4"
  address      = "10.90.0.61"
  address_type = "INTERNAL"
  purpose      = "GCE_ENDPOINT"
  subnetwork   = google_compute_subnetwork.stt["caller"].id
  description  = "Private address reserved for the Qwen lab Dynamic NIC. No service exposure."

  depends_on = [google_compute_firewall.qwen_caller_deny_egress]

  lifecycle {
    precondition {
      condition     = google_compute_subnetwork.stt["caller"].ip_cidr_range == "10.90.0.0/26"
      error_message = "The Qwen private endpoint must use the reviewed existing caller subnet."
    }
  }
}
