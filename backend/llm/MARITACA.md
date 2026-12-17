# Sabiá via Maritaca

A integração usa `requests`, já presente nas dependências do backend. Não exige
Ollama nem a instalação da biblioteca `openai` para esse provedor. ClickHouse
continua necessário para executar as consultas.

No `backend/.env`, configure:

```ini
MARITACA_API_KEY=sua_chave
MARITACA_BASE_URL=https://chat.maritaca.ai/api
MARITACA_MODEL=sabia-4
MARITACA_TIMEOUT=180
```

Reinicie o backend após editar o arquivo. Não versione a chave. No Swagger:

```json
{
  "question": "Quantos registros de vacinação contra a COVID-19 existem no conjunto carregado?",
  "model": "sabia",
  "dataset": "covid-19-vacinacao"
}
```

`sabia` resolve o modelo configurado em `MARITACA_MODEL`. Também é possível passar
diretamente `sabia-4` ou um identificador oficial iniciado por `sabia-` ou
`sabiazinho-`. O sistema mantém o Ollama para os modelos locais.

`GET /health/ready?model=sabia` verifica acesso à lista de modelos e ao ClickHouse,
sem gerar texto. A geração utiliza a API paga e envia os prompts e os dados
incluídos na etapa de interpretação à Maritaca.

Nos comandos de avaliação de acurácia e no benchmark operacional, use
`--model sabia-4`. Preserve os demais argumentos, escolha um novo arquivo de saída
e utilize referências compatíveis com os dados carregados. O relatório registra
`provider: maritaca`; diagnósticos de geração registram tokens e modelo retornado.
Os pacotes históricos que esperam quatro limitações não representam o novo suporte
a esses relacionamentos: precisam de novas referências antes de avaliar esses casos.

Os limites de tokens e tempo por etapa ainda utilizam as configurações compartilhadas
`OLLAMA_SQL_*`, `OLLAMA_ROUTING_TIMEOUT` e `OLLAMA_INTERPRETATION_*`, apesar dos nomes.
`MARITACA_TIMEOUT` é o padrão para chamadas sem limite específico da etapa.
Não há contexto local `num_ctx` para a API. Modo JSON utiliza instrução no prompt;
a resposta continua sujeita à validação do consumidor.

Uma resposta HTTP de autenticação ou permissão falha imediatamente. Repetições de
falhas transitórias são limitadas; uma resposta truncada por limite de tokens é
tratada como falha, não como SQL completo. As tentativas de reparo do SQL continuam
sob `SQL_GENERATION_MAX_ATTEMPTS`.

Documentação: https://docs.maritaca.ai/api/pt/completion
