"""Exact synthetic private profile data; no model responses or legacy Knowledge imports."""


def profiles():
    return [
        dict(
            profile_id=key,
            engine="llama_cpp",
            approved=True,
            endpoint=f"http://127.0.0.1:{port}/v1/chat/completions",
            model=f"fixture-{key}",
            model_sha256=digit * 64,
            runtime_build=f"test-only-{key}",
            context_tokens=4096,
            temperature=temperature,
        )
        for key, port, digit, temperature in [
            ("model-a", 18081, "1", 0.0),
            ("model-b", 18082, "2", 0.2),
        ]
    ]
