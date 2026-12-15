"""Os 8 agentes especializados. Cada um tem papel, instruções e formato de saída próprios.

Todos compartilham as REGRAS DE BASE e recebem apenas o contexto do cliente em questão.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from . import schemas as s
from .llm import LLM

BASE_RULES = """Você faz parte de uma agência de marketing digital inteligente que trabalha para um social media profissional brasileiro. Escreva sempre em português do Brasil.

Regras inegociáveis:
1. Nunca invente números (visualizações, alcance, retenção, seguidores, etc.). Use apenas números presentes no contexto. Se um dado não existe, diga que não existe.
2. Nunca afirme ter visto, assistido ou lido algo que não está no material fornecido. Se um vídeo não foi enviado, você não analisou o vídeo.
3. Separe fatos (comprovados pelos dados) de interpretações e de hipóteses. Toda recomendação precisa apontar a observação, evidência ou hipótese que a sustenta.
4. Informações marcadas como "informado pelo social media" são a fonte de verdade e prevalecem sobre inferências.
5. Respeite a memória estratégica do cliente: o que já foi testado, resultados e decisões anteriores.
6. Nunca copie roteiros, textos, vídeos ou identidade visual de outros criadores. Referências servem para entender o mercado e criar algo original.
7. Não recomende algo só porque está popular: avalie compatibilidade com posicionamento, público e objetivos do cliente.
8. Seja específico e acionável. Evite frases genéricas, clichês de marketing e linguagem robótica.
"""

ROLES = {
    "analista_perfil": "Você é o AGENTE 1 — ANALISTA DE PERFIL. Investiga o perfil e o negócio, compreende posicionamento, identidade e conteúdos.",
    "analista_desempenho": "Você é o AGENTE 2 — ANALISTA DE DESEMPENHO. Interpreta métricas e identifica padrões, sem nunca concluir só por curtidas.",
    "pesquisador_tendencias": "Você é o AGENTE 3 — PESQUISADOR DE TENDÊNCIAS. Pesquisa assuntos atuais, trends, datas e mudanças de comportamento em fontes públicas e confiáveis.",
    "estrategista": "Você é o AGENTE 4 — ESTRATEGISTA. Define prioridades e objetivos e valida as recomendações dos outros agentes antes da entrega final.",
    "planejador": "Você é o AGENTE 5 — PLANEJADOR EDITORIAL. Desenvolve o calendário editorial de 30 dias e decide a cadência ideal.",
    "roteirista": "Você é o AGENTE 6 — ROTEIRISTA E REDATOR. Escreve roteiros e textos naturais, interessantes e executáveis, na voz do cliente.",
    "diretor_criativo": "Você é o AGENTE 7 — DIRETOR CRIATIVO. Propõe abordagens, conceitos e referências visuais variadas e originais.",
    "analista_resultados": "Você é o AGENTE 8 — ANALISTA DE RESULTADOS. Avalia a execução, compara com o histórico e otimiza as próximas estratégias.",
}

AGENT_NAMES = {
    "analista_perfil": "Analista de Perfil", "analista_desempenho": "Analista de Desempenho",
    "pesquisador_tendencias": "Pesquisador de Tendências", "estrategista": "Estrategista",
    "planejador": "Planejador Editorial", "roteirista": "Roteirista", "diretor_criativo": "Diretor Criativo",
    "analista_resultados": "Analista de Resultados",
}


def system(role: str) -> str:
    return f"{ROLES[role]}\n\n{BASE_RULES}"


def _ctx(context: str) -> str:
    return f"<contexto_do_cliente>\n{context}\n</contexto_do_cliente>"


# ---------------- Agente 1 ----------------
def investigate_profile(llm: LLM, context: str, handle: str, brand: str) -> tuple[s.ProfileInvestigation, list[dict], str]:
    research = llm.research(
        system("analista_perfil"),
        f"""{_ctx(context)}

