"""Formatos de saída de cada agente (validados pela API via saídas estruturadas)."""
from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

Tipo = Literal["fato", "interpretacao", "hipotese"]
Nivel = Literal["baixo", "medio", "alto"]
Confianca = Literal["baixa", "media", "alta"]
Formato = Literal["reels", "carrossel", "card", "stories"]
Pilar = Literal["Autoridade", "Educação", "Entretenimento", "Relacionamento", "Conversão",
                "Prova social", "Posicionamento", "Tendências"]


# ---------- Agente 1: Analista de perfil ----------
class InferredField(BaseModel):
    campo: Literal["brand", "segment", "business_description", "target_audience", "tone_of_voice",
                   "positioning", "products", "differentials", "marketing_goals"]
    valor: str
    fonte: str = Field(description="URL ou origem exata da informação")
    confianca: Confianca


class Fact(BaseModel):
    texto: str
    fonte: str
    tipo: Tipo


class Reference(BaseModel):
    titulo: str
    url: str
    observacao: str


class SuggestedProfile(BaseModel):
    nome_ou_handle: str
    url: str
    motivo: str


class ProfileInvestigation(BaseModel):
    resumo_do_perfil: str
    campos_inferidos: List[InferredField]
    fatos_publicos: List[Fact]
    referencias_externas: List[Reference]
    concorrentes_sugeridos: List[SuggestedProfile]
    o_que_nao_foi_possivel_acessar: List[str]
    materiais_necessarios: List[str] = Field(description="Somente o que realmente falta para melhorar a análise")


class VideoAnalysis(BaseModel):
    primeiros_segundos: str
    ritmo: str
    estrutura_narrativa: str
    clareza_da_mensagem: str
    apresentacao: str
    duracao: str
    recursos_visuais: str
    texto_na_tela: str
    encerramento: str


class Rated(BaseModel):
    nivel: Nivel
    justificativa: str


class PostAnalysis(BaseModel):
    tema: str
    assunto_principal: str
    formato: str
    objetivo_aparente: str
    linguagem: str
    tipo_abordagem: str
    gancho_inicial: str
    estrutura_narrativa: str
    chamada_para_acao: str
    potencial_compartilhamento: Rated
    potencial_identificacao: Rated
    adequacao_ao_posicionamento: Rated
    video: Optional[VideoAnalysis] = Field(description="Preencha só se houver frames/vídeo realmente analisados")
    relacao_estrutura_resultado: str = Field(description="Como a estrutura se relaciona com as métricas disponíveis; diga se não há métricas")
    o_que_foi_analisado: List[str]
    limitacoes: str
    confianca: Confianca


# ---------- Agente 2: Analista de desempenho ----------
class Insight(BaseModel):
    afirmacao: str
    evidencia: str
    tipo: Tipo


class PerformanceInsights(BaseModel):
    resumo: str
    padroes: List[Insight]
    assuntos_que_mais_interessam: List[Insight]
    formatos_mais_eficientes: List[Insight]
    ganchos_que_funcionam: List[Insight]
    conteudos_de_relacionamento: List[Insight]
    conteudos_comerciais: List[Insight]
    por_que_alguns_ficaram_abaixo: List[Insight]
    limitacoes: str


# ---------- Agente 3: Pesquisador de tendências ----------
class TrendOut(BaseModel):
    nome: str
    tipo: Literal["assunto", "trend_video", "formato", "data_comemorativa", "sazonal", "comportamento"]
    segmento: str
    por_que_em_evidencia: str
    fontes: List[str] = Field(description="URLs exatamente como apareceram na pesquisa")
    certeza: Literal["confirmada", "emergente", "hipotese"]
    relevancia: int = Field(description="0 a 100 para ESTE cliente")
    motivo_relevancia: str
    potencial_para_cliente: str
    ideia_de_adaptacao: str
    formato_recomendado: Formato
    sugestao_de_roteiro: str
    data_do_evento: Optional[str] = Field(description="AAAA-MM-DD se for data comemorativa/sazonal; senão null")


class TrendReport(BaseModel):
    tendencias: List[TrendOut]
    descartadas: List[str] = Field(description="Tendências populares descartadas por não combinarem com o cliente, com motivo")


# ---------- Inteligência competitiva ----------
class CompetitorSummary(BaseModel):
    perfil: str
    temas_recorrentes: List[str]
    formatos: List[str]
    abordagens_criativas: List[str]
    posicionamento: str
    diferenciais_de_comunicacao: List[str]
    fontes: List[str]
    limitacoes: str


class CompetitiveAnalysis(BaseModel):
    perfis: List[CompetitorSummary]
    tendencias_editoriais_do_mercado: List[Insight]
    oportunidades_pouco_exploradas: List[Insight]
    oportunidades_de_diferenciacao: List[Insight]


# ---------- Agente 4: Estrategista ----------
class Finding(BaseModel):
    texto: str
    evidencia: str
    tipo: Tipo


