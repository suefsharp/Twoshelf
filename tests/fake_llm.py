class FakeLLM:
    def __init__(self, *, fail: bool = False):
        self.fail = fail

    def __call__(self, prompt: str) -> str:
        if self.fail:
            raise RuntimeError("Simulated model failure")
        return prompt