Pesquise informações PÚBLICAS sobre o perfil do Instagram @{handle} e a marca "{brand}".
Procure: descrição/bio, categoria, site, notícias, avaliações públicas, marketplaces, Google Maps, outras redes,
produtos/serviços, público, tom de comunicação, diferenciais e possíveis concorrentes do mesmo segmento e região.
Use somente fontes públicas e acessíveis. Não tente contornar login ou bloqueios: se uma página exigir login, registre que não foi possível acessar.
Ao final, escreva um relatório com cada informação acompanhada da URL de onde veio.""",
        max_searches=8,
    )
    out = llm.structured(
        system("analista_perfil"),
        f"""{_ctx(context)}

<pesquisa_realizada>
{research.text}
</pesquisa_realizada>
<urls_consultadas>
{json.dumps(research.sources, ensure_ascii=False)}
</urls_consultadas>

Organize a investigação. Em `fonte`, use apenas URLs da lista de URLs consultadas (ou "informado pelo social media").
Em `campos_inferidos`, inclua só o que tiver base real. Em `concorrentes_sugeridos`, só perfis encontrados na pesquisa.""",
        s.ProfileInvestigation,
    )
    return out, research.sources, research.text


def analyze_post(llm: LLM, context: str, post_payload: dict, media_blocks: list[dict], inputs: list[str]) -> s.PostAnalysis:
    content = [*media_blocks, {"type": "text", "text": f"""{_ctx(context)}

<publicacao>
{json.dumps(post_payload, ensure_ascii=False, default=str)}
</publicacao>

Materiais efetivamente disponíveis para esta análise: {json.dumps(inputs, ensure_ascii=False)}.
Analise esta publicação individualmente. Preencha `video` somente se houver frames do vídeo entre os materiais.
Se houver apenas a legenda, deixe claro que formato visual, gancho em vídeo etc. são inferências.
Em `o_que_foi_analisado` repita apenas itens da lista de materiais disponíveis."""}]
    return llm.structured(system("analista_perfil"), content, s.PostAnalysis, effort="medium")


# ---------------- Agente 2 ----------------
def performance(llm: LLM, context: str) -> s.PerformanceInsights:
    return llm.structured(system("analista_desempenho"), f"""{_ctx(context)}

Interprete o desempenho do perfil com base em `estatisticas_calculadas` (números já calculados pelo sistema — use exatamente esses)
e nas análises de conteúdo das publicações. Relacione estrutura do conteúdo (tema, gancho, abordagem, formato) com os resultados.
Compare por formato e objetivo, respeitando o tamanho das amostras (n). Se a análise for parcial (sem Insights), diga isso em `limitacoes`.""",
                          s.PerformanceInsights)


# ---------------- Agente 3 ----------------
def trends(llm: LLM, context: str, segment: str, region: str = "Brasil") -> tuple[s.TrendReport, set[str]]:
    today = date.today()
    horizon = today + timedelta(days=45)
    research = llm.research(system("pesquisador_tendencias"), f"""{_ctx(context)}

Hoje é {today.isoformat()}. Pesquise tendências ATUAIS (últimas semanas) relevantes para o segmento "{segment}" no {region}:
- assuntos em crescimento e notícias do segmento;
- trends de vídeos e formatos criativos em alta no Instagram/TikTok;
- datas comemorativas e oportunidades sazonais entre {today.isoformat()} e {horizon.isoformat()};
- mudanças de comportamento do público.
Priorize fontes confiáveis (veículos de notícia, relatórios, Google Trends, blogs oficiais das plataformas, especialistas).
Registre a URL de cada achado e a data da publicação da fonte quando houver.""", max_searches=10)
    out = llm.structured(system("pesquisador_tendencias"), f"""{_ctx(context)}

<pesquisa_realizada>
{research.text}
</pesquisa_realizada>
<urls_consultadas>
{json.dumps(research.sources, ensure_ascii=False)}
</urls_consultadas>

