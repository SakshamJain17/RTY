"""Local Ollama adapter. Calls are real; failures are never replaced with fake AI output."""
import os
import time

import httpx
from pydantic import BaseModel, ConfigDict, Field


class Evidence(BaseModel):
    model_config = ConfigDict(extra='forbid')
    key: str = Field(pattern=r'^[a-z][a-z_]{2,79}$', description=
                     'Stable attribute name, e.g. pilot_start_date or operating_hours. Never include its value or any date or number.')
    label: str = Field(min_length=1, max_length=150)
    value: str = Field(min_length=1, max_length=500)
    quote: str = Field(min_length=8, max_length=1600)


class Extraction(BaseModel):
    claims: list[Evidence] = Field(default_factory=list, max_length=12)
    open_questions: list[str] = Field(default_factory=list, max_length=4)


class Action(BaseModel):
    action: str
    target: str = Field(min_length=1)
    reason: str = Field(max_length=600)


class Translation(BaseModel):
    hindi: str = Field(min_length=20, pattern=r'[\s\S]*[\u0900-\u097f][\s\S]*',
                       description='A complete Hindi translation in Devanagari script, not English or JSON punctuation.')


class Ollama:
    def __init__(self, model=None):
        self.model = model or os.getenv('AAJ_MODEL', 'gemma3:4b')
        self.base = 'http://127.0.0.1:11434'

    def health(self):
        try:
            with httpx.Client(timeout=3, trust_env=False) as client:
                response = client.get(self.base + '/api/tags')
                response.raise_for_status()
                models = [m['name'] for m in response.json().get('models', [])]
            return {'available': self.model in models, 'selected': self.model, 'installed': models}
        except Exception as exc:
            return {'available': False, 'selected': self.model, 'error': str(exc)}

    def call(self, system, payload, schema, timeout=90):
        started = time.monotonic()
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            response = client.post(self.base + '/api/chat', json={
                'model': self.model, 'stream': False, 'format': schema.model_json_schema(),
                'messages': [{'role': 'system', 'content': system},
                             {'role': 'user', 'content': __import__('json').dumps(payload, ensure_ascii=False)}],
                'options': {'temperature': 0, 'num_predict': 1600, 'num_ctx': 8192},
                'keep_alive': '10m'})
            response.raise_for_status()
            raw = response.json()
        result = schema.model_validate_json(raw['message']['content'])
        return result, {'model': self.model, 'input_tokens': raw.get('prompt_eval_count', 0),
                        'output_tokens': raw.get('eval_count', 0),
                        'seconds': round(time.monotonic() - started, 3)}
