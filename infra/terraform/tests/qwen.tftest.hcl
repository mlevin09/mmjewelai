# Run against a temporary module containing only preprod/qwen.tf; no providers/cloud.
run "disabled_by_default" {
  command = plan
  assert {
    condition     = local.qwen_enabled == false && length(local.qwen_environment) == 0
    error_message = "Default must inject no ST-01 environment."
  }
}

run "private_endpoint_and_limits" {
  command = plan
  variables {
    st01_qwen = {
      private_ip         = "10.1.2.3"
      model              = "synthetic-qwen-test-only"
      model_sha256       = "0000000000000000000000000000000000000000000000000000000000000000"
      runtime_build      = "test-only"
      network            = "verified-caller"
      subnetwork         = "verified-subnet"
      serving_slots      = 1
      evidence_reference = "synthetic-test-not-live"
    }
  }
  assert {
    condition = (
      local.qwen_environment.ST01_CONVERSATION_PROVIDER == "qwen" &&
      local.qwen_environment.ST01_CONVERSATION_ENDPOINT == "http://10.1.2.3:8080/v1/chat/completions" &&
      local.qwen_environment.ST01_CONVERSATION_TIMEOUT_SECONDS == "20" &&
      local.qwen_environment.ST01_CONVERSATION_REPLY_MAX_TOKENS == "192"
    )
    error_message = "Private endpoint/pins and bounded execution must reach the backend."
  }
}

run "reject_operator_tunnel" {
  command = plan
  variables {
    st01_qwen = {
      private_ip         = "127.0.0.1"
      model              = "test"
      model_sha256       = "0000000000000000000000000000000000000000000000000000000000000000"
      runtime_build      = "test"
      network            = "test"
      subnetwork         = "test"
      serving_slots      = 1
      evidence_reference = "test"
    }
  }
  expect_failures = [var.st01_qwen]
}

run "reject_over_budget" {
  command = plan
  variables {
    st01_qwen = {
      private_ip         = "10.1.2.3"
      model              = "test"
      model_sha256       = "0000000000000000000000000000000000000000000000000000000000000000"
      runtime_build      = "test"
      network            = "test"
      subnetwork         = "test"
      serving_slots      = 1
      evidence_reference = "test"
      timeout_seconds    = 90
    }
  }
  expect_failures = [var.st01_qwen]
}
