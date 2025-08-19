# diet_recommendation.py
from __future__ import annotations
import re, json
import streamlit as st
from langchain_ollama import ChatOllama

STRICT_INSTRUCTIONS = (
    "You MUST answer with ONLY a single valid JSON object.\n"
    "- No prose, no markdown, no code fences.\n"
    "- Use double quotes for ALL keys and ALL string values.\n"
    "- Do NOT include trailing commas.\n"
)

def _extract_first_json_block(text: str) -> str:
    """Find the first balanced {...} block, stripping fences and extra text."""
    txt = text.strip()

    # Remove code fences if present
    if txt.startswith("```"):
        # remove first fence
        txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
        # remove closing fence
        txt = re.sub(r"\s*```$", "", txt)

    # Find first { and match to its closing }
    start = txt.find("{")
    if start == -1:
        raise ValueError("No '{' found in response.")
    depth = 0
    end = -1
    for i, ch in enumerate(txt[start:], start=start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i
                break
    if end == -1:
        raise ValueError("Unbalanced braces; could not find end of JSON object.")
    return txt[start : end + 1]

def _clean_json_like(s: str) -> str:
    """Fix common LLM JSON issues: smart quotes, trailing commas."""
    # Replace smart quotes with straight quotes
    s = s.replace("“", '"').replace("”", '"').replace("’", "'")
    # Remove trailing commas before closing } or ]
    s = re.sub(r",\s*(?=[}\]])", "", s)
    return s

class DietRecommender:
    """
    Pure LLM-based diet suggester using a local Ollama model via LangChain.
    - No rule-based fallback
    - No 'no-impact foods' filtering
    - Returns a JSON dict with keys:
        "<Vegetarian|Non-Vegetarian>", "Snacks", "Avoid Foods"
    """

    def __init__(self, model: str = "llama3.2:3b"):
        try:
            self.llm = ChatOllama(model=model)
        except Exception as e:
            st.error(f"Failed to initialize ChatOllama: {e}")
            raise

    def get_suggestion(self, glucose_level: float, period: str, veg_or_nonveg: str) -> dict:
        """
        period: "Breakfast" | "Lunch" | "Dinner"
        veg_or_nonveg: "Vegetarian" | "Non-Vegetarian" (free text accepted)
        """
        prompt = f"""{STRICT_INSTRUCTIONS}
You are a helpful diet planner for diabetic patients.

Based on the blood glucose level of {glucose_level:.2f} mg/dL, suggest a healthy diet plan for {period}.
Provide at least 15 {veg_or_nonveg} meal options and some snack options.
Also mention specific foods to avoid (generally unhealthy for diabetics).

Return your answer exactly as:

{{
  "{veg_or_nonveg}": ["..."],
  "Snacks": ["..."],
  "Avoid Foods": ["..."]
}}
"""

        try:
            response = self.llm.invoke(prompt)
            raw = getattr(response, "content", str(response)).strip()

            block = _extract_first_json_block(raw)
            block = _clean_json_like(block)

            try:
                return json.loads(block)
            except json.JSONDecodeError:
                # As a last resort: convert single-quoted strings to double quotes, then try again
                fixed = re.sub(r"(?<!\\)'", '"', block)
                fixed = _clean_json_like(fixed)
                return json.loads(fixed)

        except json.JSONDecodeError as e:
            st.error(f"Error decoding JSON from LLM response: {e}. The model may not have returned valid JSON.")
            print("JSON Decode Error:", e)
            print("Raw LLM content:", raw)
            return {}
        except Exception as e:
            st.error(f"Error interacting with LLM or parsing response: {e}")
            print("LLM Error:", e)
            return {}
