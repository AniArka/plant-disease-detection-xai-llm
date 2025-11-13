# main.py
import io
import os
import base64
import pickle
from typing import List

import torch
import torch.nn as nn
import torch.nn.functional as F
from torchvision import models, transforms
from PIL import Image

import cv2
import numpy as np

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from huggingface_hub import InferenceClient
from dotenv import load_dotenv
import uvicorn

# INITIAL SETUP

load_dotenv()

app = FastAPI(title="AI Plant Disease Detector + XAI + LLM Advice")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

MODEL_LOADED = False
model = None
class_labels = None

# LOAD MODEL + LABELS

def load_model_and_classes(model_path: str):
    global model, class_labels, MODEL_LOADED
    
    checkpoint = torch.load(model_path, map_location="cpu")

    if "class_names" in checkpoint:
        class_labels = checkpoint["class_names"]
    else:
        with open("labels1.pkl", "rb") as f:
            class_labels = pickle.load(f)

    # Base model
    model_resnet = models.resnet50(weights=None)
    model_resnet.fc = nn.Sequential(
        nn.Linear(model_resnet.fc.in_features, 512),
        nn.ReLU(),
        nn.Dropout(0.3),
        nn.Linear(512, len(class_labels))
    )

    model_resnet.load_state_dict(checkpoint["model_state_dict"])
    model_resnet.to(device)
    model_resnet.eval()

    print("Model in GPU:", next(model_resnet.parameters()).is_cuda)

    globals()["model"] = model_resnet
    globals()["MODEL_LOADED"] = True
    print("✅ Model loaded successfully!")


try:
    load_model_and_classes("plant_disease_cnn_resnet (3).pth")
except Exception as e:
    print("❌ Model load error:", e)

# TRANSFORMS

transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(
        mean=[0.485, 0.456, 0.406],
        std=[0.229, 0.224, 0.225]
    )
])

# OPTIMIZED GRAD-CAM IMPLEMENTATION


def generate_gradcam(image_tensor, class_idx):
    """
    Stable Grad-CAM for ResNet50 with safe hook layers.
    Fixes:
    - BN backward in-place crash
    - view modification errors
    - PyTorch>=2 compatibility
    """
    # Pick best layer
    if hasattr(model.layer4[-1], "conv3"):
        target_layer = model.layer4[-1].conv3
    else:
        target_layer = model.layer4[-1].relu

    device = image_tensor.device
    conv_outputs = []
    grad_outputs = []

    # Forward hook
    def forward_hook(module, inp, out):
        conv_outputs.append(out)

    # Backward hook (NOT full backward hook)
    def backward_hook(module, grad_in, grad_out):
        grad_outputs.append(grad_out[0])

    fh = target_layer.register_forward_hook(forward_hook)
    bh = target_layer.register_backward_hook(backward_hook)

    try:
        # Forward
        output = model(image_tensor)
        model.zero_grad()

        # Backward for target class
        score = output[0, class_idx]
        score.backward(retain_graph=True)

        # Extract tensors
        conv = conv_outputs[0][0]      # [C,H,W]
        grads = grad_outputs[0][0]     # [C,H,W]

        conv = conv.to(device)
        grads = grads.to(device)

        # Compute weights
        weights = grads.mean(dim=(1, 2))  # [C]

        # Weighted sum
        cam = torch.sum(weights[:, None, None] * conv, dim=0)
        cam = F.relu(cam)

        # Normalize
        cam -= cam.min()
        cam /= cam.max() + 1e-8

        # Convert to uint8 heatmap
        cam_np = cam.detach().cpu().numpy()
        cam_np = cv2.resize(cam_np, (224, 224))

        heatmap = cv2.applyColorMap((cam_np * 255).astype(np.uint8), cv2.COLORMAP_JET)
        heatmap = cv2.cvtColor(heatmap, cv2.COLOR_BGR2RGB)

        return heatmap

    finally:
        fh.remove()
        bh.remove()