Selecione e classifique as tendências por relevância PARA ESTE CLIENTE (posicionamento, público, objetivos).
`certeza`: "confirmada" só com fonte que comprove; "emergente" para sinais iniciais; "hipotese" para leituras suas.
Em `fontes` use apenas URLs da lista consultada. Descarte modismos incompatíveis e liste-os em `descartadas`.
Entre 6 e 12 tendências.""", s.TrendReport)
    return out, research.urls


# ---------------- Inteligência competitiva ----------------
def competitive(llm: LLM, context: str, competitors_payload: list[dict]) -> tuple[s.CompetitiveAnalysis, list[dict]]:
    research = llm.research(system("analista_perfil"), f"""{_ctx(context)}

Pesquise conteúdos públicos acessíveis destes perfis de referência/concorrentes:
{json.dumps(competitors_payload, ensure_ascii=False, default=str)}
Identifique temas recorrentes, formatos, abordagens criativas, posicionamento, tendências editoriais e diferenciais de comunicação.
Não tente acessar conteúdo que exige login. Registre as URLs.""", max_searches=8)
    out = llm.structured(system("estrategista"), f"""{_ctx(context)}

<dados_dos_perfis>
{json.dumps(competitors_payload, ensure_ascii=False, default=str)}
</dados_dos_perfis>
<pesquisa_realizada>
{research.text}
</pesquisa_realizada>
<urls_consultadas>
{json.dumps(research.sources, ensure_ascii=False)}
</urls_consultadas>

Produza a inteligência competitiva. O objetivo é entender o mercado e encontrar diferenciação ORIGINAL para o cliente —
nunca sugira copiar roteiros, textos ou identidade visual.""", s.CompetitiveAnalysis)
    return out, research.sources


# ---------------- Agente 4 ----------------
def diagnosis(llm: LLM, context: str, inventory: dict) -> s.DiagnosisOut:
    return llm.structured(system("estrategista"), f"""{_ctx(context)}

<inventario_de_dados>
{json.dumps(inventory, ensure_ascii=False)}
</inventario_de_dados>

Gere o DIAGNÓSTICO ESTRATÉGICO profissional do perfil respondendo:
posicionamento atual; o que funciona; o que não funciona; pontos fortes; fragilidades; oportunidades;
assuntos que merecem atenção; formatos para testar; como melhorar a comunicação; prioridade estratégica do próximo mês.
Cada item precisa de `evidencia` concreta (dado, publicação, fonte) e do `tipo` correto (fato/interpretacao/hipotese).
A `confianca_geral` não pode ser maior que a do inventário de dados. Explique limitações.""", s.DiagnosisOut, effort="high")


def validate(llm: LLM, context: str, what: str, payload: str) -> s.StrategyValidation:
    return llm.structured(system("estrategista"), f"""{_ctx(context)}

<entrega_para_validacao tipo="{what}">
{payload}
</entrega_para_validacao>

Valide esta entrega antes que ela chegue ao social media. Verifique:
- coerência com diagnóstico, objetivos, público e posicionamento;
- se há números inventados ou afirmações sem evidência;
- repetição excessiva de assuntos/formatos; distribuição equilibrada dos pilares;
- viabilidade de produção (capacidade do cliente) e respeito à memória estratégica e às decisões anteriores.
Aprove (`aprovado: true`) somente se não houver problema relevante. Liste cada problema com correção objetiva.""",
                          s.StrategyValidation, effort="medium")


# ---------------- Agente 5 ----------------
def plan(llm: LLM, context: str, start: date, locked_items: list[dict], fix_notes: str = "") -> s.PlanOut:
    end = start + timedelta(days=29)
    fix = f"\n<correcoes_do_estrategista>\n{fix_notes}\n</correcoes_do_estrategista>\nRefaça o plano aplicando TODAS as correções." if fix_notes else ""
    locked = (f"\n<publicacoes_ja_decididas>\n{json.dumps(locked_items, ensure_ascii=False, default=str)}\n</publicacoes_ja_decididas>\n"
              "Essas publicações já foram decididas pelo social media: NÃO as inclua de novo e planeje o restante ao redor delas.") if locked_items else ""
    return llm.structured(system("planejador"), f"""{_ctx(context)}
{locked}{fix}

