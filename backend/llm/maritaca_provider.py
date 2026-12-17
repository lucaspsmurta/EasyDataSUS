import os
import time
from urllib.parse import urlsplit

import requests

from llm.base import LLMProvider
from services.generation_diagnostics import record


class MaritacaProvider(LLMProvider):
    def __init__(self, model_name="sabia-4"):
        self.model = model_name
        self.display_name = model_name
        self.base_url = os.getenv("MARITACA_BASE_URL", "https://chat.maritaca.ai/api").rstrip("/")
        url = urlsplit(self.base_url)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("MARITACA_BASE_URL deve ser uma URL HTTPS sem credenciais, query ou fragmento")
        self.api_key = os.getenv("MARITACA_API_KEY", "").strip()
        if not self.api_key:
            raise ValueError("Configure MARITACA_API_KEY no backend/.env para utilizar o Sabiá")
        self.timeout = int(os.getenv("MARITACA_TIMEOUT", "180"))

    @property
    def headers(self):
        return {"Authorization": f"Key {self.api_key}", "Content-Type": "application/json"}

    def check_available(self):
        try:
            response = requests.get(self.base_url + "/models", headers=self.headers, timeout=15, allow_redirects=False)
        except requests.RequestException:
            raise RuntimeError("Não foi possível consultar os modelos da Maritaca") from None
        if response.status_code != 200:
            raise RuntimeError(f"Maritaca: consulta de modelos retornou HTTP {response.status_code}")
        models = {item.get("id") for item in response.json().get("data", [])}
        if self.model not in models:
            raise ValueError(f"Modelo indisponível na Maritaca: {self.model}")
        return {"ready": True, "configured_model": self.model, "available_models": sorted(models), "provider": "maritaca"}

    def generate(self, prompt, *, response_format=None, num_predict=None,
                 temperature=None, timeout_s=None, max_retries=None):
        messages = []
        if response_format:
            if response_format != "json":
                raise ValueError("Formato de resposta não suportado pela integração Maritaca")
            messages.append({"role": "system", "content": "Retorne somente um objeto JSON válido, sem markdown ou explicações."})
        messages.append({"role": "user", "content": prompt})
        payload = {"model": self.model, "messages": messages, "stream": False,
                   "temperature": 0.3 if temperature is None else temperature, "top_p": 1,
                   "max_tokens": num_predict if num_predict is not None else 1024}
        timeout = self.timeout if timeout_s is None else timeout_s
        attempts = max(1, min(3, max_retries if max_retries is not None else 1))
        for attempt in range(1, attempts + 1):
            try:
                response = requests.post(self.base_url + "/chat/completions", headers=self.headers,
                                         json=payload, timeout=timeout, allow_redirects=False)
            except requests.RequestException as exc:
                event = "llm_timeout" if isinstance(exc, requests.Timeout) else "llm_connection_error"
                record(event, provider="maritaca", model=self.model, timeout_s=timeout, attempt=attempt)
                if attempt == attempts:
                    raise RuntimeError("Falha de conexão ou tempo esgotado na API Maritaca") from None
                time.sleep(2 * attempt)
                continue
            if response.status_code != 200:
                status = response.status_code
                record("llm_http_error", provider="maritaca", model=self.model, status=status, attempt=attempt)
                if (status == 429 or status >= 500) and attempt < attempts:
                    time.sleep(2 * attempt)
                    continue
                raise RuntimeError(f"Maritaca retornou HTTP {status}; verifique chave, créditos e disponibilidade")
            try:
                data = response.json()
                choice = data["choices"][0]
                content = choice["message"]["content"]
                if not isinstance(content, str) or not content.strip():
                    raise ValueError()
            except (ValueError, KeyError, IndexError, TypeError):
                raise RuntimeError("Maritaca retornou uma resposta vazia ou inválida") from None
            record("llm_response", provider="maritaca", model=data.get("model", self.model),
                   requested_model=self.model, response=content, usage=data.get("usage"),
                   done_reason=choice.get("finish_reason"), timeout_s=timeout,
                   options={"temperature": payload["temperature"], "max_tokens": payload["max_tokens"]},
                   prompt_characters=len(prompt))
            if choice.get("finish_reason") == "length":
                raise RuntimeError("Maritaca atingiu o limite de tokens; resposta incompleta")
            return content
