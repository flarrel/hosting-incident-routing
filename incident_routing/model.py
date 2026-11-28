import hashlib
import io
from pathlib import Path

import torch

from .alerts import QUEUES, features

MODEL_FORMAT = 1


def network():
    return torch.nn.Sequential(torch.nn.Linear(5, 12), torch.nn.ReLU(), torch.nn.Linear(12, len(QUEUES)))


class Router:
    def __init__(self, path):
        contents = Path(path).read_bytes()
        artifact = torch.load(io.BytesIO(contents), map_location="cpu", weights_only=True)
        threshold = artifact["threshold"]
        if artifact["format"] != MODEL_FORMAT or not 0 < threshold <= 1:
            raise ValueError("Unsupported model format or threshold.")
        self.model = network()
        self.model.load_state_dict(artifact["parameters"])
        if any(not tensor.isfinite().all().item() for tensor in self.model.parameters()):
            raise ValueError("Model contains non-finite weights.")
        self.model.eval()
        self.threshold = threshold
        self.version = hashlib.sha256(contents).hexdigest()[:12]

    @torch.inference_mode()
    def predict(self, alert):
        probabilities = self.model(torch.tensor(features(alert), dtype=torch.float32)).softmax(dim=0)
        confidence, index = probabilities.max(dim=0)
        score = confidence.item()
        return {
            "recommendation": QUEUES[index.item()] if score >= self.threshold else None,
            "confidence": round(score, 4),
            "model_version": self.version,
            "routing_reason": "recommended" if score >= self.threshold else "low_confidence",
        }