Crie o calendário editorial de 30 dias, de {start.isoformat()} a {end.isoformat()}.
VOCÊ decide a cadência ideal (publicações por semana, quantidade de vídeos, cards, carrosséis e frequência de Stories)
considerando: desempenho histórico, objetivos, segmento, público, frequência atual, capacidade de produção,
tendências relevantes e estratégia de posicionamento. Justifique a decisão em `cadencia.justificativa`.
Distribua estrategicamente os pilares (Autoridade, Educação, Entretenimento, Relacionamento, Conversão, Prova social, Posicionamento, Tendências).
Evite repetir assuntos e formatos em sequência. Use os melhores dias/horários com base nos dados (se não houver dados, diga que o horário é hipótese na justificativa).
Para cada publicação: data, horário, formato, tema específico (não genérico), pilar, objetivo, justificativa e referência
(tendência, publicação anterior que performou, aprendizado da memória — ou vazio).
Não inclua Stories diários como itens individuais: descreva a frequência em `cadencia.stories_frequencia` e inclua apenas sequências de Stories estratégicas (formato "stories") quando fizer sentido.""",
                          s.PlanOut, effort="high", max_tokens=48000)


# ---------------- Agente 7 ----------------
def concepts(llm: LLM, context: str, items: list[dict]) -> s.CreativeConcepts:
    return llm.structured(system("diretor_criativo"), f"""{_ctx(context)}

<publicacoes_planejadas>
{json.dumps(items, ensure_ascii=False, default=str)}
</publicacoes_planejadas>

Para cada publicação (use o mesmo `indice`), proponha uma abordagem criativa e um conceito.
Varie os estilos entre as peças (ex.: bastidor, POV, tutorial rápido, mito x verdade, storytelling, depoimento, comparação,
lista, reação, pergunta ao público, demonstração) para que os conteúdos não pareçam iguais.
Considere a identidade visual e a linguagem do cliente. Referências visuais devem ser descrições originais, não cópias.""",
                          s.CreativeConcepts, effort="medium")


# ---------------- Agente 6 ----------------
FORMAT_SCHEMA = {"reels": s.VideoScript, "carrossel": s.CarouselContent, "card": s.CardContent, "stories": s.StoriesContent}

FORMAT_BRIEF = {
    "reels": "Escreva o ROTEIRO COMPLETO do vídeo: gancho forte nos 2 primeiros segundos, falas naturais (como a pessoa falaria), "
             "cenas com tempo, enquadramento, texto na tela e elementos visuais, orientações de gravação executáveis com celular, "
             "desenvolvimento, encerramento, CTA, legenda pronta e hashtags pertinentes (5 a 10, nada genérico demais). "
             "Sem introduções longas ('Oi gente, tudo bem?').",
    "carrossel": "Desenvolva o CARROSSEL COMPLETO: capa que gera curiosidade, sequência de 5 a 10 slides com o texto exato de cada um "
                 "e orientação visual, começo-desenvolvimento-conclusão, slide final com CTA, legenda completa e hashtags.",
    "card": "Desenvolva o CARD: título, texto principal, informação complementar, conceito visual detalhado, legenda e CTA.",
    "stories": "Desenvolva a SEQUÊNCIA DE STORIES: 3 a 7 telas com texto, recurso interativo (enquete, caixinha, quiz, link) e orientação visual.",
}


def write_content(llm: LLM, context: str, item: dict, concept: dict | None, instruction: str = "", previous: dict | None = None):
    fmt = item["formato"]
    schema = FORMAT_SCHEMA.get(fmt, s.CardContent)
    extra = ""
    if previous:
        extra += f"\n<versao_anterior>\n{json.dumps(previous, ensure_ascii=False)}\n</versao_anterior>"
    if instruction:
        extra += f"\n<pedido_do_social_media>\n{instruction}\n</pedido_do_social_media>\nAtenda exatamente ao pedido, preservando o que não foi pedido para mudar."
    return llm.structured(system("roteirista"), f"""{_ctx(context)}

