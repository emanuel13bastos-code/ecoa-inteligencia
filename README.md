# Ecoa Inteligência — plataforma de IA para social media

Aplicação web para administrar vários clientes ao mesmo tempo: você informa o cliente e o @ do Instagram, e um time de 8 agentes de IA investiga, analisa, planeja e escreve o trabalho estratégico. Você dirige, valida e executa.

> **Princípio:** nenhum cliente precisa conectar a conta do Instagram. Os dados chegam por integração oficial usando a **sua** conta profissional, por pesquisa pública ou por material que você envia.

## Como rodar

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # preencha SECRET_KEY e ANTHROPIC_API_KEY
./run.sh                      # abre em http://localhost:8000
```

No primeiro acesso você cria o usuário administrador. Para testar sem dados reais, use **Criar cliente de demonstração** no painel (os dados dele são fictícios e marcados como exemplo).

Com Docker: `docker build -t ecoa . && docker run -p 8000:8000 --env-file .env -v $PWD/storage:/app/storage ecoa`

Testes: `python -m pytest -q` (os testes usam uma IA simulada, sem gastar créditos).

## Ativando as integrações

| Integração | Para quê | Como ativar |
|---|---|---|
| **Claude API** (obrigatória) | Os 8 agentes, a pesquisa na internet (busca e leitura web oficiais), a análise de imagens e frames de vídeo e a leitura de relatórios em PDF | Crie uma chave em console.anthropic.com e defina `ANTHROPIC_API_KEY` no `.env`. Modelo padrão: `claude-opus-5-5` (`AI_MODEL`), esforço `high` (`AI_EFFORT`). |
| **Instagram Graph API — Business Discovery** (recomendada) | Ler dados públicos de perfis Business/Creator (bio, seguidores, posts, legendas, curtidas, comentários, mídia) sem que o cliente conecte nada | 1) Sua conta Instagram profissional ligada a uma Página do Facebook; 2) app em developers.facebook.com com o produto Instagram Graph API; 3) token de longa duração com `instagram_basic` e `pages_show_list`; 4) ID da sua conta (`/me/accounts?fields=instagram_business_account`); 5) `IG_GRAPH_TOKEN` e `IG_BUSINESS_ACCOUNT_ID` no `.env`. |
| **ffmpeg** | Duração e frames dos vídeos (foco nos 3 primeiros segundos) | `apt install ffmpeg` / `brew install ffmpeg` |
| **faster-whisper** (opcional) | Transcrição local do áudio dos vídeos | `pip install faster-whisper`. Sem ele, o sistema avisa que o áudio não foi analisado e aceita a transcrição colada. |

Limites conhecidos (a interface também mostra): Business Discovery não lê contas pessoais ou privadas e não entrega métricas privadas (alcance, salvamentos, retenção etc.). Para essas métricas, envie prints ou exportações dos Insights.

## Fluxo

1. Cadastro do cliente com nome, @ e uma descrição curta.
2. **Analista de Perfil** coleta dados via Graph API e pesquisa fontes públicas. O que a IA descobre fica como **sugestão com fonte e nível de confiança**, e você aceita ou descarta. O que você digitou nunca é sobrescrito.
3. Análise de cada publicação (tema, gancho, estrutura, CTA, potenciais e, quando há frames, a análise do vídeo). O sistema registra exatamente **o que foi analisado**.
4. **Analista de Desempenho** interpreta estatísticas que o sistema calcula de forma determinística. A IA não inventa números. O critério de comparação é visualizações, alcance ou um índice ponderado, nunca só curtidas. Sem Insights, a análise é marcada como **parcial**.
5. **Pesquisador de Tendências** busca na web e classifica por relevância para o cliente. Uma tendência só fica "confirmada" se a fonte apareceu de fato na pesquisa.
6. Inteligência competitiva a partir de concorrentes que você cadastra ou que a IA sugere.
7. **Estrategista** escreve o diagnóstico (fato, interpretação ou hipótese, cada um com evidência) e o valida.
8. **Planejador** decide a cadência e monta o calendário de 30 dias. O **Estrategista** valida e o plano é refeito se houver problemas. O **Diretor Criativo** varia as abordagens e o **Roteirista** escreve todos os roteiros, cards, carrosséis e Stories.
9. Você aprova, edita, pede nova versão ou substitui uma peça específica. Só essa peça muda e cada alteração gera uma versão. Peças travadas não são tocadas pela IA.
10. Produção em quadro (kanban com arrastar e soltar) e em calendário, com anexos e orientações.
11. Ao publicar, você registra o link e os resultados (manualmente, por CSV/XLSX ou por print ou PDF de relatório). O **Analista de Resultados** compara com o histórico e grava aprendizados na **memória estratégica do cliente**, que todos os agentes usam no mês seguinte.
12. Relatório mensal profissional com exportação em **PDF**.

## Arquitetura

```
app/
  main.py              Interface (rotas web) e autenticação administrativa
  models.py            Banco de dados (SQLAlchemy; SQLite por padrão, Postgres em produção)
  services/scope.py    Isolamento: todo objeto é buscado junto com o client_id
  services/storage.py  Arquivos separados por cliente (storage/files/clients/<id>/)
  collectors/          Coleta: Instagram Graph API, processamento de vídeo, importação de planilhas
  services/ingest.py   Alimentação alternativa (uploads, relatórios, métricas manuais)
  services/metrics.py  Processamento de dados: estatísticas determinísticas, origem pública/privada
  ai/llm.py            Integração com o modelo (saídas estruturadas, pesquisa web, visão, PDF)
  ai/context.py        Contexto de UM cliente para os agentes (nenhum prompt vê outro cliente)
  ai/agents.py         Os 8 agentes: papéis, regras e formatos de saída
  ai/pipelines.py      Orquestração em segundo plano, com histórico de execuções e tokens
  services/pdf_report.py  Relatórios em PDF
```

O que o sistema **não** faz, por princípio: scraping não autorizado, contorno de login ou bloqueios, acesso a contas privadas, e números estimados apresentados como reais.

## Produção

- `DATABASE_URL=postgresql+psycopg://...` (instale `psycopg[binary]`) e um volume persistente para `STORAGE_DIR`.
- Use uma `SECRET_KEY` forte e sirva com HTTPS (proxy reverso). As tabelas são criadas na inicialização. Para mudanças futuras de esquema, recomenda-se adotar Alembic.
- As execuções da IA rodam em threads no mesmo processo. Para muitos clientes simultâneos, troque por uma fila (RQ/Celery) mantendo as funções de `ai/pipelines.py`.
