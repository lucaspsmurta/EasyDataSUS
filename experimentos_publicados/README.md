# EasyDataSUS — evidências dos experimentos

Este diretório reúne extratos sanitizados das avaliações descritas nos capítulos 4 e 6. Para conferir uma execução, identifique o conjunto abaixo e relacione os casos pelo identificador dentro do respectivo catálogo. A posição das linhas varia entre os arquivos. O mesmo número pode designar enunciados diferentes em etapas distintas.

## Execuções principais

| Diretório | Casos e execuções | Indicador |
|---|---|---|
| [Operacional](operacional/) | Três execuções por modelo, 68 pedidos em cada uma | Sucessos entre 64 casos suportados por execução. Qwen 64, DeepSeek 63, Llama 62. Os quatro casos restantes tinham limitações previstas. |
| [Comparação entre perfis](comparacao_perfis/) | Uma execução por perfil com Qwen | Correspondências entre 64 casos analíticos. Usuário 46, técnico 55. Quatro limitações por perfil. |
| [Estruturado v2/r3](estruturado/) | 68 casos com suporte previsto | 65 sucessos operacionais, 62 correspondências tabulares e 55 respostas completas julgadas corretas. |

Na etapa operacional, use `question_id` e `status`. Nas demais, o campo `catalogo` aponta para um arquivo de [referências](referencias/). Relacione `results[].id` com `cases[].id`. A acurácia de execução divide o número de casos com `assessment.status = correct` pelo denominador analítico, incluindo falhas técnicas. A avaliação da resposta completa considera também a explicação textual. Julgamentos parciais não recebem crédito automático.

## Revisões e análises complementares

- [Histórico](historico/) reúne a conferência das referências v3, o diagnóstico exploratório de Q12, Q65 e Q68 e a execução v5/r2 com sua classificação por dimensão. São etapas distintas de desenvolvimento. O diagnóstico usou referência provisória assistida por IA.
- [Avaliação manual](avaliacao_manual/) contém os julgamentos dos dois perfis e do catálogo estruturado. Na revisão de dezembro, o arquivo de alterações registra apenas mudanças nas notas dos critérios de perguntas. A ficha consolidada contém as justificativas finais. As revisões tiveram assistência de IA e confirmação pelo pesquisador, sem avaliador independente.
- [Refinamento](refinamento/) reúne oito execuções com o catálogo estruturado. Consulte [a matriz por caso](refinamento/matriz.json) para associar cada sigla ao arquivo e [o método](refinamento/METODO.md) para interpretar as 25 características e a complexidade. A taxa principal considera 68 identificadores. O campo `acuracia_macro_sql` pondera igualmente as 64 consultas distintas.

| Condição exploratória | Acertos em 68 |
|---|---:|
| A — entrada previamente estruturada | 64 |
| B1 e B2 — diálogo com esclarecimentos detalhados | 62 em cada |
| C1, C2 e C3 — respostas por tópico | 34, 41 e 42 |
| C4 — organização por regras | 42 |
| C5 — plano semântico pela LLM | 24 |

Os diálogos usam um simulador com respostas predefinidas. C1 a C5 representam mudanças durante o desenvolvimento. A condição A já recebeu a especificação completa. Os resultados não isolam o efeito do diálogo sobre um pedido inicial livre.

## Alcance dos arquivos

Os nomes históricos identificam a origem dos extratos. Foram excluídos arquivos de ambiente, identificadores de sessão, dados individuais, tabelas brutas, erros detalhados de infraestrutura e metadados pessoais das planilhas. Os arquivos de referência preservam perguntas, SQL e critérios de comparação, sem as linhas esperadas. Os relatórios permitem conferir classificações e recalcular taxas. A comparação independente dos valores requer acesso ao mesmo recorte dos dados.

Para gerar um **novo** pacote a partir de um catálogo, use o ClickHouse carregado e execute na raiz do projeto, com um caminho de saída ainda inexistente.

```powershell
python -m backend.evaluation.accuracy prepare --catalog experimentos_publicados/referencias/referencias_68_estruturadas_v2.json --output experimentos/referencias_recalculadas.json
```

O novo pacote depende dos dados e do código disponíveis no momento do recálculo. Os relatórios históricos não são entradas para retomada de execução. O arquivo [SHA256SUMS](SHA256SUMS) registra os hashes SHA-256 dos JSON e documentos de método na forma publicada, com finais de linha LF.