def overlay_heatmap(original: Image.Image, heatmap):
    original = original.resize((224, 224))
    orig_np = np.array(original)
    return cv2.addWeighted(orig_np, 0.55, heatmap, 0.45, 0)


def encode_image_to_base64(img_np):
    _, buffer = cv2.imencode(".jpg", img_np)
    return base64.b64encode(buffer).decode("utf-8")

# MODEL PREDICTION

def predict_image(image: Image.Image):
    if image.mode != "RGB":
        image = image.convert("RGB")

    img_tensor = transform(image).unsqueeze(0).to(device)

    # Predict
    with torch.no_grad():
        logits = model(img_tensor)
        probs = F.softmax(logits, dim=1)[0]

    confidence, class_idx = torch.max(probs, 0)
    class_idx = int(class_idx)
    class_name = class_labels[class_idx]
    confidence = float(confidence)

    # Top 3
    topk_prob, topk_ids = torch.topk(probs, 3)
    top_predictions = [
        {
            "class": class_labels[int(topk_ids[i])],
            "probability": float(topk_prob[i])
        }
        for i in range(3)
    ]

    # Grad-CAM
    heatmap = generate_gradcam(img_tensor, class_idx)
    overlay = overlay_heatmap(image, heatmap)

    return {
        "predicted_class": class_name,
        "confidence": confidence,
        "top_predictions": top_predictions,
        "gradcam_heatmap": encode_image_to_base64(heatmap),
        "gradcam_overlay": encode_image_to_base64(overlay)
    }

# LLM ADVICE

HF_TOKEN = os.getenv("HF_TOKEN")
client = InferenceClient(token=HF_TOKEN)

class AdviceRequest(BaseModel):
    disease: str
    confidence: float
    top_predictions: list

@app.post("/advise")
async def advise(req: AdviceRequest):
    disease = req.disease.lower()

    # HARD RULE – if healthy:
    if "healthy" in disease:
        return {
            "advice": (
                "**The leaf is healthy.**\n\n"
                "No disease detected.\n"
                "• Maintain regular watering\n"
                "• Ensure proper sunlight\n"
                "• No pesticides or treatment needed\n"
                "• Monitor weekly for any changes"
            )
        }

    # IF NOT HEALTHY → LLM IS ALLOWED
    prompt = f"""
You are an agricultural expert.

Disease detected: {req.disease}
Model confidence: {req.confidence*100:.1f}%

STRICT RULES:
- If the word 'healthy' appears, reply ONLY: 'The leaf is healthy. No treatment needed.'
- For any actual disease, give information ONLY for that disease.

Reply in this EXACT FORMAT:

1. About the disease
2. Visual symptoms
3. Immediate treatment
4. India-safe pesticides (3-5)
5. Precautions
6. Prevention
7. Severity (Low/Medium/High)
"""

    response = client.chat.completions.create(
        model="meta-llama/Llama-3.1-8B-Instruct",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=500,
    )

    return {"advice": response.choices[0].message["content"]}


# CHAT FOR FOLLOW-UP QUESTIONS

class ChatRequest(BaseModel):
    messages: list

@app.post("/chat")
async def chat(req: ChatRequest):
    response = client.chat.completions.create(
        model="meta-llama/Llama-3.1-8B-Instruct",
        messages=req.messages,
        max_tokens=250,
    )
    return {"reply": response.choices[0].message["content"]}

# PREDICT ROUTE

@app.post("/predict")
async def predict(file: UploadFile = File(...)):
    if not MODEL_LOADED:
        raise HTTPException(status_code=500, detail="Model not loaded")

    image = Image.open(io.BytesIO(await file.read()))
    return { "success": True, **predict_image(image) }

# ROOT

@app.get("/")
def home():
    return {"status": "running", "model_loaded": MODEL_LOADED}


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