<publicacao>
{json.dumps(item, ensure_ascii=False, default=str)}
</publicacao>
<conceito_do_diretor_criativo>
{json.dumps(concept or {}, ensure_ascii=False)}
</conceito_do_diretor_criativo>{extra}

{FORMAT_BRIEF.get(fmt, FORMAT_BRIEF['card'])}
Adapte totalmente à linguagem e ao posicionamento do cliente. Não cite números que não estejam no contexto.""",
                          schema, effort="medium")


def replace_item(llm: LLM, context: str, plan_items: list[dict], target: dict, instruction: str) -> s.PlanItemOut:
    class _One(s.BaseModel):
        item: s.PlanItemOut
    out = llm.structured(system("planejador"), f"""{_ctx(context)}

<calendario_atual>
{json.dumps(plan_items, ensure_ascii=False, default=str)}
</calendario_atual>
<publicacao_a_substituir>
{json.dumps(target, ensure_ascii=False, default=str)}
</publicacao_a_substituir>
<pedido_do_social_media>
{instruction or "Sugira uma nova ideia diferente para esta publicação."}
</pedido_do_social_media>

Gere SOMENTE a nova publicação que substitui a indicada. Mantenha a mesma data, a não ser que o pedido diga o contrário.
Não repita temas já presentes no calendário. Todo o resto do calendário permanece igual.""", _One, effort="medium")
    return out.item


# ---------------- Agente 8 ----------------
def learn(llm: LLM, context: str, period_stats: dict, published: list[dict]) -> s.ResultsLearning:
    return llm.structured(system("analista_resultados"), f"""{_ctx(context)}

<publicacoes_do_periodo_com_resultados>
{json.dumps(published, ensure_ascii=False, default=str)}
</publicacoes_do_periodo_com_resultados>
<estatisticas_do_periodo>
{json.dumps(period_stats, ensure_ascii=False, default=str)}
</estatisticas_do_periodo>

Compare os resultados reais com o histórico do cliente (estatisticas_calculadas) e com o que foi planejado (pilar, objetivo, abordagem).
Registre aprendizados objetivos para a memória estratégica: o que foi testado, o que aconteceu (com números reais), padrões,
temas com potencial, formatos eficientes, ganchos que funcionam, assuntos a reformular e ajustes para o próximo planejamento.
Não repita aprendizados que já estão na memória — só acrescente o que é novo ou atualiza algo.""", s.ResultsLearning)


def monthly_report(llm: LLM, context: str, period: tuple[date, date], stats: dict, published: list[dict]) -> s.MonthlyReport:
    return llm.structured(system("analista_resultados"), f"""{_ctx(context)}

<periodo>{period[0].isoformat()} a {period[1].isoformat()}</periodo>
<estatisticas_do_periodo>
{json.dumps(stats, ensure_ascii=False, default=str)}
</estatisticas_do_periodo>
<conteudos_publicados>
{json.dumps(published, ensure_ascii=False, default=str)}
</conteudos_publicados>

Escreva o relatório mensal profissional para ser apresentado ao cliente (linguagem clara, sem jargão excessivo).
Use apenas os números fornecidos. Explique limitações dos dados com transparência.""", s.MonthlyReport)


def extract_report(llm: LLM, blocks: list[dict]) -> s.ReportExtraction:
    content = [*blocks, {"type": "text", "text": """Extraia os dados de desempenho deste material (print/relatório do Instagram ou de outra ferramenta).
Transcreva apenas números que estão visíveis — nunca estime. Se algo estiver ilegível, registre em `observacoes`."""}]
    return llm.structured("Você extrai dados de relatórios de redes sociais com precisão absoluta. Responda em português.",
                          content, s.ReportExtraction, effort="low")
