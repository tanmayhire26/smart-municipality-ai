import os
import requests
import json
import logging
from abc import ABC, abstractmethod

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("LLMClient")

KB_PATH = os.path.join(os.path.dirname(__file__), "municipal_kb.json")

def load_kb():
    if os.path.exists(KB_PATH):
        try:
            with open(KB_PATH, "r") as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error loading municipal_kb.json: {str(e)}")
    return {}

def find_matching_kb_category(category_name, kb):
    categories = kb.get("categories", {})
    normalized_name = category_name.lower()
    
    # Try exact match
    for k in categories.keys():
        if k.lower() == normalized_name:
            return k
            
    # Try substring match
    for k in categories.keys():
        if k.lower() in normalized_name or normalized_name in k.lower():
            return k
            
    # Special mappings
    if "maintenance" in normalized_name:
        return "Roads Maintenance"
    if "encroach" in normalized_name or "construction" in normalized_name:
        return "Encroachments"
    if "sewer" in normalized_name or "drain" in normalized_name or "pollution" in normalized_name:
        return "Sewerage & Drainage"
    if "light" in normalized_name or "electr" in normalized_name:
        return "Streetlights & Electricity"
    if "water" in normalized_name:
        return "Water Supply leakage"
    if "road" in normalized_name or "pothole" in normalized_name or "street" in normalized_name:
        return "Roads & Potholes"
    if "garbage" in normalized_name or "sanit" in normalized_name or "clean" in normalized_name:
        return "Garbage & Sanitation"
        
    return None

class LLMClient(ABC):
    @abstractmethod
    def verify_complaint(self, title: str, description: str, category: str, file_urls: list, worker_notes: str = None) -> dict:
        """
        Verifies if the complaint is genuine and categorizes it.
        Returns a dict containing validation and estimation fields.
        """
        pass

class OllamaClient(LLMClient):
    def __init__(self, url: str, model: str):
        self.url = url
        self.model = model
        logger.info(f"Ollama Client initialized with url={url}, model={model}")

    def verify_complaint(self, title: str, description: str, category: str, file_urls: list, worker_notes: str = None) -> dict:
        kb = load_kb()
        prompt = f"""
        Analyze the following municipal complaint:
        Title: {title}
        Description: {description}
        Category: {category}
        Attachments: {', '.join(file_urls) if file_urls else 'None'}
        Worker/Inspector Notes: {worker_notes or 'None (Not inspected yet)'}

        Reference Municipal Knowledge Base:
        {json.dumps(kb, indent=2)}

        Determine if this complaint is genuine (a real municipal issue).
        Classify the severity: "low", "medium", "high", or "highest".
        
        Using the baseline estimates in the Knowledge Base:
        1. Calculate "estimated_cost" (in INR, e.g. "₹5,000").
           If worker notes describe specific scope or damage size, adjust this estimate up or down accordingly.
        2. Calculate "estimated_man_hours" (e.g. "8 hours").
           Adjust based on complexity described by the citizen and confirmed by the worker.
        3. Recommend a "suggested_action" incorporating equipment/protocols. If worker notes are present, adapt the action directly based on their field findings.

        Respond ONLY in a valid JSON object matching the following structure:
        {{
            "is_genuine": true,
            "confidence": 0.85,
            "severity": "high",
            "category": "Roads & Potholes",
            "summary": "Short summary...",
            "suggested_action": "Suggested actions and protocols...",
            "estimated_cost": "₹12,000",
            "estimated_man_hours": "12 hours"
        }}
        Do not include markdown or formatting, just raw JSON.
        """
        try:
            response = requests.post(
                f"{self.url}/api/generate",
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json"
                },
                timeout=15
            )
            if response.status_code == 200:
                result_text = response.json().get("response", "")
                data = json.loads(result_text)
                return {
                    "is_genuine": data.get("is_genuine", True),
                    "confidence": float(data.get("confidence", 0.8)),
                    "severity": data.get("severity", "medium").lower(),
                    "category": data.get("category", category),
                    "summary": data.get("summary", f"Issue regarding {category}."),
                    "suggested_action": data.get("suggested_action", "Dispatch investigation team."),
                    "estimated_cost": data.get("estimated_cost", "₹5,000"),
                    "estimated_man_hours": data.get("estimated_man_hours", "8 hours")
                }
        except Exception as e:
            logger.error(f"Error calling Ollama: {str(e)}")
        
        return MockClient().verify_complaint(title, description, category, file_urls, worker_notes)

