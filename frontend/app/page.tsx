"use client";

import { useState, useRef } from "react";
import { motion } from "framer-motion";
import { ImageInput } from "@/components/ui/image-input";

type Message = {
  role: "user" | "assistant" | "prediction" | "summary";
  content?: string;
  image?: string;
  overlay?: string;
  heatmap?: string;
  predicted_class?: string;
  confidence?: number;
};

export default function Home() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  // -------------------------------
  // SEND IMAGE → PREDICTION → XAI → SUMMARY
  // -------------------------------
  const handleSendImage = async (file: File) => {
    setIsLoading(true);

    const localUrl = URL.createObjectURL(file);

    // UI bubble for uploaded image
    setMessages((m) => [...m, { role: "user", image: localUrl }]);

    try {
      // Build form
      const form = new FormData();
      form.append("file", file);

      // 1) Predict
      const predRes = await fetch("http://localhost:8000/predict", {
        method: "POST",
        body: form,
      });

      const pred = await predRes.json();

      // Add prediction bubble
      setMessages((m) => [
        ...m,
        {
          role: "prediction",
          predicted_class: pred.predicted_class,
          confidence: pred.confidence,
          overlay: pred.gradcam_overlay,
          heatmap: pred.gradcam_heatmap,
          content: `Predicted: ${pred.predicted_class}  (${(
            pred.confidence * 100
          ).toFixed(1)}%)`,
        },
      ]);

      // 2) Advice summary
      const advRes = await fetch("http://localhost:8000/advise", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          disease: pred.predicted_class,
          confidence: pred.confidence,
          top_predictions: pred.top_predictions,
        }),
      });

      const adv = await advRes.json();

      setMessages((m) => [
        ...m,
        {
          role: "summary",
          content: adv.advice,
        },
      ]);

      setTimeout(() => inputRef.current?.focus(), 50);
    } catch (err: any) {
      setMessages((m) => [
        ...m,
        { role: "assistant", content: `Error: ${err.message}` },
      ]);
    }

    setIsLoading(false);
  };

  // -------------------------------
  // SEND USER QUESTION → CHAT
  // -------------------------------
  const handleSendMessage = async () => {
    if (!input.trim()) return;

    const text = input.trim();
    setInput("");

    // Add user bubble
    setMessages((m) => [...m, { role: "user", content: text }]);
    setIsLoading(true);

    try {
      // Build chat history
      const history = messages
        .filter((m) => m.role === "assistant" || m.role === "user")
        .map((m) => ({
          role: m.role,
          content: m.content || "",
        }));

      const finalMessages = [
        {
          role: "system",
          content:
            "You are an agricultural crop disease expert. Answer briefly, practically and relevant to the diagnosis.",
        },
        ...history,
        { role: "user", content: text },
      ];

      const res = await fetch("http://localhost:8000/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: finalMessages }),
      });

      const data = await res.json();

      setMessages((m) => [
        ...m,
        { role: "assistant", content: data.reply },
      ]);
    } catch (err: any) {
      setMessages((m) => [
        ...m,
        { role: "assistant", content: `Error: ${err.message}` },
      ]);
    }

    setIsLoading(false);
  };

  // -------------------------------
  // RENDER
  // -------------------------------

  return (
    <div className="min-h-screen bg-zinc-50 dark:bg-black flex flex-col">
      <header className="py-6 text-center">
        <h1 className="text-2xl font-bold text-black dark:text-white">
          AI Crop Disease Assistant
        </h1>
        <p className="text-zinc-600 dark:text-zinc-400">
          Upload a leaf → Get prediction + Grad-CAM → Ask questions
        </p>
      </header>

      <main className="flex-1 max-w-3xl mx-auto w-full px-4 pb-40 space-y-6">
        {messages.map((msg, i) => (
          <motion.div
            key={i}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            className={`flex ${
              msg.role === "user" ? "justify-end" : "justify-start"
            }`}
          >
            {/* USER IMAGE */}
            {msg.image && (
              <div className="bg-green-100 p-3 rounded-xl shadow max-w-xs">
                <img
                  src={msg.image}
                  className="w-48 h-48 rounded-md object-cover"
                />
              </div>
            )}

            {/* PREDICTION + XAI */}
            {msg.role === "prediction" && (
              <div className="bg-blue-50 p-4 rounded-xl shadow max-w-sm text-sm">
                <h3 className="font-semibold text-blue-900">Prediction</h3>
                <p>
                  <b>Disease:</b> {msg.predicted_class}
                </p>
                <p>
                  <b>Confidence:</b>{" "}
                  {(msg.confidence! * 100).toFixed(1)}%
                </p>

                <div className="mt-3 space-y-3">
                  <div>
                    <p className="text-xs text-blue-700 font-semibold mb-1">
                      Grad-CAM Heatmap
                    </p>
                    <img
                      src={`data:image/jpeg;base64,${msg.heatmap}`}
                      className="rounded-md border"
                    />
                  </div>

                  <div>
                    <p className="text-xs text-blue-700 font-semibold mb-1">
                      Grad-CAM Overlay
                    </p>
                    <img
                      src={`data:image/jpeg;base64,${msg.overlay}`}
                      className="rounded-md border"
                    />
                  </div>
                </div>
              </div>
            )}

            {/* SUMMARY */}
            {msg.role === "summary" && (
              <div className="bg-purple-50 dark:bg-purple-900 p-4 rounded-xl shadow max-w-xl whitespace-pre-wrap text-sm">
                {msg.content}
              </div>
            )}

            {/* CHAT RESPONSE */}
            {msg.role === "assistant" && (
              <div className="bg-white dark:bg-gray-800 p-4 rounded-xl shadow max-w-xl whitespace-pre-wrap text-sm">
                {msg.content}
              </div>
            )}

            {/* USER TEXT */}
            {msg.role === "user" && msg.content && (
              <div className="bg-gray-200 dark:bg-gray-700 p-3 rounded-xl max-w-sm text-sm">
                {msg.content}
              </div>
            )}
          </motion.div>
        ))}

        {isLoading && (
          <div className="text-left text-sm">
            <div className="bg-gray-300 dark:bg-gray-700 inline-block px-4 py-2 rounded-xl">
              Thinking...
            </div>
          </div>
        )}
      </main>

      {/* INPUT BAR */}
      <div className="fixed bottom-0 left-0 right-0 bg-zinc-50 dark:bg-black border-t border-gray-300 dark:border-gray-700 py-3 px-4">
        <div className="max-w-3xl mx-auto">

          {/* BEFORE UPLOAD → SHOW IMAGE INPUT */}
          {messages.length === 0 && (
            <div className="max-w-sm mx-auto">
              <ImageInput
                onSend={handleSendImage}
                isLoading={isLoading}
                placeholder="Upload a leaf image..."
              />
            </div>
          )}

          {/* AFTER UPLOAD → SHOW CHAT BAR */}
          {messages.length > 0 && (
            <div className="flex gap-3">
              <input
                ref={inputRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) =>
                  e.key === "Enter" && handleSendMessage()
                }
                placeholder="Ask: How to treat it? Which pesticide? Symptoms?"
                className="flex-1 px-4 py-3 rounded-full border bg-white dark:bg-gray-900 outline-none text-sm"
              />
              <button
                onClick={handleSendMessage}
                disabled={isLoading || !input.trim()}
                className="px-6 py-3 bg-blue-600 text-white rounded-full shadow"
              >
                Send
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
