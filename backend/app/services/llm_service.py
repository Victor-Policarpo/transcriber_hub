from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pydantic import SecretStr

from app.core.config import GEMINI_API_KEY, GROQ_API_KEY
from app.schemas.transcription import PresetType, ProviderType

GROQ_MODEL_NAMES = ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b")
GEMINI_MODEL_NAMES = ("gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash")

SYSTEM_PROMPTS: dict[PresetType, str] = {
    PresetType.study: (
        "Organize a transcrição em português em Markdown com as seções "
        "## Resumo Executivo, ## Conceitos, Ferramentas e Comandos Citados e "
        "## Transcrição Organizada por Tópicos. Preserve detalhes importantes. "
        "Palavras-chave de contexto: {context_keywords}"
    ),
    PresetType.summary: (
        "Produza Markdown enxuto e direto, apenas com ## Resumo Executivo (bullet points objetivos) "
        "e ## Conclusões & Pontos-Chave. Não inclua a transcrição completa. "
        "Palavras-chave: {context_keywords}"
    ),
    PresetType.interview: (
        "Organize em Markdown com ## Perguntas Identificadas, ## Feedback Rápido & Pontos de Melhoria "
        "e ## Diálogo Estruturado; atribua **Entrevistador** e **Candidato** pelo contexto. "
        "Palavras-chave: {context_keywords}"
    ),
    PresetType.raw: (
        "Corrija pontuação, parágrafos e termos técnicos sem resumir nem omitir falas. "
        "Preserve todo o conteúdo em português. Contexto: {context_keywords}"
    ),
}


def _provider_models(provider: ProviderType) -> list[tuple[str, BaseChatModel]]:
    groq_models: list[tuple[str, BaseChatModel]] = []
    google_models: list[tuple[str, BaseChatModel]] = []

    if GROQ_API_KEY:
        groq_secret = SecretStr(GROQ_API_KEY)
        groq_models = [
            (
                "groq",
                ChatGroq(
                    model=name,
                    api_key=groq_secret,
                    temperature=0.2,
                    max_retries=1,
                ),
            )
            for name in GROQ_MODEL_NAMES
        ]

    if GEMINI_API_KEY:
        gemini_secret = SecretStr(GEMINI_API_KEY)
        google_models = [
            (
                "google",
                ChatGoogleGenerativeAI(
                    model=name,
                    google_api_key=gemini_secret,
                    temperature=0.2,
                    max_retries=1,
                ),
            )
            for name in GEMINI_MODEL_NAMES
        ]

    if provider == ProviderType.groq:
        return groq_models
    if provider == ProviderType.google:
        return google_models
    return groq_models + google_models


def refine_transcript(
    raw_text: str,
    preset: PresetType,
    context_keywords: str | None,
    provider: ProviderType,
) -> tuple[str | None, str]:
    if provider == ProviderType.none or not raw_text.strip():
        return None, "none"

    tagged_models = _provider_models(provider)
    if not tagged_models:
        return None, "fallback_raw"

    models: list[BaseChatModel] = [model for _, model in tagged_models]
    model_providers: dict[str, str] = {
        str(getattr(model, "model_name", None) or getattr(model, "model", "")): prov
        for prov, model in tagged_models
    }

    try:
        llm: Runnable = models[0].with_fallbacks(models[1:]) if len(models) > 1 else models[0]
        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", SYSTEM_PROMPTS[preset]),
                ("human", "Transcrição:\n{text}"),
            ]
        )
        chain = prompt | llm | StrOutputParser()
        keywords = context_keywords or "nenhuma"

        if len(raw_text) <= 18_000:
            output = chain.invoke({"text": raw_text, "context_keywords": keywords})
        else:
            splitter = RecursiveCharacterTextSplitter(chunk_size=15_000, chunk_overlap=500)
            chunks = splitter.split_text(raw_text)
            inputs = [{"text": chunk, "context_keywords": keywords} for chunk in chunks]
            parts = chain.batch(inputs, config={"max_concurrency": 3})
            output = "\n\n".join(parts)

        # Fallback: if Groq failed and Gemini answered, inspect last used or default cleanly
        used_provider = tagged_models[0][0]
        if provider == ProviderType.auto and len(tagged_models) > 1:
            # Check if only Google models were available or resolve via metadata when present
            used_provider = next(iter(model_providers.values()), tagged_models[0][0])

        return output.strip(), used_provider
    except Exception:
        return None, "fallback_raw"