class GeminiClient(LLMClient):
    def __init__(self, api_key: str):
        import google.generativeai as genai
        genai.configure(api_key=api_key)
        self.model = genai.GenerativeModel('gemini-1.5-flash')
        logger.info("Gemini API Client initialized.")

    def verify_complaint(self, title: str, description: str, category: str, file_urls: list, worker_notes: str = None) -> dict:
        kb = load_kb()
        prompt = f"""
        Analyze this municipal complaint:
        Title: {title}
        Description: {description}
        Category: {category}
        Attachments: {', '.join(file_urls) if file_urls else 'None'}
        Worker/Inspector Notes: {worker_notes or 'None (Not inspected yet)'}

        Reference Municipal Knowledge Base:
        {json.dumps(kb, indent=2)}

        Determine if this complaint is genuine, severity ("low", "medium", "high", or "highest"), and provide:
        - "estimated_cost" (in INR, e.g. "₹5,000") adjusted based on description and worker notes.
        - "estimated_man_hours" (e.g. "6 hours") adjusted based on description and worker notes.
        - "suggested_action" (actions, equipment, protocols).

        Return a JSON object exactly conforming to this:
        {{
            "is_genuine": true/false,
            "confidence": float (0.0 to 1.0),
            "severity": "low/medium/high/highest",
            "category": "category name",
            "summary": "1 sentence summary",
            "suggested_action": "recommended protocol/equipment",
            "estimated_cost": "cost string",
            "estimated_man_hours": "man hours string"
        }}
        Do not include extra text or code block markers. Just JSON.
        """
        try:
            response = self.model.generate_content(prompt)
            text = response.text.strip()
            if text.startswith("```json"):
                text = text[7:]
            if text.endswith("```"):
                text = text[:-3]
            data = json.loads(text.strip())
            return {
                "is_genuine": data.get("is_genuine", True),
                "confidence": float(data.get("confidence", 0.9)),
                "severity": data.get("severity", "medium").lower(),
                "category": data.get("category", category),
                "summary": data.get("summary", f"Issue regarding {category}."),
                "suggested_action": data.get("suggested_action", "Send site investigator."),
                "estimated_cost": data.get("estimated_cost", "₹5,000"),
                "estimated_man_hours": data.get("estimated_man_hours", "8 hours")
            }
        except Exception as e:
            logger.error(f"Error calling Gemini: {str(e)}")
            return MockClient().verify_complaint(title, description, category, file_urls, worker_notes)

class OpenAIClient(LLMClient):
    def __init__(self, api_key: str):
        from openai import OpenAI
        self.client = OpenAI(api_key=api_key)
        logger.info("OpenAI Client initialized.")

    def verify_complaint(self, title: str, description: str, category: str, file_urls: list, worker_notes: str = None) -> dict:
        kb = load_kb()
        prompt = f"""
        Analyze this municipal complaint:
        Title: {title}
        Description: {description}
        Category: {category}
        Attachments: {file_urls}
        Worker/Inspector Notes: {worker_notes or 'None'}

        Reference Municipal Knowledge Base:
        {json.dumps(kb, indent=2)}

        Determine if genuine, severity ("low", "medium", "high", "highest"), and estimate:
        - "estimated_cost" (in INR e.g. "₹5,000")
        - "estimated_man_hours" (e.g. "8 hours")
        - "suggested_action" (actions, equipment, protocols).
        """
        try:
            response = self.client.chat.completions.create(
                model="gpt-3.5-turbo",
                messages=[
                    {"role": "system", "content": "You are a municipal assistant. Respond in JSON with keys: is_genuine (boolean), confidence (float), severity (string), category (string), summary (string), suggested_action (string), estimated_cost (string), estimated_man_hours (string)."},
                    {"role": "user", "content": prompt}
                ],
                response_format={"type": "json_object"}
            )
            content = response.choices[0].message.content
            data = json.loads(content)
            return {
                "is_genuine": data.get("is_genuine", True),
                "confidence": float(data.get("confidence", 0.9)),
                "severity": data.get("severity", "medium").lower(),
                "category": data.get("category", category),
                "summary": data.get("summary", f"Issue regarding {category}."),
                "suggested_action": data.get("suggested_action", "Dispatch investigation team."),
                "estimated_cost": data.get("estimated_cost", "₹5,000"),
                "estimated_man_hours": data.get("estimated_man_hours", "8 hours")
            }
        except Exception as e:
            logger.error(f"Error calling OpenAI: {str(e)}")
            return MockClient().verify_complaint(title, description, category, file_urls, worker_notes)

