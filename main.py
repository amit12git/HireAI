from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import json, asyncio
from openai import OpenAI
import re

def parse_json_safe(text):
    try:
        # remove ```json blocks
        text = re.sub(r'^```[\w]*\n?', '', text)
        text = re.sub(r'\n?```$', '', text)

        start = text.find("{")
        end = text.rfind("}") + 1

        if start != -1 and end != -1:
            return json.loads(text[start:end])

    except Exception as e:
        print("Parse error:", e)

    return {"winner": "unknown", "reason": text}
app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

AI_MODELS = ["gpt-3.5-turbo", "gpt-4o-mini"]

class PromptRequest(BaseModel):
    job: str
    task: str
    models: list[str]

# ---------- HELPERS ----------

def get_client(api_key):
    return OpenAI(api_key=api_key)

def extract_tasks(md_text):
    try:
        content = md_text.split("## TASKS_JSON_START")[1].split("## TASKS_JSON_END")[0]
        return json.loads(content.strip())
    except:
        return []

def remove_tasks_section(md_text):
    if "## TASKS_JSON_START" in md_text:
        return md_text.split("## TASKS_JSON_START")[0].strip()
    return md_text

def Jobs(job):
    if job == "UIUX":
        with open("templates/UIUX.md", "r") as f:
            return f.read()
    return ""

# ---------- AI ----------

import time

async def call_ai(api_key, prompt, role, model):
    client = get_client(api_key)
    loop = asyncio.get_event_loop()

    def run():
        start = time.time()

        res = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": role},
                {"role": "user", "content": prompt}
            ]
        )

        end = time.time()
        return res, round(end - start, 2)

    result, duration = await loop.run_in_executor(None, run)
    return result, duration

async def interview(api_key, prompt, role, models):
    tasks = [call_ai(api_key, prompt, role, m) for m in models]
    responses = await asyncio.gather(*tasks)

    return [
        {
            "model": models[i],
            "prompt": prompt,
            "response": responses[i][0].choices[0].message.content,
            "time": responses[i][1]   # ✅ FIX
        }
        for i in range(len(models))
    ]

# ---------- JUDGE ----------

async def judge(api_key, task_prompt, responses):
    client = get_client(api_key)
    loop = asyncio.get_event_loop()

    prompt = f"""
Evaluate these responses and return ONLY JSON.

TASK:
{task_prompt}

RESPONSES:
{responses}

Return STRICT JSON:
{{ "winner": "...", "reason": "..." }}
"""

    result = await loop.run_in_executor(
        None,
        lambda: client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[ {"role": "system", "content": "Return ONLY valid JSON. No explanation."},{"role": "user", "content": prompt}]
        )
    )

    return parse_json_safe(result.choices[0].message.content)# ---------- ROUTES ----------

@app.get("/tasks/{job}")
async def get_tasks(job: str):
    md = Jobs(job)
    return {"tasks": extract_tasks(md)}

@app.post("/evaluate")
async def evaluate(req: PromptRequest, request: Request):

    api_key = request.headers.get("x-api-key")

    if not api_key:
        raise HTTPException(status_code=401, detail="Missing API key")

    md = Jobs(req.job)
    role = remove_tasks_section(md)

    responses = await interview(api_key, req.task, role, req.models)
    ranking = await judge(api_key, req.task, responses)

    return {
        "responses": responses,
        "ranking": ranking
    }