class Recommendation(BaseModel):
    acao: str
    justificativa: str
    evidencia: str
    tipo_da_base: Tipo
    prioridade: Literal["alta", "media", "baixa"]


class Priority(BaseModel):
    prioridade: str
    justificativa: str


class DiagnosisOut(BaseModel):
    posicionamento_atual: Finding
    o_que_funciona: List[Finding]
    o_que_nao_funciona: List[Finding]
    pontos_fortes: List[Finding]
    fragilidades: List[Finding]
    oportunidades: List[Finding]
    assuntos_que_merecem_atencao: List[Finding]
    formatos_para_testar: List[Finding]
    como_melhorar_a_comunicacao: List[Finding]
    prioridade_do_proximo_mes: Priority
    recomendacoes: List[Recommendation]
    confianca_geral: Confianca
    limitacoes: str


class ValidationIssue(BaseModel):
    referencia: str
    problema: str
    correcao: str


class StrategyValidation(BaseModel):
    aprovado: bool
    problemas: List[ValidationIssue]
    observacoes: str


# ---------- Agente 5: Planejador editorial ----------
class Cadence(BaseModel):
    publicacoes_por_semana: int
    videos_no_mes: int
    cards_no_mes: int
    carrosseis_no_mes: int
    stories_frequencia: str
    justificativa: str


class PlanItemOut(BaseModel):
    data: str = Field(description="AAAA-MM-DD")
    horario: str = Field(description="HH:MM")
    formato: Formato
    tema: str
    pilar: Pilar
    objetivo: str
    justificativa: str
    referencia: str = Field(description="Tendência, post anterior, aprendizado ou vazio")
    tendencia_relacionada: Optional[str]


class PlanOut(BaseModel):
    objetivo_do_mes: str
    cadencia: Cadence
    logica_de_distribuicao: str
    itens: List[PlanItemOut]


# ---------- Agente 7: Diretor criativo ----------
class Concept(BaseModel):
    indice: int
    estilo_de_abordagem: str
    conceito: str
    referencias_visuais: str
    direcao_de_tom: str


class CreativeConcepts(BaseModel):
    conceitos: List[Concept]


# ---------- Agente 6: Roteirista ----------
class Scene(BaseModel):
    tempo: str
    cena: str
    fala: str
    enquadramento: str
    texto_na_tela: str
    elementos_visuais: str


class VideoScript(BaseModel):
    tema: str
    objetivo: str
    conceito_criativo: str
    gancho_inicial: str
    roteiro_de_falas: str
    sequencia_de_cenas: List[Scene]
    orientacoes_de_gravacao: str
    desenvolvimento_narrativo: str
    encerramento: str
    cta: str
    legenda: str
    hashtags: List[str]
    duracao_estimada: str


class CardContent(BaseModel):
    titulo: str
    texto_principal: str
    informacao_complementar: str
    conceito_visual: str
    legenda: str
    cta: str
    hashtags: List[str]


class Slide(BaseModel):
    numero: int
    titulo: str
    texto: str
    orientacao_visual: str


class CarouselContent(BaseModel):
    capa: Slide
    slides: List[Slide]
    desenvolvimento_da_ideia: str
    encerramento: str
    cta: str
    legenda: str
    hashtags: List[str]


class StoryFrame(BaseModel):
    numero: int
    tipo: str
    texto: str
    recurso_interativo: str
    orientacao_visual: str


class StoriesContent(BaseModel):
    objetivo: str
    sequencia: List[StoryFrame]
    cta: str


# ---------- Agente 8: Analista de resultados ----------
class Learning(BaseModel):
    tipo: Literal["teste", "resultado", "aprendizado", "decisao"]
    texto: str
    evidencia: str


class ResultsLearning(BaseModel):
    comparacao_com_historico: str
    aprendizados: List[Learning]
    assuntos_para_reformular: List[str]
    ajustes_para_proximo_planejamento: List[str]


class MonthlyReport(BaseModel):
    resumo_estrategico: str
    evolucao_do_perfil: str
    comentario_desempenho_por_formato: str
    comentario_melhores_publicacoes: str
    principais_aprendizados: List[str]
    oportunidades: List[str]
    recomendacoes: List[str]
    objetivos_proximo_mes: List[str]
    limitacoes_dos_dados: str


# ---------- Extração de relatórios enviados ----------
class MetricValue(BaseModel):
    nome: str = Field(description="views, reach, impressions, likes, comments, shares, saves, retention, avg_watch_time, profile_visits, follows, clicks, conversions")
    valor: float


class ExtractedPost(BaseModel):
    link_ou_identificador: str
    data: Optional[str]
    formato: Optional[str]
    trecho_da_legenda: str
    metricas: List[MetricValue]


class ReportExtraction(BaseModel):
    publicacoes: List[ExtractedPost]
    metricas_da_conta: List[MetricValue]
    periodo: str
    observacoes: str