class MockClient(LLMClient):
    def verify_complaint(self, title: str, description: str, category: str, file_urls: list, worker_notes: str = None) -> dict:
        logger.info("Mock Client called - AI verification skipped/disabled.")
        kb = load_kb()
        
        # Simple genuine/spam detector
        is_genuine = True
        confidence = 0.95
        lowered = (title + " " + description).lower()
        if len(lowered.strip()) < 10 or "spam" in lowered or "test" in lowered or "abcd" in lowered:
            is_genuine = False
            confidence = 0.8
        
        # Match category from KB
        kb_cat_key = find_matching_kb_category(category, kb)
        if kb_cat_key:
            cat_data = kb["categories"][kb_cat_key]
            base_cost = cat_data["base_cost_inr"]
            base_hours = cat_data["base_man_hours"]
            cost_mult = cat_data.get("cost_multiplier_high_severity", 2.0)
            equipment = cat_data["equipment"]
            protocols = cat_data["protocols"]
        else:
            fallback = kb.get("default_fallback", {
                "base_cost_inr": 5000,
                "base_man_hours": 8,
                "equipment": ["Standard tool set"],
                "protocols": ["Inspect site conditions."]
            })
            base_cost = fallback["base_cost_inr"]
            base_hours = fallback["base_man_hours"]
            cost_mult = 1.5
            equipment = fallback.get("equipment", ["Standard Tool Kit"])
            protocols = fallback.get("protocols", ["Conduct visual inspection upon site arrival."])

        # Heuristic severity classifier
        severity = "medium"
        if is_genuine:
            if kb_cat_key in ["Sewerage & Drainage", "Water Supply leakage"]:
                severity = "high"
            
            urgent_keywords = ["burst", "leak", "flood", "accident", "hazard", "danger", "falling", "injury", "broken wire", "open wire", "emergency"]
            if any(kw in lowered for kw in urgent_keywords):
                severity = "highest"
            elif len(lowered.strip()) < 30 and kb_cat_key not in ["Sewerage & Drainage", "Water Supply leakage"]:
                severity = "low"
        else:
            severity = "low"

        # Apply multiplier if high/highest severity
        if severity == "high":
            base_cost = int(base_cost * cost_mult)
            base_hours = int(base_hours * 1.5)
        elif severity == "highest":
            base_cost = int(base_cost * cost_mult * 1.5)
            base_hours = int(base_hours * 2.0)
        elif severity == "low":
            base_cost = int(base_cost * 0.7)
            base_hours = int(base_hours * 0.7)

        # Worker notes adjustment
        notes_applied_msg = ""
        if worker_notes:
            notes_lower = worker_notes.lower()
            if any(w in notes_lower for w in ["large", "severe", "complex", "collapsed", "major", "worse", "extensive"]):
                base_cost = int(base_cost * 1.4)
                base_hours = int(base_hours * 1.4)
                notes_applied_msg = " (Estimate increased due to severe site damage reported by inspector)"
            elif any(w in notes_lower for w in ["minor", "simple", "easy", "small", "quick"]):
                base_cost = int(base_cost * 0.8)
                base_hours = int(base_hours * 0.8)
                notes_applied_msg = " (Estimate decreased due to minor issue size reported by inspector)"
            else:
                notes_applied_msg = " (Estimate refined based on inspector notes)"

        attachment_msg = f"with {len(file_urls)} attachment(s)" if file_urls else "without attachments"
        summary = f"Citizen reported {category}: '{title}' ({attachment_msg})."
        
        if is_genuine:
            suggested_action = f"Deploy protocols: {', '.join(protocols)}. Required equipment: {', '.join(equipment)}."
            if worker_notes:
                suggested_action += f" [Inspector notes applied: '{worker_notes}']"
        else:
            suggested_action = "Reject or archive complaint as invalid/test request."

        # Format final values
        estimated_cost = f"₹{base_cost:,}{notes_applied_msg}"
        estimated_man_hours = f"{base_hours} hours"

        return {
            "is_genuine": is_genuine,
            "confidence": confidence,
            "severity": severity,
            "category": category,
            "summary": summary,
            "suggested_action": suggested_action,
            "estimated_cost": estimated_cost,
            "estimated_man_hours": estimated_man_hours
        }

def get_llm_client(provider: str, config: dict) -> LLMClient:
    p = provider.lower()
    if p == "ollama":
        return OllamaClient(url=config.get("OLLAMA_URL"), model=config.get("OLLAMA_MODEL", "qwen"))
    elif p == "gemini" and config.get("GEMINI_API_KEY"):
        return GeminiClient(api_key=config.get("GEMINI_API_KEY"))
    elif p == "openai" and config.get("OPENAI_API_KEY"):
        return OpenAIClient(api_key=config.get("OPENAI_API_KEY"))
    else:
        return MockClient()
